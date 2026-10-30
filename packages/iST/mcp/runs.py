"""Run a target as the contract declares it, and report progress from the files it should write.

Each run has a folder <workspace>/.ist/runs/<run_id>/ with run.json (what was run, with which
parameter files, given values, code revision, commands and job ids), copies of the parameter
files, files the run itself creates, and logs of commands started without a scheduler.
Commands run from the pipeline checkout; every filled value is quoted. An ad hoc command the
contract does not describe gets the same record, with the files it writes as the agent named
them. Every call re-reads run.json, because hosts may start a new tool process per call.
"""
from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from checks import BUSY, OUTSIDE, check_run, glob_of, is_outside, write_roots
from contract import ContractError, Values, as_list, expected_files, list_repeat, location, plan, to_json

JOB_ID = re.compile(r'^(?:Submitted batch job\s+)?(\d+)(?:;\S+)?\s*$', re.M)
SCHEDULER_SUBMIT = re.compile(r'(?:^|&&|;)\s*(?:sbatch|qsub|bsub)\b')
JOB_NAME = re.compile(r'(?:-J|--job-name)[ =]+([A-Za-z0-9_.{}-]+)')


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def runs_root() -> Path:
    return Path(os.environ.get('IST_WORKSPACE') or os.getcwd()) / '.ist' / 'runs'


def run_folder(run_id: str) -> Path:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', run_id or '') or '..' in run_id:
        raise ContractError(f'invalid run id {run_id!r}')
    return runs_root() / run_id


def write_json(path: Path, data: dict):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(to_json(data), indent=2) + '\n')
    tmp.replace(path)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def launch_entries(c: dict, target: str) -> list[str]:
    if target in c['workflows']:
        launch = as_list(c['workflows'][target].get('launch'))
        if not launch:
            raise ContractError(f'workflow {target!r} declares no launch; start its entries one by one')
        return launch
    if target not in c['entries']:
        raise ContractError(f'{target!r} is neither a workflow nor an entry')
    if not c['entries'][target].get('run'):
        starters = [w for w, wf in c['workflows'].items() if target in [s.get('entry') for s in as_list(wf.get('steps'))]]
        raise ContractError(f'entries/{target} has no run line of its own; start it through workflow(s) {starters}')
    return [target]


# A login shell, as in a user's terminal: environment lines such as `module load` need it.
LOGIN_SHELL = ['/bin/bash', '-lc']
WAIT_SECONDS = 280                # a command a later one depends on must finish within the tool call


def feeds(c: dict, earlier: str, later: str) -> bool:
    """Whether `later` reads, or runs, a file that `earlier` writes."""
    e = c['entries'][later]
    needs = set(as_list(e.get('reads')))
    if str(e.get('file', '')).startswith('generated:'):
        needs.add(str(e['file']).split(':', 1)[1])
    return bool(set(as_list(c['entries'][earlier].get('writes'))) & needs)


def build_command(c, eid, values: Values, chosen: dict) -> str:
    entry = c['entries'][eid]
    parts = []
    for line in as_list(entry.get('env')) + [entry.get('run')]:
        if not line:
            continue
        text, missing = values.text(str(line), eid, chosen=chosen, shell=True)
        if missing:
            raise ContractError(f'entries/{eid}: no value for {missing}; supply them in values')
        parts.append(text)
    if not parts:
        raise ContractError(f'entries/{eid} has nothing to run')
    return ' && '.join(parts)


