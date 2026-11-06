"""Run one memory-experiment task in a fresh, isolated workspace and record what happened.

    python experiments/memory/run_task.py FILE#ID --name RUN --condition learn|frozen|off|source [--memory DIR]

As in Bio-Babel the conditions differ only in tools: source has the basic tools
(processing-source profile); off and frozen add ist_read_contract and ist_check_run and a note on
using them (processing-contract), without memory (off) or with DIR as read-only memory (frozen);
learn adds ist_record_experience, into DIR, and a note on recording (processing-contract-learn).
No session sees the contracts or memory as files: the contract tools' servers run outside the sandbox
(contract_servers). The session sees only its workspace, the shared inputs (prepare.py), the pipeline
checkout and the iST installation. Earlier runs, evaluation outputs, notes and the lab's results
are hidden, because old session logs hold experience too and reference outputs could be copied.
So is the run's own record (condition, model, task), kept beside the workspace as <workspace>.run.yaml,
and squeue, sacct and scancel show the session only its workspace's jobs (scripts/workspace-slurm),
not the harness's job it runs in. Every request ends with FINISH, so that a complete first reply ends the run.
The supervisor (scripts/supervise.py) drives the agent; afterwards experiments/benchmark/grade.py
grades the outputs and the answer, and they and the run's failures, wasted CPU hours and model cost are written to
<workspace>/results.yaml and a row of .local/experiments/runs/results.tsv. A task with a `seed` (a starting
state, such as a stopped run) runs at runs/seeded-<task id>, the path the state was made at: a copy, times
kept, is put there first, and after grading the workspace is renamed RUN; while a run of the same task in
another chain holds that path, the run waits for it. Run inside a Slurm job.
"""
from __future__ import annotations

import argparse
import fnmatch
import getpass
import json
import os
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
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
SOCAT = shutil.which('socat') or str(ROOT / '.local/tools/socat')    # nor is socat (a copy of the system one)
MEMORY = ROOT / 'memory'
SLURM_WRAPPERS = {'sbatch': 'scripts/sbatch-record', 'squeue': 'scripts/workspace-slurm',
                  'sacct': 'scripts/workspace-slurm', 'scancel': 'scripts/workspace-slurm'}
# Deleted from a run's workspace once it is graded (the user, 2026-11-06): Auto_starFinder's registered images,
# about 95% of a run's 21-69 GB; its spots, logs, configs and the session traces stay.
PRUNE = {'auto_starfinder': ('*_registered_round*.tif', '*Registered_image.mat', '*registeredImages_t*.mat')}
SLURM_HIDDEN = '/tmp/ist-slurm'     # in the sandbox, the scheduler's own commands; the wrappers lie over theirs
# What a session sees of the home folder; the rest (other projects, results, assistants' histories) is hidden.
HOME_SHOWN = ['.bashrc', '.bash_profile', '.profile', '.cargo', '.gitconfig', '.conda/environments.txt', 'anaconda3',
              '11_softwares', '.codex/auth.json', '.codex/config.toml']
LOCAL_SHOWN = {'envs', 'network', 'agent-site.json'}
NO_MEMORY = ('off', 'source')
PROFILE = {'source': 'processing-source', 'off': 'processing-contract', 'frozen': 'processing-contract',
           'learn': 'processing-contract-learn'}
FAILED = {'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY', 'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE'}
# A job Slurm saw end well failed all the same when its log says so: MERlin exits 0 when its steps fail.
FAILED_LOG = re.compile(rb'Traceback \(most recent call last\)|Exiting because a job execution failed')
FINISH = 'When you have answered or done everything this request asks for, begin your reply with DONE.'
SEED_WAIT_HOURS = 12          # how long a seeded run waits for its path (schedule.py adds it to the job's time)
EGRESS_WAIT_HOURS = 12        # how long a run waits for the model's proxy before it starts (likewise)
COLUMNS = ['run', 'task', 'condition', 'success', 'fovs_matching', 'failed_submissions', 'failed_jobs',
           'failed_cpu_hours', 'cpu_hours', 'usd', 'wakes', 'minutes', 'memory_hits', 'experience_recorded']


def load_task(path: Path) -> dict:
    """FILE#ID, task ID of a benchmark task file, whose `data` paths are then named in the request;
    or a file holding one task."""
    if '#' in str(path):
        file, tid = str(path).split('#', 1)
        named = yaml.safe_load(Path(file).read_text()).get('data') or {}
        return {**load_tasks(Path(file))[tid], 'named': {k: str(ROOT / v) for k, v in named.items()}}
    return yaml.safe_load(Path(path).read_text())


