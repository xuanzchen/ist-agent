"""Source facts for annotation. Read text/AST only; never import a target package."""
import ast
import configparser
import json
from pathlib import Path
import subprocess

from inspect_autostarfinder import registry
from ist_runtime import pipeline
from ist_runtime.control import sha256

IGNORED = {'.git', '.ist', '.local', '.venv', 'venv', '__pycache__', 'node_modules'}


def revision(root):
    if not (root / '.git').exists():
        return None
    result = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'],
                            capture_output=True, text=True, timeout=30)
    return result.stdout.strip() if result.returncode == 0 else None


def sources(root):
    if (root / '.git').exists():
        names = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
                                         '--exclude-standard'], timeout=30).decode().split('\0')
    else:
        import os
        names = []
        for directory, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name not in IGNORED]
            names.extend(str((Path(directory) / name).relative_to(root)) for name in files)
    result = {}
    for name in sorted(set(names) - {'', *pipeline.DOCUMENTS, pipeline.PUBLISHING}):
        if name.startswith('.annotation-') or any(part in IGNORED for part in Path(name).parts):
            continue
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Source annotation requires local regular files: ' + name)
        if path.is_file():
            result[name] = sha256(path)
    return result


def symbols(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # Notebook magics and non-Python cells need source review.
    result = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            result.append({'name': node.name, 'parameters': [a.arg for a in args],
                           'lines': [node.lineno, node.end_lineno]})
    return result


def autostarfinder(root):
    generator = '01_upstream_pipeline/generator_upstream_pipeline.py'
    config = '01_upstream_pipeline/batch_config.upstream.ini'
    if not (root / generator).is_file() or not (root / config).is_file():
        return None
    parser = configparser.ConfigParser(inline_comment_prefixes=(';',))
    parser.read(root / config)
    parser['DEFAULT']['auto_starfinder'] = str(root / '01_upstream_pipeline')
    stages = []
    for name, spec in registry(root / generator):
        wrapper = Path(parser['DEFAULT'][spec['wrapper_key']]).resolve()
        if not wrapper.is_relative_to(root) or not wrapper.is_file():
            raise ValueError('Unresolved native wrapper: ' + spec['wrapper_key'])
        stages.append({'id': name, **spec, 'wrapper': str(wrapper.relative_to(root))})
    return {'kind': 'autostarfinder', 'generator': generator, 'config': config, 'stages': stages}


def inventory(root):
    files, candidates = sources(root), []
    for name in files:
        path = root / name
        if path.suffix == '.py':
            candidates.append({'path': name, 'kind': 'python', 'symbols': symbols(path.read_text())})
        elif path.suffix == '.ipynb':
            cells = json.loads(path.read_text()).get('cells', [])
            candidates.append({'path': name, 'kind': 'notebook', 'cells': [
                {'index': i, 'tags': cell.get('metadata', {}).get('tags', []),
                 'symbols': symbols(''.join(cell.get('source', [])))}
                for i, cell in enumerate(cells) if cell.get('cell_type') == 'code']})
        elif path.suffix in ('.sh', '.m', '.R', '.r', '.cwl', '.nf') or path.name == 'Snakefile':
            candidates.append({'path': name, 'kind': 'source'})
    return {'revision': revision(root), 'files': files, 'candidates': candidates, 'native': autostarfinder(root)}


def native_errors(index, execution):
    """Optional native facts constrain execution, not scientific step IDs or order."""
    native = index['native']
    if not native:
        return []
    errors = []

    def gap(code, field, message):
        errors.append({'code': code, 'step': None, 'field': '/execution.yaml' + field, 'message': message})

    expected = {s['id']: s for s in native['stages']}
    tasks = {t['id']: t for t in execution['tasks']}
    if set(tasks) != set(expected):
        gap('native_coverage', '/tasks', 'Execution tasks must cover the native registry: ' + ', '.join(expected))
    for name in tasks.keys() & expected.keys():
        spec, task = expected[name], tasks[name]
        if spec['wrapper'] not in task['code']:
            gap('wrapper', '/tasks/' + name + '/code', 'Missing native wrapper: ' + spec['wrapper'])
        switch = task.get('enabled_by', {})
        if switch.get('file') != native['config'] or switch.get('key') != spec['run_key']:
            gap('execution_binding', '/tasks/' + name + '/enabled_by', 'Use native run switch: ' + spec['run_key'])
    for i, binding in enumerate(execution['bindings']):
        source, task = binding['source'], binding.get('task')
        if source['kind'] != 'config' or source['file'] != native['config'] or task not in expected:
            continue
        flags = [flag for key, flag in expected[task]['args'] if key == source['key']]
        if flags and binding.get('argument') != (flags[0] if len(flags) == 1 else flags):
            gap('parameter_binding', f'/bindings/{i}/argument', 'Native argument binding differs: ' + ', '.join(flags))
        elif not flags and 'argument' in binding:
            gap('parameter_binding', f'/bindings/{i}/source', 'INI key is not passed by this native task')
    return errors