def execute(commands: list[dict], record: dict, folder: Path, cwd: Path, needed) -> None:
    """Start the commands in order: scheduler submissions record their job ids; a command whose
    output a later one reads (`needed(index)`) runs to its end, within WAIT_SECONDS; any other
    starts detached with its logs in the run folder. Stops at the first failure."""
    record['submitted'] = True
    for index, item in enumerate(commands):
        item['started'] = now().isoformat(timespec='seconds')
        if SCHEDULER_SUBMIT.search(item['command']):
            try:
                result = subprocess.run(LOGIN_SHELL + [item['command']], cwd=cwd, capture_output=True,
                                        text=True, timeout=300)
                item.update({'returncode': result.returncode, 'stdout': result.stdout[-2000:], 'stderr': result.stderr[-2000:]})
                record['job_ids'] += JOB_ID.findall(result.stdout)
            except subprocess.TimeoutExpired:
                item.update({'returncode': None, 'stderr': 'submission did not return within 300 s'})
        elif needed(index):
            with open(folder / f"{item['entry']}.out", "w") as out, open(folder / f"{item['entry']}.err", "w") as err:
                try:
                    result = subprocess.run(LOGIN_SHELL + [item['command']], cwd=cwd, stdout=out,
                                            stderr=err, timeout=WAIT_SECONDS)
                    item['returncode'] = result.returncode
                except subprocess.TimeoutExpired:
                    item['returncode'] = None
            errors = (folder / f"{item['entry']}.err").read_text(errors='replace')[-2000:]
            item.update({'log': str(folder / f"{item['entry']}.out"), 'stderr': errors if item['returncode'] else ''})
            if item['returncode'] is None:
                item['stderr'] = (f'still running after {WAIT_SECONDS} s; the next entries need its output, so they '
                                  f'were not started (log {folder / (item["entry"] + ".err")})')
        else:
            with open(folder / f"{item['entry']}.out", "w") as out, open(folder / f"{item['entry']}.err", "w") as err:
                process = subprocess.Popen(LOGIN_SHELL + [item["command"]], cwd=cwd, stdout=out, stderr=err,
                                           start_new_session=True)
            item.update({'pid': process.pid, 'stdout': str(folder / f"{item['entry']}.out"),
                         'stderr': str(folder / f"{item['entry']}.err")})
            record['processes'].append(process.pid)
        write_json(folder / 'run.json', record)
        if 'returncode' in item and item['returncode'] != 0:
            record['stopped_at'] = item['entry']
            break
    write_json(folder / 'run.json', record)


def summary_of(record: dict, commands: list[dict], folder: Path, submit: bool) -> dict:
    summary = {k: record[k] for k in ('run_id', 'target', 'submitted', 'job_ids', 'code_revision')}
    summary.update({'run_folder': str(folder),
                    'commands': [{k: v for k, v in i.items() if k in ('entry', 'command', 'returncode', 'pid')}
                                 | ({'stderr': i['stderr'][-600:]} if i.get('returncode') else {}) for i in commands]})
    if not submit:
        summary['note'] = 'dry run: nothing was executed; call again with submit=true to execute these commands'
    return summary


