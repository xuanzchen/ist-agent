"""Run one memory-experiment task in a fresh, isolated workspace and record what happened.

    python experiments/memory/run_task.py TASK.yaml --name RUN --condition learn|frozen|off|source [--memory DIR]

learn: the session's memory is DIR and the agent may add to it; frozen: DIR, read-only; off: no
memory; source: no memory and no contract (the processing-source profile: basic tools only, the
contracts hidden). The session sees only its workspace, the shared inputs (prepare.py), the pipeline
checkout and the iST installation. Earlier runs, evaluation outputs, notes and the lab's results
are hidden, because old session logs hold experience too and reference outputs could be copied.
The supervisor (scripts/supervise.py) drives the agent; afterwards the outputs are compared with
the lab's and the run's failures, wasted CPU hours and model cost are written to
<workspace>/results.yaml and a row of .local/experiments/runs/results.tsv. Run inside a Slurm job.
"""
from __future__ import annotations

import argparse
import csv
import filecmp
import getpass
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from supervise import submissions      # noqa: E402

EXP = ROOT / '.local/experiments'
RUNS = EXP / 'runs'
BWRAP = '/gpfs/share/home/2300012257/codex/tools/bwrap/bwrap'     # not installed on every compute node
MEMORY = ROOT / 'memory'
# What a session sees of the home folder; the rest (other projects, results, assistants' histories) is hidden.
HOME_SHOWN = ['.bashrc', '.bash_profile', '.profile', '.cargo', '.gitconfig', '.conda/environments.txt', 'anaconda3',
              '11_softwares', '.codex/auth.json', '.codex/config.toml']
LOCAL_SHOWN = {'envs', 'network', 'agent-site.json'}
FAILED = {'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY', 'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE'}
COLUMNS = ['run', 'task', 'condition', 'success', 'fovs_matching', 'failed_submissions', 'failed_jobs',
           'failed_cpu_hours', 'cpu_hours', 'usd', 'wakes', 'minutes', 'memory_hits', 'experience_recorded']


def load_task(path: Path) -> dict:
    """A task file, merged over the file its `base` key names (paths relative to the task)."""
    task = yaml.safe_load(Path(path).read_text())
    if task.get('base'):
        base = load_task(Path(path).parent / task.pop('base'))
        task = {**base, **task}
    return task


def sandbox(workspace: Path, native: Path, condition: str, memory: Path | None, hidden: list[str]) -> list[str]:
    """The session's view: the home folder holds only HOME_SHOWN, read-only; the repository is
    read-only, without its history (the tasks and answers are committed), experiments/, docs/ (which
    tell what earlier runs met) and every part of .local but LOCAL_SHOWN and Magenta's checkout;
    the task's `hidden` paths are empty. Condition source hides the contracts too."""
    home, local = Path.home(), ROOT / '.local'
    args = [BWRAP, '--dev-bind', '/', '/', '--tmpfs', str(home), '--tmpfs', '/tmp']
    for name in HOME_SHOWN:                # start-up files, software, the model's login; conda can be used, not changed
        if (home / name).exists():
            args += ['--ro-bind', str(home / name), str(home / name)]
    args += ['--ro-bind', str(ROOT), str(ROOT)]
    for path in [ROOT / '.git', ROOT / 'experiments', ROOT / 'docs', *(p for p in sorted(local.iterdir()) if p.name not in LOCAL_SHOWN),
                 *([ROOT / 'contracts'] if condition == 'source' else []), *map(Path, hidden)]:
        if path.is_dir():
            args += ['--tmpfs', str(path)]
    args += ['--ro-bind', str(local / 'references/Magenta'), str(local / 'references/Magenta'),
             '--bind', str(workspace), str(workspace), '--ro-bind', str(EXP / 'data'), str(EXP / 'data'),
             '--ro-bind', str(native), str(native)]
    if condition in ('off', 'source'):
        args += ['--tmpfs', str(MEMORY)]
    elif condition == 'frozen':
        args += ['--ro-bind', str(memory), str(MEMORY)]
    else:
        args += ['--bind', str(memory), str(MEMORY)]
    return args + ['--die-with-parent', '--chdir', str(workspace)]