def request_of(task: dict, workspace: Path, native: Path, config: Path | None) -> str:
    """The request with its placeholders filled; other braces (JSON examples) are kept; then FINISH.
    {data} is the task's copy in .local/experiments/data (its 01_data, where there is one)."""
    data = EXP / 'data' / str(task.get('data_folder') or task.get('sample'))
    values = {**task.get('named', {}), 'workspace': workspace, 'native': native, 'checkout': native, 'config': config,
              'data': data / '01_data' if (data / '01_data').is_dir() else data,
              'fovs': ', '.join(task.get('fovs') or []), 'sample': task.get('sample'),
              'env': ROOT / task['env'] if task.get('env') else None}
    filled = re.sub(r'\{(\w+)\}', lambda m: str(values[m[1]]) if values.get(m[1]) is not None else m[0], task['request'])
    return f'{filled.rstrip()}\n\n{FINISH}\n'


def run_record(workspace: Path) -> Path:
    """The run's condition, model, task and start, beside the workspace, where its sessions cannot read it."""
    return workspace.parent / f'{workspace.name}.run.yaml'


def own_jobs_only(workspace: Path) -> None:
    """squeue, sacct and scancel as the sessions and their jobs see them (the record's folder is first
    on their PATH): scripts/workspace-slurm, which shows only the workspace's jobs."""
    folder = workspace / '.ist/bin'
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('squeue', 'sacct', 'scancel'):
        if not (folder / name).is_symlink():
            (folder / name).symlink_to(ROOT / 'scripts/workspace-slurm')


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


