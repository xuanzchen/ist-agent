"""Compare native INI intent with generated Slurm commands, without executing either.

The supported generator declares STEP_ORDER/STEP_SPECS and submit_when_ready.
Read its static registry rather than maintaining another scientific step catalog.
This checks task/config consistency, not image semantics or scientific readiness.
"""
import argparse
import ast
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys


def fingerprint(path):
    path = Path(path).resolve()
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return {'path': str(path), 'bytes': path.stat().st_size, 'sha256': digest.hexdigest()}


def registry(source):
    """Accept data declarations only. Never import a user pipeline during inspection."""
    tree = ast.parse(Path(source).read_text())
    constants = {}

    def value(node):
        if isinstance(node, ast.Name):
            return constants[node.id]
        if isinstance(node, (ast.Tuple, ast.List)):
            return tuple(value(item) for item in node.elts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return value(node.left) + value(node.right)
        return ast.literal_eval(node)

    specs = None
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name, expression = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, expression = node.targets[0].id, node.value
        else:
            continue
        if name == 'STEP_SPECS':
            if not isinstance(expression, ast.Dict):
                raise ValueError('Unsupported native STEP_SPECS declaration')
            specs = {}
            for key, call in zip(expression.keys, expression.values):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != 'StepSpec':
                    raise ValueError('Unsupported native step declaration')
                fields = ('run_key', 'wrapper_key', 'job_name', 'submission_type', 'prefix', 'log_dir', 'args')
                if len(call.args) != len(fields):
                    raise ValueError('Unsupported StepSpec signature')
                spec = dict(zip(fields, map(value, call.args)))
                spec.update({kw.arg: value(kw.value) for kw in call.keywords})
                specs[value(key)] = spec
        else:
            try:
                constants[name] = value(expression)
            except (ValueError, TypeError, KeyError):
                pass
    order = constants.get('STEP_ORDER')
    if not specs or not order or set(order) != set(specs):
        raise ValueError('No supported static native registry; inspect this revision in building')
    return [(name, specs[name]) for name in order]


def read_config(path):
    parser = configparser.ConfigParser(interpolation=configparser.BasicInterpolation(),
                                       inline_comment_prefixes=(';',))
    with Path(path).open() as stream:
        parser.read_file(stream)

    def unique(pairs):
        result = {}
        for key, count in pairs:
            if key in result:
                raise ValueError('Duplicate sample: ' + key)
            if not key or type(count) is not int or count < 1:
                raise ValueError('Sample FOV counts must be positive integers')
            result[key] = count
        return result

    samples = json.loads(parser.defaults()['samples'], object_pairs_hook=unique)
    if not isinstance(samples, dict) or not samples:
        raise ValueError('samples must be a nonempty object')
    return parser, samples


def rendered_commands(path):
    """Parse generated text, including quoted spaces; do not run shell substitutions."""
    context = None
    commands = []
    for line in Path(path).read_text().replace('\\\n', ' ').splitlines():
        if line.startswith('SUBMISSION_CONTEXT='):
            tokens = shlex.split(line.split('=', 1)[1])
            if len(tokens) != 1:
                raise ValueError('Invalid generated submission context')
            context = tokens[0]
        match = re.fullmatch(r'([A-Z0-9_]+)_OUTPUT=\$\(submit_when_ready (.*)\)', line)
        if match:
            tokens = shlex.split(match[2])
            if context is None or len(tokens) < 7 or tokens[5] != 'sbatch':
                raise ValueError('Unrecognized generated submission command')
            commands.append({'context': context, 'variable': match[1],
                             'tasks': int(tokens[0]), 'stage': tokens[1],
                             'initial_wait': tokens[2], 'poll_wait': tokens[3],
                             'dependency': tokens[4], 'argv': tokens[5:]})
        elif '_OUTPUT=$(submit_when_ready' in line:
            raise ValueError('Unsupported generated command syntax')
    if not commands:
        raise ValueError('No native submit_when_ready commands found')
    return commands


def expected_commands(parser, samples, specs):
    offsets, offset = {}, 0
    for sample, count in samples.items():
        offsets[sample] = offset
        offset += count
    commands = []
    for section_name in sorted(name for name in parser.sections() if name.startswith('JOB_')):
        section = parser[section_name]
        sample = section['project_name']
        if sample not in samples:
            raise ValueError('Unregistered project_name: ' + sample)
        dependency = ''
        for step, spec in specs:
            if not section.getboolean(spec['run_key'], fallback=False):
                continue
            prefix = spec['prefix']
            wrapper = Path(section[spec['wrapper_key']])
            argv = ['sbatch', '--parsable', '-J', spec['job_name'], '-p', section[prefix + '_partition'],
                    '-c', section[prefix + '_cpus'], str(wrapper)]
            if spec.get('script_dir_from_wrapper'):
                argv += ['--script_dir', str(wrapper.parent)]
            for key, flag in spec['args']:
                argv += [flag, section[key]]
            if spec.get('sample_position_offset_flag'):
                argv += [spec['sample_position_offset_flag'], str(offsets[sample])]
            common = {'context': section_name + ':' + sample, 'variable': prefix.upper(),
                      'stage': spec['job_name'], 'initial_wait': section[prefix + '_submit_initial_wait_seconds'],
                      'poll_wait': section[prefix + '_submit_poll_seconds'], 'dependency': dependency}
            if spec['submission_type'] == 'array':
                per_fov = section.getint(prefix + '_array_tasks')
                chunk = section.getint(prefix + '_chunk_tasks')
                parallel = section.getint(prefix + '_parallel_tasks')
                if min(per_fov, chunk, parallel) < 1:
                    raise ValueError('Array tasks/chunks/concurrency must be positive')
                total = samples[sample] * per_fov
                for start in range(0, total, chunk):
                    size = min(chunk, total - start)
                    command = list(argv)
                    command.insert(8, f'--array=1-{size}%{parallel}')
                    command[command.index('--offset') + 1] = str(section.getint(prefix + '_offset') + start)
                    commands.append({**common, 'tasks': size, 'argv': command})
                dependency = '${' + prefix.upper() + '_DEPENDENCY}'
            elif spec['submission_type'] == 'single':
                commands.append({**common, 'tasks': 1, 'argv': argv})
                dependency = '${' + prefix.upper() + '_JOB_ID}'
            else:
                raise ValueError('Unknown submission type for ' + step)
    if not commands:
        raise ValueError('No native steps enabled')
    return commands


def inspect(pipeline_root, config_path, generated_script):
    root = Path(pipeline_root).resolve()
    generator = root / '01_upstream_pipeline/generator_upstream_pipeline.py'
    specs = registry(generator)
    parser, samples = read_config(config_path)
    expected = expected_commands(parser, samples, specs)
    observed = rendered_commands(generated_script)
    issues = []
    if len(expected) != len(observed):
        issues.append({'code': 'submission_count', 'expected': len(expected), 'observed': len(observed)})
    for index, (want, got) in enumerate(zip(expected, observed)):
        for key in want:
            if want[key] != got[key]:
                issues.append({'code': 'task_mismatch', 'submission_index': index, 'context': want['context'],
                               'stage': want['stage'], 'field': key, 'expected': want[key], 'observed': got[key]})
    wrappers = {}
    for _, spec in specs:
        for section_name in parser.sections():
            section = parser[section_name]
            if not section_name.startswith('JOB_') or not section.getboolean(spec['run_key'], fallback=False):
                continue
            path = Path(section[spec['wrapper_key']]).expanduser()
            if not path.is_absolute():
                issues.append({'code': 'relative_wrapper', 'path': str(path), 'context': section_name})
            elif not path.is_file():
                issues.append({'code': 'missing_wrapper', 'path': str(path), 'context': section_name})
            else:
                wrappers[str(path)] = fingerprint(path)
    return {'status': 'blocked' if issues else 'task_contract_valid',
            'pipeline_root': str(root), 'samples': samples,
            'identity': {'generator': fingerprint(generator), 'config': fingerprint(config_path),
                         'generated_script': fingerprint(generated_script), 'wrappers': list(wrappers.values())},
            'expected_submissions': expected, 'observed_submissions': observed, 'issues': issues,
            'scope': 'Static config/task comparison only; native source and generated shell were not executed',
            'remaining_checks': ['Image/codebook/axis compatibility and selected-step inputs',
                                 'Environment, output isolation and requested resource limits',
                                 'Native controller/child tracking and output/QC validation']}


def resources(directory):
    """Report scheduler and allocation facts, not a promise of schedulable hardware."""
    def query(argv):
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=10)
            return {'argv': argv, 'exit_code': result.returncode, 'stdout': result.stdout.strip(),
                    'stderr': result.stderr.strip()}
        except (OSError, subprocess.TimeoutExpired) as error:
            return {'argv': argv, 'error': str(error)}
    disk = shutil.disk_usage(directory)
    job_id = os.environ.get('SLURM_JOB_ID')
    queries = [query(['sinfo', '-h', '-o', '%P|%a|%l|%D|%c|%m|%G']),
               query(['squeue', '--me', '-h', '-o', '%i|%P|%j|%T|%M|%D|%R'])]
    if job_id:
        queries.append(query(['scontrol', 'show', 'job', job_id, '--oneliner']))
    if shutil.which('nvidia-smi'):
        queries.append(query(['nvidia-smi', '--query-gpu=name,memory.total,memory.free', '--format=csv,noheader']))
    return {'host': socket.gethostname(), 'python': sys.executable, 'slurm_job_id': job_id,
            'cpu_affinity_count': len(os.sched_getaffinity(0)),
            'allocation': {key: os.environ[key] for key in ('SLURM_CPUS_PER_TASK', 'SLURM_MEM_PER_NODE',
                'SLURM_MEM_PER_CPU', 'SLURM_JOB_GPUS', 'CUDA_VISIBLE_DEVICES') if key in os.environ},
            'storage': {'path': str(Path(directory).resolve()), 'free_bytes': disk.free, 'total_bytes': disk.total},
            'queries': queries,
            'limits': ['Partition capacity is not a personal allocation or access entitlement',
                       'Visible CPU/GPU resources may exceed the current allocation',
                       'Inspect native requirements and measured usage before choosing resources']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pipeline-root')
    parser.add_argument('--config')
    parser.add_argument('--generated-script')
    parser.add_argument('--resources', metavar='DIRECTORY')
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run inside a Slurm allocation')
    try:
        if args.resources:
            if any((args.pipeline_root, args.config, args.generated_script)):
                raise ValueError('Use resource discovery or a task inspection, not both')
            result = resources(args.resources)
        elif all((args.pipeline_root, args.config, args.generated_script)):
            result = inspect(args.pipeline_root, args.config, args.generated_script)
        else:
            raise ValueError('Supply pipeline-root, config and generated-script together')
        print(json.dumps(result, sort_keys=True))
        sys.exit(1 if result.get('issues') else 0)
    except (ValueError, KeyError, OSError, configparser.Error) as error:
        print(json.dumps({'status': 'error', 'error': str(error)}))
        sys.exit(1)