def run_command(command: str, writes: list[str], reason: str, cwd: str, pipeline: str,
                submit: bool = False, run_id: str | None = None) -> dict:
    """An ad hoc command the contract does not describe: the agent names the files it writes
    (they must lie in the allowed folders) and why it is needed. It gets a run record like a
    contract run and is not checked against the contract."""
    if not str(command or '').strip():
        raise ContractError('command is empty')
    if not str(reason or '').strip():
        raise ContractError('say why this command is needed (reason)')
    writes = [str(Path(w).resolve()) if not re.match(r'^[a-z][a-z0-9+.-]*://', str(w)) else str(w) for w in writes or []]
    if not writes:
        raise ContractError('name the files or folders this command writes (writes), so that they can be checked '
                            'and followed')
    cwd_path = Path(cwd).resolve()
    if not cwd_path.is_dir():
        raise ContractError(f'cwd {cwd_path} does not exist')
    if (roots := write_roots()) and (away := [w for w in writes if is_outside(w, roots)]):
        return {'status': 'refused', 'reason': f'{OUTSIDE}: {away[:3]}; this cannot be forced'}
    run_id = run_id or f"{pipeline}-adhoc-{now().strftime('%Y%m%d-%H%M%S-%f')[:-3]}"
    folder = run_folder(run_id)
    if folder.exists():
        raise ContractError(f'run {run_id} already exists')
    folder.mkdir(parents=True)
    revision = subprocess.run(['git', '-C', str(cwd_path), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    commands = [{'entry': 'adhoc', 'command': command}]
    record = {'run_id': run_id, 'pipeline': pipeline, 'target': 'ad hoc command', 'created': now().isoformat(timespec='seconds'),
              'pipeline_dir': str(cwd_path), 'code_revision': revision, 'values': {}, 'parameter_files': {},
              'reason': reason, 'writes': writes, 'commands': commands, 'submitted': False, 'job_ids': [], 'processes': []}
    write_json(folder / 'run.json', record)
    if submit:
        execute(commands, record, folder, cwd_path, lambda index: False)
    return summary_of(record, commands, folder, submit)


def start_run(c, target, files, pipeline_dir, memory=None, submit=False, allow_blocked=False,
              reason=None, values=None, run_id=None) -> dict:
    pipeline_dir = Path(pipeline_dir).resolve()
    if not pipeline_dir.is_dir():
        raise ContractError(f'pipeline_dir {pipeline_dir} does not exist')
    if target in c['entries'] and c['entries'][target].get('kind') == 'manual':
        return {'status': 'refused', 'reason': f'entries/{target} needs a person; ask the user to do it (its steps say '
                                                'what), then go on'}
    given = dict(values or {})
    report = check_run(c, target, files, str(pipeline_dir), memory, given)
    if submit and any(OUTSIDE in p['problem'] for p in report['problems']):
        return {'status': 'refused', 'reason': 'the run would write outside the allowed folders; this cannot be '
                                                'forced', 'problems': [p for p in report['problems'] if OUTSIDE in p['problem']]}
    if report['verdict'] == 'blocked' and submit and not (allow_blocked and reason):
        return {'status': 'refused', 'reason': 'the pre-run check is blocked; fix the problems, or pass '
                                                'allow_blocked with a reason', 'problems': report['problems']}
    run_id = run_id or f"{c['folder']}-{now().strftime('%Y%m%d-%H%M%S-%f')[:-3]}"
    folder = run_folder(run_id)
    if folder.exists():
        raise ContractError(f'run {run_id} already exists')
    copies = {did: str(folder / f'{did}{Path(path).suffix}') for did, path in files.items()}
    chosen = {did: str(Path(path).resolve()) for did, path in files.items()}   # originals keep their relative paths valid
    for eid in launch_entries(c, target):
        for did in as_list(c['entries'][eid].get('writes')):
            if as_list(location(c['data'].get(did, {})).get('file')) == ['{' + did + '}']:
                chosen[did] = str(folder / did)
    values0 = Values(c, files, given)
    commands = [{'entry': eid, 'command': build_command(c, eid, values0, chosen)} for eid in launch_entries(c, target)]
    # everything resolved: only now create the run folder
    folder.mkdir(parents=True)
    for did, path in files.items():
        shutil.copy2(path, copies[did])
    revision = subprocess.run(['git', '-C', str(pipeline_dir), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    reps = {}
    for name in (c['pipeline'].get('repeats') or {}):
        try:
            reps[name] = list_repeat(c, name, values0, pipeline_dir)
        except Exception:                             # recorded as not listed
            pass
    frozen = {'entries': plan(c, target, values0)[1], 'repeats': reps}
    record = {'run_id': run_id, 'pipeline': c['folder'], 'target': target, 'created': now().isoformat(timespec='seconds'),
              'pipeline_dir': str(pipeline_dir), 'code_revision': revision, 'values': given,
              'parameter_files': {d: {'original': str(Path(p).resolve()), 'copy': copies[d], 'sha256': sha256(Path(copies[d]))}
                                  for d, p in files.items()},
              'check': {'verdict': report['verdict'], 'problems': report['problems']},
              'forced_reason': reason if report['verdict'] == 'blocked' else None,
              'plan': frozen, 'commands': commands, 'submitted': False, 'job_ids': [], 'processes': []}
    write_json(folder / 'run.json', record)
    if submit:
        execute(commands, record, folder, pipeline_dir,
                lambda index: any(feeds(c, commands[index]['entry'], later['entry']) for later in commands[index + 1:]))
    summary = summary_of(record, commands, folder, submit)
    summary['check'] = report['verdict']
    if report['verdict'] == 'blocked':
        summary['problems'] = report['problems'][:10]
    elif (busy := [p for p in report['problems'] if BUSY in p['problem']]):
        summary['problems'] = busy
    return summary


def job_names(c: dict) -> set[str]:
    names = set()
    for entry in c['entries'].values():
        for line in as_list(entry.get('run')):
            names |= {n for n in JOB_NAME.findall(str(line)) if '{' not in n}
    return names


def scheduler(c, record) -> dict:
    """Job states of this run: the job ids it recorded, and jobs its controllers submitted, which
    carry the entries' job names and were submitted from this workspace (Slurm's WorkDir or
    SubmitLine). Jobs of other runs with the same names are left out."""
    if not shutil.which('sacct'):
        return {'note': 'sacct not available'}

    def sacct(fields, *args):
        result = subprocess.run(['sacct', '-n', '-P', '--format', fields, *args], capture_output=True, text=True,
                                timeout=60)
        return [line.split('|') for line in result.stdout.splitlines()
                if line.count('|') >= fields.count(',') and '.' not in line.split('|')[0]]
    bad = ('FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'NODE_FAIL', 'CANCELLED')
    ids = record.get('job_ids') or []
    names = job_names(c)
    workspace = str(runs_root().parent.parent)
    rows = [r[:4] for r in sacct('JobID,JobName,State,ExitCode', '-j', ','.join(ids))] if ids else []
    for r in sacct('JobID,JobName,State,ExitCode,WorkDir,SubmitLine', '-X', '-S', record['created'][:19]):
        if r[1] in names and r[0].split('_')[0] not in ids and (workspace in r[4] or workspace in '|'.join(r[5:])):
            rows.append(r[:4])
    by_name, failed = {}, []
    for job, name, state, code in rows:
        state = state.split()[0] if state else '?'
        by_name.setdefault(name, Counter())[state] += 1
        if state in bad:
            failed.append(f'{name} {job} {state} exit {code}')
    out = {'jobs': {n: dict(s) for n, s in by_name.items()}, 'recorded_job_ids': ids}
    if failed:
        out['failed'] = failed[:20] + ([f'... {len(failed) - 20} more'] if len(failed) > 20 else [])
    return out


def logs_of(c, eid, values, base: Path) -> list[str]:
    found = []
    for pattern in as_list(c['entries'][eid].get('log')):
        path, missing = values.text(str(pattern), eid)
        if missing:
            continue
        if not Path(path).is_absolute():
            path = str(base / path)
        found += glob.glob(glob_of(path), recursive=True)
    return sorted(found, key=lambda p: os.path.getmtime(p), reverse=True)[:3]


def file_state(path: str, created: float) -> str:
    hits = glob.glob(glob_of(path), recursive=True)
    if not hits:
        return 'missing'
    return 'older_than_run' if max(os.path.getmtime(h) for h in hits) < created else 'written_by_this_run'


def run_progress(c, run_id, limit=10) -> dict:
    folder = run_folder(run_id)
    if not (folder / 'run.json').is_file():
        known = sorted(p.name for p in runs_root().glob('*')) if runs_root().is_dir() else []
        raise ContractError(f'unknown run {run_id!r}; runs here: {known[-10:]}')
    record = json.loads((folder / 'run.json').read_text())
    created = dt.datetime.fromisoformat(record['created']).timestamp()
    base = Path(record['pipeline_dir'])
    report = {'run_id': run_id, 'target': record['target'], 'submitted': record['submitted'], 'entries': {}}
    if record.get('writes') is not None:                 # an ad hoc command: the files it named
        states = {w: file_state(w, created) for w in record['writes']}
        report['entries']['adhoc'] = {'expected': len(states), **dict(Counter(states.values())),
                                      'missing_examples': [w for w, s in states.items() if s == 'missing'][:limit]}
    frozen = record.get('plan') or {'entries': [], 'repeats': {}}
    if frozen['entries']:
        copies = {d: v['copy'] for d, v in record['parameter_files'].items()}
        values = Values(c, copies, record.get('values'))
    for eid in frozen['entries']:
        present = missing = stale = 0
        examples, unchecked = [], set()
        for did, path, why in expected_files(c, eid, values, frozen['repeats'], base):
            if path is None:
                unchecked.add(f'{did}: {why}')
                continue
            state = file_state(path, created)
            if state == 'missing':
                missing += 1
                if len(examples) < limit:
                    examples.append(path)
            elif state == 'older_than_run':
                stale += 1
            else:
                present += 1
        total = present + missing + stale
        row = {'expected': total, 'written_by_this_run': present, 'missing': missing}
        if stale:
            row['older_than_run'] = stale
        if examples:
            row['missing_examples'] = examples
        if unchecked:
            row['not_checkable'] = sorted(unchecked)[:5]
        row['state'] = ('unknown' if total == 0 else 'done' if present == total else
                        'not started' if present == 0 and stale == 0 else 'partial')
        if row['state'] not in ('done', 'unknown') and record['submitted']:
            if (logs := logs_of(c, eid, values, base)):
                row['recent_logs'] = logs
        report['entries'][eid] = row
    if record.get('processes'):
        alive = []
        for pid in record['processes']:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except OSError:
                pass
        report['processes'] = {'started': record['processes'], 'still_running': alive,
                               'logs': [i.get('stdout') for i in record['commands'] if i.get('stdout')]}
    if record['submitted']:
        report['scheduler'] = scheduler(c, record)
    with (folder / 'progress.jsonl').open('a') as handle:
        handle.write(json.dumps({'time': now().isoformat(timespec='seconds'), 'entries': report['entries']}) + '\n')
    return report