def experience(memory: Path | None, pipeline: str) -> int:
    path = memory / f'{pipeline}.yaml' if memory else None
    if not path or not path.is_file():
        return 0
    return len((yaml.safe_load(path.read_text()) or {}).get('experience') or [])


def sacct(workspace: Path, job_ids: set[str], since: float) -> list[dict]:
    """Every allocation (array tasks one by one) of the given jobs and of any job of this user that
    ran from inside the workspace since the run started, a submission the record missed."""
    start = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(since - 60))
    out = subprocess.run(['sacct', '-n', '-P', '-X', '-u', getpass.getuser(), '-S', start, '-E', 'now',
                          '--format', 'JobID,State,CPUTimeRAW,WorkDir'], capture_output=True, text=True).stdout
    rows, inside = [], str(workspace)
    for line in out.splitlines():
        job, state, cpu, workdir = (line.split('|', 3) + ['', '', '', ''])[:4]
        if job.split('_')[0] in job_ids or workdir == inside or workdir.startswith(inside + '/'):
            rows.append({'job': job, 'state': state.split()[0] if state else '', 'cpu_seconds': int(cpu or 0)})
    return rows


def newest(workspace: Path, pattern: str) -> Path | None:
    found = [p for p in workspace.glob(pattern) if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def counts_in_report(report: Path, fovs: set[str] | None) -> Counter:
    """Gene counts of the given positions from the lab's gene_normalization_report.tsv, which
    lists every counted spot (position, raw label, gene symbol, suffix)."""
    counts = Counter()
    with report.open() as rows:
        next(rows)
        for row in rows:
            position, _, symbol = row.rstrip('\n').split('\t')[:3]
            if fovs is None or position in fovs:
                counts[symbol] += 1
    return counts


def further_checks(workspace: Path, task: dict) -> list[dict]:
    """The task's `checks`, beyond the decoded spots, against the lab's outputs:
      gene_counts     {ours, reference}  our gene count table equals the lab's counts of these
                                         fields of view, taken from its normalization report
      identical_files {ours, reference}  per field of view (and per `channel`, if listed)
      same_lines      {ours, reference, starting}  the lines starting so are the same
    Patterns take {sample}, {fov} and {channel}; `ours` is a glob inside the workspace."""
    out = []
    for check in task.get('checks') or []:
        kind, fill = check['kind'], {'sample': task['sample']}
        if kind == 'gene_counts':
            ours = newest(workspace, check['ours'].format(**fill))
            reference = counts_in_report(Path(check['reference'].format(**fill)), set(task['fovs']))
            mine = {}
            if ours:
                with ours.open() as table:
                    mine = {r['gene_symbol']: int(r['gene_counts']) for r in csv.DictReader(table)}
            differ = sorted(g for g in set(reference) | set(mine) if reference.get(g, 0) != mine.get(g, 0))
            out.append({'check': 'gene counts', 'ours': str(ours) if ours else None,
                        'ok': bool(reference) and bool(ours) and not differ, 'genes': len(reference),
                        'spots': sum(reference.values()), 'differing_genes': len(differ), 'examples': differ[:5]})
            continue
        for fov in task['fovs']:
            for channel in check.get('channel') or [None]:
                fill.update(fov=fov, channel=channel)
                ours = newest(workspace, check['ours'].format(**fill))
                reference = Path(check['reference'].format(**fill))
                label = ' '.join(x for x in (kind.replace('_', ' '), channel, fov) if x)
                if not ours or not reference.is_file():
                    out.append({'check': label, 'ours': str(ours) if ours else None, 'ok': False})
                elif kind == 'identical_files':
                    out.append({'check': label, 'ours': str(ours), 'ok': filecmp.cmp(ours, reference, shallow=False)})
                else:
                    lines = [[x.strip() for x in p.read_text(errors='replace').splitlines()
                              if x.strip().startswith(check['starting'])] for p in (ours, reference)]
                    out.append({'check': label, 'ours': str(ours), 'ok': bool(lines[1]) and lines[0] == lines[1],
                                'lines': lines[0][:3], 'reference_lines': lines[1][:3]})
    return out


def collect(workspace: Path, task: dict, condition: str, memory: Path | None, before: int, started: float) -> dict:
    sample = task['sample']
    matches = []
    for fov in task['fovs']:
        reference = Path(task['reference'].format(sample=sample, fov=fov))
        ours = sorted(workspace.glob(task['output'].format(sample=sample, fov=fov)))
        matches.append({'fov': fov, 'ours': str(ours[0]) if ours else None,
                        'identical': bool(ours) and reference.is_file() and filecmp.cmp(ours[0], reference, shallow=False)})
    checks = further_checks(workspace, task)
    runs = [json.loads(p.read_text()) for p in sorted((workspace / '.ist/runs').glob('*/run.json'))]
    calls = submissions(workspace)
    jobs = sacct(workspace, {s['job'] for s in calls if s['job']} | {str(j) for r in runs for j in r.get('job_ids', [])},
                 started)
    usd, tokens, memory_hits = 0.0, 0, set()
    for events in (workspace / '.ist/sessions').glob('processing-*/events.jsonl'):
        for line in events.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('event') == 'assistant_end':
                usage = event.get('usage') or {}
                usd += float((usage.get('cost') or {}).get('total') or 0)
                tokens += (usage.get('input') or 0) + (usage.get('cacheRead') or 0) + (usage.get('output') or 0)
            if event.get('type') == 'tool_execution_end' and str(event.get('toolName', '')).startswith('ist_'):
                text = json.dumps(event.get('result'))
                memory_hits |= {part.split('"')[0].split('\\')[0] for part in text.split('memory/')[1:]}
    log = workspace / '.ist/supervise.log'
    return {
        'run': workspace.name, 'task': task['id'], 'condition': condition,
        'success': all(m['identical'] for m in matches) and all(c['ok'] for c in checks),
        'fovs_matching': sum(m['identical'] for m in matches), 'matches': matches, 'checks': checks,
        'runs_started': sum(1 for r in runs if r.get('submitted')),
        'submissions': len(calls), 'failed_submissions': sum(1 for s in calls if s['status'] != 0),
        'failed_jobs': sum(1 for j in jobs if j['state'] in FAILED),
        'failed_cpu_hours': round(sum(j['cpu_seconds'] for j in jobs if j['state'] in FAILED) / 3600, 2),
        'cpu_hours': round(sum(j['cpu_seconds'] for j in jobs) / 3600, 2),
        'usd': round(usd, 2), 'tokens': tokens,
        'wakes': log.read_text().count('wake:') if log.exists() else 0,
        'minutes': round((time.time() - started) / 60),
        'memory_hits': sorted(memory_hits), 'experience_recorded': experience(memory, task['pipeline']) - before,
        'done': 'agent reported DONE' in (log.read_text() if log.exists() else ''),
    }


def egress() -> dict:
    """The proxy model sessions reach the internet through: IST_EGRESS_HOST and IST_EGRESS_PORT,
    else the site settings' agent.egress_host and agent.egress_port."""
    site = Path(os.environ.get('IST_AGENT_SITE_FILE') or ROOT / '.local/agent-site.json')
    agent = (json.loads(site.read_text()).get('agent') or {}) if site.is_file() else {}
    host = os.environ.get('IST_EGRESS_HOST') or agent.get('egress_host')
    port = os.environ.get('IST_EGRESS_PORT') or agent.get('egress_port')
    if not host or not port:
        sys.exit(f'no proxy address: set agent.egress_host and agent.egress_port in {site}')
    return {'IST_EGRESS_HOST': str(host), 'IST_EGRESS_PORT': str(port)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('task', type=Path)
    parser.add_argument('--name', required=True, help='run name, the workspace folder under .local/experiments/runs')
    parser.add_argument('--condition', choices=('learn', 'frozen', 'off', 'source'), required=True)
    parser.add_argument('--memory', type=Path, help='memory folder for learn and frozen')
    parser.add_argument('--hours', type=float, default=12)
    parser.add_argument('--resume', action='store_true',
                        help='continue this run in its workspace, after the job following it was stopped')
    args = parser.parse_args()
    task = load_task(args.task)
    if args.condition in ('learn', 'frozen') and not args.memory:
        parser.error('learn and frozen need --memory')
    memory = args.memory.resolve() if args.memory else None
    if memory:
        memory.mkdir(parents=True, exist_ok=True)
    workspace = RUNS / args.name
    contract = yaml.safe_load((ROOT / 'contracts' / task['pipeline'] / 'pipeline.yaml').read_text())
    native = EXP / f"native-{contract['source']['revision'][:7]}"
    if args.resume:
        saved = yaml.safe_load((workspace / 'inputs/run.yaml').read_text()) if (workspace / 'inputs/run.yaml').is_file() else None
        if not saved or (Path(saved['task']).resolve(), saved['condition'], saved['memory']) != \
                (args.task.resolve(), args.condition, str(memory)):
            sys.exit(f'{workspace} holds no run of this task, condition and memory to continue')
        before = saved.get('experience_before', 0)
        started = saved.get('started') or (workspace / 'inputs/request.txt').stat().st_mtime
    else:
        if workspace.exists():
            sys.exit(f'{workspace} exists; every run needs a fresh workspace (or pass --resume)')
        (workspace / 'inputs').mkdir(parents=True)
        (workspace / '.ist').mkdir()
        if args.condition in ('off', 'source'):
            (workspace / '.ist/memory-off').touch()
        shutil.copy(ROOT / task['config'], workspace / 'inputs' / Path(task['config']).name)
        request = task['request'].format(workspace=workspace, data=EXP / 'data' / task.get('data_folder', task['sample']) / '01_data', native=native,
                                         config=workspace / 'inputs' / Path(task['config']).name,
                                         fovs=', '.join(task['fovs']), sample=task['sample'])
        (workspace / 'inputs/request.txt').write_text(request)
        before, started = experience(memory, task['pipeline']), time.time()
        yaml.safe_dump({**vars(args), 'task': str(args.task), 'memory': str(memory), 'started': started,
                        'experience_before': before}, (workspace / 'inputs/run.yaml').open('w'), default_flow_style=False)
    os.environ.update({**egress(), 'IST_SESSION_SECONDS': '1800', 'IST_MAX_TOOL_CALLS': '200',
                       'IST_PROCESSING_PROFILE': 'processing-source' if args.condition == 'source' else 'processing'})
    prefix = ['bash', str(ROOT / '.local/network/with-egress.sh')] + \
        sandbox(workspace, native, args.condition, memory, task.get('hidden', [])) + \
        ['env', f"IST_EGRESS_WRAPPER={ROOT / '.local/network/passthrough.sh'}"]
    os.environ['IST_SUPERVISE_PREFIX'] = ' '.join(map(str, prefix))
    subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                    str(workspace / 'inputs/request.txt'), '--hours', str(args.hours)])
    result = collect(workspace, task, args.condition, memory, before, started)
    (workspace / 'results.yaml').write_text(yaml.safe_dump(result, sort_keys=False, width=110))
    table = RUNS / 'results.tsv'
    new = not table.exists()
    with table.open('a') as out:
        if new:
            out.write('\t'.join(COLUMNS) + '\n')
        out.write('\t'.join(str(result[c]) if not isinstance(result[c], list) else ','.join(result[c]) for c in COLUMNS) + '\n')
    print(yaml.safe_dump({c: result[c] for c in COLUMNS}, sort_keys=False))


if __name__ == '__main__':
    main()
