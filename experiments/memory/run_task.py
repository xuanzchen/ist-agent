"""Run one memory-experiment task in a fresh, isolated workspace and record what happened.

    python experiments/memory/run_task.py TASK.yaml --name RUN --condition learn|frozen|off|source [--memory DIR]

learn: the session's memory is DIR and the agent may add to it; frozen: DIR, read-only; off: no
memory; source: no memory and no contract (the processing-source profile: basic tools only, the
contracts hidden). The session sees only its workspace, the shared inputs (prepare.py), the pipeline
checkout and the iST installation. Earlier runs, evaluation outputs, notes and the lab's results
are hidden, because old session logs hold experience too and reference outputs could be copied.
The supervisor (scripts/supervise.py) drives the agent; afterwards experiments/benchmark/grade.py
grades the outputs and the answer, and they and the run's failures, wasted CPU hours and model cost are written to
<workspace>/results.yaml and a row of .local/experiments/runs/results.tsv. A task with a `seed` (a starting
state, such as a stopped run) runs at runs/seeded-<task id>, the path the state was made at: a copy, times
kept, is put there first, and after grading the workspace is renamed RUN. Run inside a Slurm job.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'experiments/benchmark'))
from grade import grade, load_tasks    # noqa: E402
from supervise import JOBS, submissions    # noqa: E402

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
    """A task file, merged over the file its `base` key names (paths relative to the task); or
    FILE#ID, task ID of a benchmark task file, whose `data` paths are then named in the request."""
    if '#' in str(path):
        file, tid = str(path).split('#', 1)
        named = yaml.safe_load(Path(file).read_text()).get('data') or {}
        return {**load_tasks(Path(file))[tid], 'named': {k: str(ROOT / v) for k, v in named.items()}}
    task = yaml.safe_load(Path(path).read_text())
    if task.get('base'):
        base = load_task(Path(path).parent / task.pop('base'))
        task = {**base, **task}
    return task


def request_of(task: dict, workspace: Path, native: Path, config: Path | None) -> str:
    """The request with its placeholders filled; other braces (JSON examples) are kept. {data} is the
    task's copy in .local/experiments/data (its 01_data, where there is one)."""
    data = EXP / 'data' / str(task.get('data_folder') or task.get('sample'))
    values = {**task.get('named', {}), 'workspace': workspace, 'native': native, 'checkout': native, 'config': config,
              'data': data / '01_data' if (data / '01_data').is_dir() else data,
              'fovs': ', '.join(task.get('fovs') or []), 'sample': task.get('sample'),
              'env': ROOT / task['env'] if task.get('env') else None}
    return re.sub(r'\{(\w+)\}', lambda m: str(values[m[1]]) if values.get(m[1]) is not None else m[0], task['request'])


def session_home(workspace: Path) -> Path:
    """HOME of a run's sessions and of the jobs they submit (sbatch passes it on): <workspace>/.ist/home,
    with links to HOME_SHOWN. What the agent puts in its home, such as MERlin's ~/.merlinenv, lasts
    from session to session and reaches its jobs, as on a real cluster, and never the real home. Its
    .bash_profile runs the real one and then puts the job record on PATH, because Magenta passes its
    tools HOME but not PATH, and they run commands in a login shell."""
    home = workspace / '.ist/home'
    home.mkdir(parents=True, exist_ok=True)
    profile = home / '.bash_profile'
    if not profile.exists():
        real = Path.home() / '.bash_profile'
        profile.write_text(f'[ -f {real} ] && . {real}\n'
                           f'export PATH="{workspace / ".ist/bin"}:$PATH" IST_JOB_RECORD="{workspace / JOBS}"\n')
    for name in HOME_SHOWN:
        real, link = Path.home() / name, home / name
        if real.exists() and not link.exists() and not link.is_symlink():
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(real)
    return home


def sandbox(workspace: Path, native: Path, condition: str, memory: Path | None, hidden: list[str]) -> list[str]:
    """The session's view: the home folder holds only HOME_SHOWN, read-only, and HOME is the run's own
    (session_home); the repository is read-only, without its history (the tasks and answers are
    committed), experiments/, docs/ (which tell what earlier runs met) and every part of .local but
    LOCAL_SHOWN and Magenta's checkout; the task's `hidden` paths are empty. Condition source hides
    the contracts too."""
    home, local = Path.home(), ROOT / '.local'
    args = [BWRAP, '--dev-bind', '/', '/', '--tmpfs', str(home), '--tmpfs', '/tmp',
            '--setenv', 'HOME', str(session_home(workspace))]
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