def editable_clones(native: Path) -> list[Path]:
    """Reference clones that a shown environment imports its pipeline from (an editable install) and
    that are at the native checkout's revision: the sandbox hides them, so it shows the checkout there."""
    def revision(path) -> str:
        return subprocess.run(['git', '-C', str(path), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    clones = set()
    for finder in (ROOT / '.local/envs').glob('*/lib/python*/site-packages/__editable__*finder.py'):
        mapping = next((line for line in finder.read_text().splitlines() if line.startswith('MAPPING')), '')
        for target in re.findall(r"'(/[^']+)'", mapping):          # {'merlin': '/.../MERlin-zhuang/merlin'}
            top = subprocess.run(['git', '-C', target, 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
            if top.returncode == 0 and Path(top.stdout.strip()).is_relative_to(ROOT / '.local/references'):
                clones.add(Path(top.stdout.strip()))
    return sorted(c for c in clones if revision(c) and revision(c) == revision(native))


@contextmanager
def contract_servers(workspace: Path, memory: Path | None):
    """The contract tools' MCP servers, run outside the sandbox, which hides the contracts and memory
    (as in Bio-Babel, the contract is reached only through its tools): socat listeners in a node-local
    folder that the sandbox shows as /tmp/ist-mcp, where packages/iST/mcp/run.sh relays to them.
    memory: the server's memory folder (none: an empty one; the workspace's memory-off holds anyway).
    SOCAT is copied there too, for the relay on a node without socat."""
    folder = Path(tempfile.mkdtemp(prefix='ist-mcp-', dir='/tmp'))
    shutil.copy2(SOCAT, folder / 'socat')
    env = {**os.environ, 'IST_MEMORY_DIR': str(memory or folder / 'no-memory'), 'IST_WORKSPACE': str(workspace)}
    run_sh = ROOT / 'packages/iST/mcp/run.sh'
    with (workspace / '.ist/contract-servers.log').open('a') as log:
        listeners = [subprocess.Popen([SOCAT, f'UNIX-LISTEN:{folder}/{name}.sock,fork,mode=600', f'EXEC:bash {run_sh} {options}'],
                                      env=env, cwd=workspace, stderr=log)
                     for name, options in (('read', '--with-memory'), ('run', '--with-memory --tools run'))]
        try:
            for _ in range(100):
                if all((folder / f'{name}.sock').is_socket() for name in ('read', 'run')):
                    break
                time.sleep(0.1)
            yield folder
        finally:
            for listener in listeners:
                listener.terminate()
                listener.wait()
            shutil.rmtree(folder, ignore_errors=True)


def sandbox(workspace: Path, native: Path, hidden: list[str], servers: Path | None = None) -> list[str]:
    """The session's view, the same in every arm: the home folder holds only HOME_SHOWN, read-only, and
    HOME is the run's own (session_home); the repository is read-only, without its history (the tasks
    and answers are committed), experiments/, docs/ (which tell what earlier runs met), tests/ (which
    quote answers), contracts, memory and every part of .local but LOCAL_SHOWN and Magenta's checkout; the task's `hidden` paths
    are empty. servers: the contract_servers folder, shown as /tmp/ist-mcp. An environment's editable
    install keeps working: its hidden clone shows the native checkout (editable_clones)."""
    home, local = Path.home(), ROOT / '.local'
    args = [BWRAP, '--dev-bind', '/', '/', '--tmpfs', str(home), '--tmpfs', '/tmp',
            '--setenv', 'HOME', str(session_home(workspace))]
    for name in HOME_SHOWN:                # start-up files, software, the model's login; conda can be used, not changed
        if (home / name).exists():
            args += ['--ro-bind', str(home / name), str(home / name)]
    args += ['--ro-bind', str(ROOT), str(ROOT)]
    for path in [ROOT / '.git', ROOT / 'experiments', ROOT / 'docs', ROOT / 'tests', ROOT / 'contracts', MEMORY,
                 *(p for p in sorted(local.iterdir()) if p.name not in LOCAL_SHOWN), *map(Path, hidden)]:
        if path.is_dir():
            args += ['--tmpfs', str(path)]
    args += ['--ro-bind', str(local / 'references/Magenta'), str(local / 'references/Magenta'),
             '--bind', str(workspace), str(workspace), '--ro-bind', str(EXP / 'data'), str(EXP / 'data'),
             '--ro-bind', str(native), str(native)]
    for clone in editable_clones(native):
        args += ['--ro-bind', str(native), str(clone)]
    if servers:
        args += ['--bind', str(servers), '/tmp/ist-mcp']
    for name, wrapper in SLURM_WRAPPERS.items():     # also by full path: a session once called /usr/bin/sbatch, so
        real = shutil.which(name)                     # its submissions missed the record
        if real and not Path(real).resolve().is_relative_to(ROOT):
            args += ['--ro-bind', real, f'{SLURM_HIDDEN}/{name}', '--ro-bind', str(ROOT / wrapper), real]
    return args + ['--setenv', 'IST_SLURM_BIN', SLURM_HIDDEN, '--die-with-parent', '--chdir', str(workspace)]


def prune(workspace: Path, pipeline: str) -> int:
    """Delete the PRUNE files of a graded run: regular files only, links not followed, .ist untouched.
    Returns the bytes freed."""
    freed = 0
    for folder, dirs, names in os.walk(workspace):
        dirs[:] = [d for d in dirs if d != '.ist']
        for name in names:
            path = Path(folder) / name
            if any(fnmatch.fnmatchcase(name, p) for p in PRUNE.get(pipeline, ())) and stat.S_ISREG(path.lstat().st_mode):
                freed += path.lstat().st_size
                path.unlink()
    return freed


def experience_ids(memory: Path | None, pipeline: str) -> list[str]:
    path = memory / f'{pipeline}.yaml' if memory else None
    if not path or not path.is_file():
        return []
    return [str(e.get('id')) for e in (yaml.safe_load(path.read_text()) or {}).get('experience') or [] if isinstance(e, dict)]


def experience(memory: Path | None, pipeline: str) -> int:
    return len(experience_ids(memory, pipeline))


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


def failed_by_log(workspace: Path, jobs: list[dict]) -> set[str]:
    """The jobs whose log in the workspace (a file named with the job id, as %j names it; outside the
    session folders) ends in a failure (FAILED_LOG), read from its last megabyte."""
    logs = {}
    for folder, dirs, names in os.walk(workspace):
        dirs[:] = [d for d in dirs if d != '.ist']
        for name in names:
            for token in re.findall(r'(?<!\d)\d{4,}(?:_\d+)?(?!\d)', name):
                for key in {token, token.split('_')[0]}:
                    logs.setdefault(key, []).append(Path(folder) / name)
    failed = set()
    for job in jobs:
        for path in logs.get(job['job']) or logs.get(job['job'].split('_')[0]) or []:
            try:
                with path.open('rb') as log:
                    log.seek(max(0, path.stat().st_size - 2 ** 20))
                    if FAILED_LOG.search(log.read()):
                        failed.add(job['job'])
            except OSError:
                continue
    return failed


def collect(workspace: Path, task: dict, condition: str, memory: Path | None, before: int, started: float,
            session_cpu: float = 0) -> dict:
    """The run's grade and costs. A submission is an sbatch call that printed a job id or failed
    (not `sbatch --help`); a failed job is one Slurm ended as failed or whose log shows a failure
    (failed_by_log); cpu_hours is the CPU time allocated to its jobs plus session_cpu, the seconds of
    CPU the sessions used themselves (work run in the agent's shell, and the agent's own client).
    memory_shown: the memory entries a contract tool returned, the overview's index included;
    memory_hits: those returned on a record the session read or in a pre-run check. Both count only
    the `before` entries the memory had when the run started (record_experience appends new ones).
    Whether the session then acted on one is read in its trace."""
    graded = grade(task, workspace)
    runs = [json.loads(p.read_text()) for p in sorted((workspace / '.ist/runs').glob('*/run.json'))]
    calls = [s for s in submissions(workspace) if s['job'] or s['status'] != 0]
    jobs = sacct(workspace, {s['job'] for s in calls if s['job']} | {str(j) for r in runs for j in r.get('job_ids', [])},
                 started)
    logged = failed_by_log(workspace, jobs)
    failed = [j for j in jobs if j['state'] in FAILED or j['job'] in logged]
    usd, tokens, models = 0.0, 0, set()
    shown, memory_hits, args = set(), set(), {}
    entries = experience_ids(memory, task['pipeline'])[:before]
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
            if event.get('type') == 'tool_execution_start':
                args[event.get('toolCallId')] = event.get('args') or {}
            name = str(event.get('toolName', ''))
            if event.get('type') == 'tool_execution_end' and name.startswith('ist_') and name != 'ist_record_experience':
                text = json.dumps(event.get('result'))
                seen = {e for e in entries if re.search(rf'(?<![\w-]){re.escape(e)}(?![\w-])', text)}
                shown |= seen
                if name != 'ist_read_contract' or args.get(event.get('toolCallId'), {}).get('id'):
                    memory_hits |= seen          # on a record the session read, or in a pre-run check
    log = workspace / '.ist/supervise.log'
    return {
        'run': workspace.name, 'task': task['id'], 'condition': condition, 'model': ','.join(sorted(filter(None, models))),
        'success': graded['passed'], 'score': graded['score'],
        'fovs_matching': sum(c['ok'] for c in graded['checks'] if c['check'].startswith('decoded spots')),
        'checks': graded['checks'],
        'runs_started': sum(1 for r in runs if r.get('submitted')),
        'submissions': len(calls), 'failed_submissions': sum(1 for s in calls if s['status'] != 0),
        'failed_jobs': len(failed),
        'failed_cpu_hours': round(sum(j['cpu_seconds'] for j in failed) / 3600, 2),
        'cpu_hours': round((sum(j['cpu_seconds'] for j in jobs) + session_cpu) / 3600, 2),
        'session_cpu_hours': round(session_cpu / 3600, 2),
        'usd': round(usd, 2), 'tokens': tokens,
        'wakes': log.read_text().count('wake:') if log.exists() else 0,
        'minutes': round((time.time() - started) / 60),
        'memory_shown': sorted(shown), 'memory_hits': sorted(memory_hits),
        'experience_recorded': experience(memory, task['pipeline']) - before,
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


def job_ended(job: str) -> bool:
    """Whether Slurm says this job is no longer queued or running (an unclear answer counts as running)."""
    out = subprocess.run(['squeue', '-h', '-j', job], capture_output=True, text=True)
    return (out.returncode == 0 and not out.stdout.strip()) or 'Invalid job id' in out.stderr


def seed_when_free(task: dict, workspace: Path, poll: float = 60, limit: float = SEED_WAIT_HOURS * 3600) -> None:
    """seed_workspace once the seeded path is free: a run of the same task in another chain holds it until it
    ends. Taking the path is atomic (mkdir), so two chains never share it; after `limit` seconds, give up, and at
    once if the holder's Slurm job (in its run record) has ended without freeing the path."""
    waited = 0.0
    while True:
        try:
            return seed_workspace(task, workspace)
        except FileExistsError:
            record = run_record(workspace)
            holder = (yaml.safe_load(record.read_text()) or {}) if record.is_file() else {}
            if holder.get('slurm_job') and job_ended(str(holder['slurm_job'])):
                sys.exit(f"{workspace} is held by run {holder.get('name')}, whose job {holder['slurm_job']} "
                         'ended without freeing it; move that workspace and its record away')
            if waited >= limit:
                sys.exit(f'{workspace} stayed in use by another run for {waited / 3600:.1f} h')
            if not waited:
                print(f'{workspace} is in use by another run; waiting for it', flush=True)
            time.sleep(poll)
            waited += poll


def wait_for_egress(probe: list[str] | None = None, poll: float = 300,
                    limit: float = EGRESS_WAIT_HOURS * 3600) -> float:
    """Before a run starts, wait until the model's proxy answers: it is an SSH forward that can be down for hours,
    and runs started meanwhile would end without a model (breaking group 3's sequence). Returns the seconds waited;
    gives up after `limit`."""
    probe = probe or ['bash', str(ROOT / '.local/network/with-egress.sh'), 'curl', '-s', '-o', '/dev/null', '-m', '30',
                      '-w', '%{http_code}', 'https://api.openai.com/v1/models']
    waited = 0.0
    while True:
        code = subprocess.run(probe, capture_output=True, text=True).stdout.strip()
        if code and code != '000':
            return waited
        if waited >= limit:
            sys.exit(f'the proxy did not answer for {waited / 3600:.1f} h')
        if not waited:
            print(f'{time.strftime("%F %T")} the proxy does not answer; waiting for it', flush=True)
        time.sleep(poll)
        waited += poll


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
    parser.add_argument('--condition', choices=tuple(PROFILE), required=True)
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
    os.environ.update(egress())
    egress_wait = wait_for_egress()
    workspace = seeded_path(task) if task.get('seed') else RUNS / args.name
    contract = yaml.safe_load((ROOT / 'contracts' / task['pipeline'] / 'pipeline.yaml').read_text())
    native = EXP / f"native-{contract['source']['revision'][:7]}"
    record = run_record(workspace)
    if args.resume:
        saved = yaml.safe_load(record.read_text()) if record.is_file() else None
        if not saved or (Path(saved['task']).resolve(), saved['condition'], saved['memory']) != \
                (args.task.resolve(), args.condition, str(memory)):
            sys.exit(f'{workspace} holds no run of this task, condition and memory to continue')
        before = saved.get('experience_before', 0)
        started = saved.get('started') or (workspace / 'inputs/request.txt').stat().st_mtime
    else:
        if task.get('seed'):
            seed_when_free(task, workspace)
        elif workspace.exists():
            sys.exit(f'{workspace} exists; every run needs a fresh workspace (or pass --resume)')
        (workspace / 'inputs').mkdir(parents=True, exist_ok=True)
        (workspace / '.ist').mkdir()
        if args.condition in NO_MEMORY:
            (workspace / '.ist/memory-off').touch()
        config = workspace / 'inputs' / Path(task['config']).name if task.get('config') else None
        if config:
            shutil.copy(ROOT / task['config'], config)
        (workspace / 'inputs/request.txt').write_text(request_of(task, workspace, native, config))
        before, started = experience(memory, task['pipeline']), time.time()
        yaml.safe_dump({**vars(args), 'task': str(args.task), 'memory': str(memory), 'started': started,
                        'experience_before': before, 'slurm_job': os.environ.get('SLURM_JOB_ID')},
                       record.open('w'), default_flow_style=False)
    own_jobs_only(workspace)
    os.environ.update({**egress(), 'IST_SESSION_SECONDS': '1800', 'IST_MAX_TOOL_CALLS': '200',
                       'IST_PROCESSING_PROFILE': PROFILE[args.condition],
                       **({'IST_MODEL_ID': args.model} if args.model else {})})
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    with nullcontext() if args.condition == 'source' else contract_servers(workspace, memory) as servers:
        prefix = ['bash', str(ROOT / '.local/network/with-egress.sh')] + \
            sandbox(workspace, native, task.get('hidden', []), servers) + \
            ['env', f"IST_EGRESS_WRAPPER={ROOT / '.local/network/passthrough.sh'}"]
        os.environ['IST_SUPERVISE_PREFIX'] = ' '.join(map(str, prefix))
        subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                        str(workspace / 'inputs/request.txt'), '--hours', str(args.hours)])
    used = resource.getrusage(resource.RUSAGE_CHILDREN)     # the supervisor's tree: sessions, their shells
    session_cpu = used.ru_utime + used.ru_stime - cpu.ru_utime - cpu.ru_stime
    result = {**collect(workspace, task, args.condition, memory, before, started, session_cpu), 'run': args.name}
    result['pruned_gb'] = round(prune(workspace, task['pipeline']) / 1e9, 2)
    result['egress_wait_minutes'] = round(egress_wait / 60)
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
        record.rename(run_record(RUNS / args.name))


if __name__ == '__main__':
    main()
