"""Run a target as the contract declares it, and report progress from expected files.

Each run has a directory <workspace>/.ist/runs/<run_id>/ holding run.json (what was run,
with which parameter files, code revision and job IDs), copies of the parameter files and
the files the run itself creates. Every tool call reads this record afresh.
"""
from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from checks import check_run, glob_of
from contract import Values, expected_files, list_repeat, plan, to_json

SUBMITTED = re.compile(r'(?:Submitted batch job\s+|^)(\d+)(?:;\S*)?\s*$', re.M)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def runs_root() -> Path:
    return Path(os.environ.get('IST_WORKSPACE') or os.getcwd()) / '.ist' / 'runs'


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def launch_entries(c: dict, target: str) -> list[str]:
    if target in c['workflows']:
        launch = c['workflows'][target].get('launch')
        if not launch:
            raise ValueError(f'workflow {target!r} declares no launch; run its entries one by one')
        return launch
    return [target]


def command_for(c, eid, values, chosen, run_id, pipeline_dir: Path) -> str:
    template = c['entries'][eid].get('run') or ''
    if '...' in template:
        raise ValueError(f'entries/{eid}: its run line is abbreviated in the contract, so it cannot be executed')
    text, missing = values.text(template, eid, chosen=chosen)
    if missing:
        raise ValueError(f'entries/{eid}: unresolved {missing} in its run line')
    text = text.replace('<job_name>', run_id)
    if re.search(r'<[^>]+>', text):
        raise ValueError(f'entries/{eid}: run line still needs {re.findall(r"<[^>]+>", text)}')
    # native relative paths are relative to the pipeline checkout
    parts = [str(pipeline_dir / p) if not p.startswith('/') and (pipeline_dir / p).exists() else p
             for p in shlex.split(text)]
    return shlex.join(parts)