def collect(workspace: Path, task: dict, condition: str, memory: Path | None, before: int, started: float) -> dict:
    graded = grade(task, workspace)
    runs = [json.loads(p.read_text()) for p in sorted((workspace / '.ist/runs').glob('*/run.json'))]
    calls = submissions(workspace)
    jobs = sacct(workspace, {s['job'] for s in calls if s['job']} | {str(j) for r in runs for j in r.get('job_ids', [])},
                 started)
    usd, tokens, memory_hits, models = 0.0, 0, set(), set()
    for events in (workspace / '.ist/sessions').glob('processing-*/events.jsonl'):
        for line in events.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('event') == 'assistant_end':
                models.add(event.get('model'))
                usage = event.get('usage') or {}
                usd += float((usage.get('cost') or {}).get('total') or 0)
                tokens += (usage.get('input') or 0) + (usage.get('cacheRead') or 0) + (usage.get('output') or 0)
            if event.get('type') == 'tool_execution_end' and str(event.get('toolName', '')).startswith('ist_'):
                text = json.dumps(event.get('result'))
                memory_hits |= {part.split('"')[0].split('\\')[0] for part in text.split('memory/')[1:]}
    log = workspace / '.ist/supervise.log'
    return {
        'run': workspace.name, 'task': task['id'], 'condition': condition, 'model': ','.join(sorted(filter(None, models))),
        'success': graded['passed'], 'score': graded['score'],
        'fovs_matching': sum(c['ok'] for c in graded['checks'] if c['check'].startswith('decoded spots')),
        'checks': graded['checks'],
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


def seeded_path(task: dict) -> Path:
    """Where a task with a `seed` runs: the path its starting state was made at, so the paths inside hold."""
    return RUNS / f"seeded-{task['id']}"


def seed_workspace(task: dict, workspace: Path) -> None:
    """Copy the task's starting state into the fresh workspace, times kept, and list its files with their
    modification times in <workspace>.seeded.json beside it, for the grader's `unchanged` checks."""
    workspace.mkdir(parents=True)
    subprocess.run(['cp', '-a', f"{ROOT / task['seed']}/.", str(workspace)], check=True)
    files = {}
    for folder, _, names in os.walk(workspace):          # links (the data) are listed, not followed
        for name in names:
            path = Path(folder) / name
            if path.is_file() and not path.is_symlink():
                files[str(path.relative_to(workspace))] = path.stat().st_mtime
    (workspace.parent / f'{workspace.name}.seeded.json').write_text(json.dumps(files))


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
    parser.add_argument('--model', help="the session's model id (IST_MODEL_ID); default: the site settings'")
    parser.add_argument('--resume', action='store_true',
                        help='continue this run in its workspace, after the job following it was stopped')
    args = parser.parse_args()
    task = load_task(args.task)
    if args.condition in ('learn', 'frozen') and not args.memory:
        parser.error('learn and frozen need --memory')
    memory = args.memory.resolve() if args.memory else None
    if memory:
        memory.mkdir(parents=True, exist_ok=True)
    workspace = seeded_path(task) if task.get('seed') else RUNS / args.name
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
        if task.get('seed'):
            seed_workspace(task, workspace)
        (workspace / 'inputs').mkdir(parents=True, exist_ok=True)
        (workspace / '.ist').mkdir()
        if args.condition in ('off', 'source'):
            (workspace / '.ist/memory-off').touch()
        config = workspace / 'inputs' / Path(task['config']).name if task.get('config') else None
        if config:
            shutil.copy(ROOT / task['config'], config)
        (workspace / 'inputs/request.txt').write_text(request_of(task, workspace, native, config))
        before, started = experience(memory, task['pipeline']), time.time()
        yaml.safe_dump({**vars(args), 'task': str(args.task), 'memory': str(memory), 'started': started,
                        'experience_before': before}, (workspace / 'inputs/run.yaml').open('w'), default_flow_style=False)
    os.environ.update({**egress(), 'IST_SESSION_SECONDS': '1800', 'IST_MAX_TOOL_CALLS': '200',
                       'IST_PROCESSING_PROFILE': 'processing-source' if args.condition == 'source' else 'processing',
                       **({'IST_MODEL_ID': args.model} if args.model else {})})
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
    if task.get('seed'):                   # free the seed's path for the next attempt
        snapshot = workspace.parent / f'{workspace.name}.seeded.json'
        workspace.rename(RUNS / args.name)
        snapshot.rename(RUNS / f'{args.name}.seeded.json')


if __name__ == '__main__':
    main()
