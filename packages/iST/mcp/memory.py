"""Run experience (memory): what running a pipeline taught, kept per pipeline id.

One file per pipeline, `<memory dir>/<pipeline id>.yaml`, holding `experience:` entries. An
entry names native things only (config keys, script paths, error text), so it survives
regenerating the contract. It is accepted only with evidence from a run in this workspace (a
run of the run tools, or a Slurm job submitted from it),
and its `prevent` check must translate into a pre-run check of the current contract.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

import yaml

from checks import CHECK_KINDS, native_key_to_param, translate_memory_check
from contract import ContractError, as_list, citations, memory_key
from runs import run_folder

SEVERITIES = ('blocking', 'correctness', 'operational', 'minor')
LIMITS = {'what': 400, 'cause': 400, 'fix': 300}
HEADER = """# Run experience for {pipeline}: problems seen while running it, their cause, the fix and a
# check that prevents them next time. Problems only found by reading source are known issues in the
# contract; a problem a run met belongs here even when the contract mentions it. Entries name native
# things (config keys, script paths, error text), never contract record ids, so they survive
# regenerating the contract. Written by record_experience.
"""


def memory_file(memory: Path, c: dict) -> Path:
    return memory / f'{memory_key(c)}.yaml'


def submitted_jobs(record: Path) -> set[str]:
    """The Slurm jobs submitted from a workspace, from its .ist/jobs.tsv (scripts/sbatch-record:
    time, job id or -, exit status, submitting job, folder)."""
    rows = record.read_text().splitlines() if record.is_file() else []
    return {fields[1] for fields in (row.split('\t') for row in rows) if len(fields) == 5 and fields[1] != '-'}


def problems(c: dict, item: dict, pipeline_dir: str | None) -> list[str]:
    """Why this entry cannot be recorded; empty when it can."""
    out = []
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{2,60}', str(item.get('id') or '')):
        out.append('id must be a short lowercase name (letters, digits, _ or -)')
    for field in ('what', 'cause', 'fix'):
        text = str(item.get(field) or '').strip()
        if not text:
            out.append(f'{field} is required')
        elif len(text) > LIMITS[field]:
            out.append(f'{field} has {len(text)} characters; limit {LIMITS[field]}')
    if item.get('severity', 'blocking') not in SEVERITIES:
        out.append(f'severity must be one of {list(SEVERITIES)}')
    when = as_list(item.get('when'))
    if not when:
        out.append('when is required: the config keys, scripts or log text that identify the situation')
    for part in when:
        if not isinstance(part, dict) or not part.keys() & {'key', 'script', 'error'}:
            out.append(f'when item {part!r} must have key (with equals), script or error')
            continue
        if 'key' in part and native_key_to_param(c, part['key']) is None:
            out.append(f"when: no parameter of this contract is set by native key {part['key']!r}")
        if 'script' in part and pipeline_dir and not (Path(pipeline_dir) / str(part['script'])).exists():
            out.append(f"when: script {part['script']!r} is not in {pipeline_dir}")
        if 'error' in part and len(str(part['error']).strip()) < 8:
            out.append('when: error must quote at least 8 characters of the log text')
    prevent = item.get('prevent')
    if prevent is not None:
        if not isinstance(prevent, dict) or prevent.get('kind') not in CHECK_KINDS:
            out.append(f'prevent.kind must be one of {list(CHECK_KINDS)}')
        else:
            _, error = translate_memory_check(c, prevent)
            if error:
                out.append(f'prevent cannot become a pre-run check: {error}')
    source = item.get('source')
    if source and not pipeline_dir:
        out.append('give pipeline_dir so the cited source lines can be checked')
    elif source:
        for name, first, last in citations(source):
            path = Path(pipeline_dir) / name
            if first is None or not path.is_file():
                out.append(f'source {name!r} is not a file:line inside the pipeline checkout')
            elif last > path.read_text(errors='replace').count('\n') + 1:
                out.append(f'source {name}:{first}-{last} is past the end of the file')
    try:
        folder = run_folder(str(item.get('run_id') or ''))
        if not (folder / 'run.json').is_file():
            if str(item.get('run_id')).split('_')[0] not in submitted_jobs(folder.parent.parent / 'jobs.tsv'):
                out.append(f"run_id {item.get('run_id')!r}: no run or Slurm job of this workspace has that id")
        else:
            run = json.loads((folder / 'run.json').read_text())
            if run.get('pipeline') != c['folder']:
                out.append(f"run_id {item.get('run_id')!r} is a run of another pipeline")
            elif not run.get('submitted'):
                out.append(f"run_id {item.get('run_id')!r} was a dry run; record what a started run showed")
    except ContractError as error:
        out.append(str(error))
    return out


def record_experience(c: dict, memory: Path | None, item: dict, pipeline_dir: str | None = None) -> dict:
    """Add or update one entry. The same id again counts one more sighting and adds evidence."""
    if memory is None:
        return {'recorded': False, 'problems': ['memory is off in this session; nothing is recorded']}
    if not os.access(memory if memory.exists() else memory.parent, os.W_OK):
        return {'recorded': False, 'problems': ['memory is read-only (frozen) in this session; nothing is recorded']}
    found = problems(c, item, pipeline_dir)
    if found:
        return {'recorded': False, 'problems': found}
    path = memory_file(memory, c)
    doc = yaml.safe_load(path.read_text()) if path.is_file() else None
    entries = as_list((doc or {}).get('experience'))
    revision = ''
    if pipeline_dir:
        head = subprocess.run(['git', '-C', pipeline_dir, 'rev-parse', 'HEAD'], capture_output=True, text=True)
        revision = head.stdout.strip()[:12] if head.returncode == 0 else ''
    evidence = {k: item[k] for k in ('run_id', 'job', 'log') if item.get(k)}
    today = dt.date.today().isoformat()
    fields = {k: item[k] for k in ('when', 'what', 'cause', 'source', 'fix', 'prevent', 'severity') if item.get(k)}
    old = next((e for e in entries if isinstance(e, dict) and e.get('id') == item['id']), None)
    if old:
        old.update(fields)
        old['evidence'] = as_list(old.get('evidence')) + [evidence]
        old['seen'] = {'count': int((old.get('seen') or {}).get('count') or 1) + 1, 'last': today,
                       'code_revision': revision}
    else:
        entries.append({'id': item['id'], **fields, 'evidence': [evidence],
                        'seen': {'count': 1, 'last': today, 'code_revision': revision}})
    memory.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(HEADER.format(pipeline=memory_key(c)) +
                   yaml.safe_dump({'experience': entries}, sort_keys=False, allow_unicode=True, width=100))
    tmp.replace(path)
    return {'recorded': True, 'id': item['id'], 'updated': bool(old), 'file': str(path),
            'entries': len(entries)}