def start_run(c, pipeline, target, files, pipeline_dir, memory=None, submit=False,
              allow_blocked=False, run_id=None) -> dict:
    pipeline_dir = Path(pipeline_dir).resolve()
    report = check_run(c, pipeline, target, files, None, str(pipeline_dir), memory)
    if report['verdict'] == 'blocked' and submit and not allow_blocked:
        return {'status': 'refused', 'reason': 'pre-run check is blocked', 'problems': report['problems']}
    run_id = run_id or f"{pipeline}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    folder = runs_root() / run_id
    folder.mkdir(parents=True, exist_ok=False)
    copies = {}
    for did, path in files.items():
        target_path = folder / f'{did}{Path(path).suffix}'
        shutil.copy2(path, target_path)
        copies[did] = str(target_path)
    revision = subprocess.run(['git', '-C', str(pipeline_dir), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    # files the launch creates itself (a data record whose location is its own id) go into the run folder
    chosen = {}
    for eid in launch_entries(c, target):
        for did in c['entries'][eid].get('writes') or []:
            loc = (c['data'][did].get('location') or {}).get('file')
            if loc == '{' + did + '}':
                chosen[did] = str(folder / did)
    units = Values.units(c, copies)
    frozen = {}
    for unit in units:
        values = Values(c, copies, unit)
        reps = {}
        for name in (c['pipeline'].get('repeats') or {}):
            try:
                reps[name] = list_repeat(c, name, values)
            except Exception:
                pass
        frozen[str(unit)] = {'entries': plan(c, target, values)[0], 'repeats': reps}
    values = Values(c, copies, units[0])
    commands = [{'entry': eid, 'command': command_for(c, eid, values, chosen, run_id, pipeline_dir)}
                for eid in launch_entries(c, target)]
    record = {'run_id': run_id, 'pipeline': pipeline, 'target': target, 'created': now(),
              'created_local': dt.datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
              'pipeline_dir': str(pipeline_dir), 'code_revision': revision,
              'parameter_files': {d: {'original': str(Path(p).resolve()), 'copy': copies[d],
                                      'sha256': sha256(Path(copies[d]))} for d, p in files.items()},
              'check': {'verdict': report['verdict'], 'problems': report['problems']},
              'units': frozen, 'commands': commands, 'submitted': False, 'job_ids': []}
    if submit:
        record['submitted'] = True
        for item in commands:
            result = subprocess.run(item['command'], shell=True, cwd=folder, capture_output=True, text=True, timeout=300)
            item.update({'returncode': result.returncode, 'stdout': result.stdout[-2000:],
                         'stderr': result.stderr[-2000:], 'finished': now()})
            record['job_ids'] += SUBMITTED.findall(result.stdout)
            if result.returncode != 0:
                record['stopped_at'] = item['entry']
                break
    (folder / 'run.json').write_text(json.dumps(to_json(record), indent=2) + '\n')
    summary = {k: record[k] for k in ('run_id', 'target', 'submitted', 'job_ids', 'code_revision')}
    summary['run_folder'] = str(folder)
    summary['check'] = report['verdict']
    summary['commands'] = [{k: v for k, v in i.items() if k in ('entry', 'command', 'returncode')}
                           | ({'stderr': i['stderr'][-600:]} if i.get('returncode') else {}) for i in commands]
    if not submit:
        summary['note'] = 'dry run: nothing was executed; call again with submit=true to execute these commands'
    return summary


def scheduler(record) -> dict:
    """States of this run's recorded jobs (per array task), plus a count of the user's other
    jobs started since the run, which may include jobs the run's own jobs submitted."""
    if not shutil.which('sacct'):
        return {'note': 'sacct not available'}

    def sacct(*args):
        result = subprocess.run(['sacct', '-n', '-P', '--format', 'JobID,JobName,State,ExitCode', *args],
                                capture_output=True, text=True, timeout=60)
        rows = []
        for line in result.stdout.splitlines():
            parts = line.split('|')
            if len(parts) >= 4 and '.' not in parts[0]:
                rows.append((parts[0], parts[1], parts[2].split()[0], parts[3]))
        return rows
    bad = ('FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'NODE_FAIL', 'CANCELLED')
    out = {}
    ids = record.get('job_ids') or []
    own = sacct('-j', ','.join(ids)) if ids else []
    if own:
        out['this_run'] = {job: f'{state} exit {code}' for job, _, state, code in own[:50]}
    others = [row for row in sacct('-X', '-S', record['created_local']) if row[0].split('_')[0] not in ids]
    if others:
        counts = {}
        for _, name, state, _ in others:
            counts.setdefault(name, Counter())[state] += 1
        out['other_jobs_since_start'] = {name: dict(c) for name, c in counts.items()}
        failed = [f'{name} {job} {state}' for job, name, state, _ in others if state in bad]
        if failed:
            out['other_failed'] = failed[:20]
    return out


def run_progress(c, run_id, limit=10) -> dict:
    folder = runs_root() / run_id
    if not (folder / 'run.json').is_file():
        known = sorted(p.name for p in runs_root().glob('*')) if runs_root().is_dir() else []
        raise ValueError(f'unknown run {run_id!r}; runs here: {known[-10:]}')
    record = json.loads((folder / 'run.json').read_text())
    copies = {d: v['copy'] for d, v in record['parameter_files'].items()}
    report = {'run_id': run_id, 'target': record['target'], 'submitted': record['submitted'], 'by_run': {}}
    for unit, frozen in record['units'].items():
        values = Values(c, copies, None if unit == 'None' else unit)
        rows = {}
        for eid in frozen['entries']:
            present = missing = 0
            examples, unchecked = [], set()
            for did, path, reason in expected_files(c, eid, values, frozen['repeats']):
                if path is None:
                    unchecked.add(f'{did}: {reason}')
                    continue
                if glob.glob(glob_of(path)):
                    present += 1
                else:
                    missing += 1
                    if len(examples) < limit:
                        examples.append(path)
            row = {'expected': present + missing, 'present': present, 'missing': missing}
            if examples:
                row['missing_examples'] = examples
            if unchecked:
                row['not_checkable'] = sorted(unchecked)
            row['state'] = 'done' if missing == 0 and present else ('not started' if present == 0 else 'partial')
            rows[eid] = row
        report['by_run'][unit] = rows
    if record['submitted']:
        report['scheduler'] = scheduler(record)
    snapshot = folder / 'progress.jsonl'
    with snapshot.open('a') as handle:
        handle.write(json.dumps({'time': now(), 'by_run': report['by_run']}) + '\n')
    return report
