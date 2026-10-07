"""Check a contract folder (docs/DESIGN.md format); optionally compare it with reality.

    python validate.py CONTRACT_DIR --source NATIVE_DIR
        [--config DATA_ID=PATH [--unit SECTION]]      check_run on a real parameter file
        [--outputs REPEAT=NAME ...]                   predicted outputs of that instance vs disk

Structure errors and reality findings are printed one per line; exit 1 on any ERROR.
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import PLACEHOLDER, Values, as_list, file_patterns, list_repeat  # noqa: E402

FIELDS = {
    'pipeline': {'id', 'name', 'purpose', 'assay', 'source', 'requires', 'start', 'repeats', 'paths'},
    'entries': {'id', 'file', 'kind', 'run', 'per', 'reads', 'reads_when', 'writes', 'params', 'steps', 'qc', 'note'},
    'data': {'id', 'meaning', 'location', 'format', 'layout', 'per', 'written_when', 'sections', 'note'},
    'params': {'id', 'meaning', 'type', 'default', 'choices', 'unit', 'set_in', 'note'},
    'workflows': {'id', 'goal', 'launch', 'steps', 'note'},
    'rules': {'id', 'statement', 'applies_to', 'table'},
    'issues': {'id', 'about', 'severity', 'source', 'what', 'consequence', 'remedy', 'check'},
}
KINDS = {'script', 'command', 'notebook', 'workflow-file', 'function'}
LIMITS = {'algorithm': 600, 'meaning': 120, 'note': 300, 'statement': 400, 'goal': 120, 'title': 80,
          'what': 400, 'consequence': 300, 'remedy': 300}
SEVERITIES = {'blocking', 'correctness', 'operational', 'minor'}
CHECK_KINDS = {'allowed_values', 'at_most_one_set', 'equals_template', 'max_sections',
               'distinct_across_sections', 'repeat_names', 'tiff_planes_at_most', 'not_in_both_files'}


def read_folder(folder: Path, errors: list) -> dict:
    recs = {'pipeline': {}}
    try:
        recs['pipeline'] = yaml.safe_load((folder / 'pipeline.yaml').read_text()) or {}
    except (OSError, yaml.YAMLError) as error:
        errors.append(f'pipeline.yaml: {error}')
    for kind in FIELDS:
        if kind == 'pipeline':
            continue
        recs[kind] = {}
        for path in sorted((folder / kind).glob('*.yaml')):
            try:
                rec = yaml.safe_load(path.read_text()) or {}
            except yaml.YAMLError as error:
                errors.append(f'{kind}/{path.name}: not valid YAML: {str(error).splitlines()[-1]}')
                continue
            if rec.get('id') != path.stem:
                errors.append(f'{kind}/{path.name}: id {rec.get("id")!r} differs from file name')
            recs[kind][path.stem] = rec
    return recs


def structure(folder: Path, source: Path | None) -> tuple[list, list, dict]:
    errors, notes = [], []
    recs = read_folder(folder, errors)
    pipeline = recs['pipeline']
    for kind, items in recs.items():
        for rid, rec in ({'pipeline': pipeline}.items() if kind == 'pipeline' else items.items()):
            extra = set(rec) - FIELDS[kind]
            if extra:
                errors.append(f'{kind}/{rid}: unknown fields {sorted(extra)}')

    def walk(obj, where):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in LIMITS and isinstance(value, str) and len(value) > LIMITS[key]:
                    errors.append(f'{where}: {key} has {len(value)} characters; limit {LIMITS[key]}')
                walk(value, where)
        elif isinstance(obj, list):
            for value in obj:
                walk(value, where)
    for kind in FIELDS:
        for rid, rec in ({'pipeline': pipeline} if kind == 'pipeline' else recs[kind]).items():
            walk(rec, f'{kind}/{rid}')

    data, params, entries = recs['data'], recs['params'], recs['entries']
    repeats = pipeline.get('repeats') or {}
    names = set(data) | set(params) | set(pipeline.get('paths') or {}) | set(repeats)
    readers, writers, used = {}, {}, set()
    for eid, e in entries.items():
        if e.get('kind') not in KINDS:
            errors.append(f'entries/{eid}: kind {e.get("kind")!r} is not one of {sorted(KINDS)}')
        f = str(e.get('file', ''))
        if source and not f.startswith(('generated', 'called')) and not (source / f).exists():
            errors.append(f'entries/{eid}: file {f!r} does not exist in the source')
        for d in as_list(e.get('reads')):
            readers.setdefault(d, []).append(eid)
        for d in as_list(e.get('writes')):
            writers.setdefault(d, []).append(eid)
        for d in as_list(e.get('reads')) + as_list(e.get('writes')) + list((e.get('reads_when') or {})):
            if d not in data:
                errors.append(f'entries/{eid}: data {d!r} is not declared in data/')
        for p in as_list(e.get('params')):
            used.add(p)
            if p not in params:
                errors.append(f'entries/{eid}: parameter {p!r} is not declared in params/')
        for r in as_list(e.get('per')):
            if r not in repeats:
                errors.append(f'entries/{eid}: repeat {r!r} is not declared in pipeline.yaml repeats')
    for did, d in data.items():
        for r in as_list(d.get('per')):
            if r not in repeats:
                errors.append(f'data/{did}: repeat {r!r} is not declared in pipeline.yaml repeats')
        if did not in readers and did not in writers:
            errors.append(f'data/{did}: no entry reads or writes it')
        elif did not in writers:
            notes.append(f'data/{did}: external input (no entry writes it)')
        elif did not in readers:
            notes.append(f'data/{did}: final output (no entry reads it)')
    texts = [(f'entries/{eid}', str(e.get('run', ''))) for eid, e in entries.items()]
    texts += [(f'data/{did}', yaml.safe_dump(d.get('location', ''))) for did, d in data.items()]
    texts += [(f'pipeline.paths.{k}', str(v)) for k, v in (pipeline.get('paths') or {}).items()]
    for where, text in texts:
        for token in PLACEHOLDER.findall(text):
            if token not in names:
                errors.append(f'{where}: placeholder {{{token}}} is not a declared parameter, data, path or repeat')
    for wid, w in recs['workflows'].items():
        for eid in as_list(w.get('launch')) + [s.get('entry') for s in as_list(w.get('steps'))]:
            if eid not in entries:
                errors.append(f'workflows/{wid}: entry {eid!r} is not declared')
        for s in as_list(w.get('steps')):
            used.update(t for t in re.findall(r'[A-Za-z_]\w*', str(s.get('when', ''))) if t in params)
    if pipeline.get('start') not in recs['workflows']:
        errors.append(f'pipeline.yaml: start {pipeline.get("start")!r} is not a workflow')
    for rid, r in recs['rules'].items():
        for ref in as_list(r.get('applies_to')):
            kind, _, target = str(ref).partition('/')
            if target not in recs.get(kind, {}):
                errors.append(f'rules/{rid}: {ref} is not declared')
            if kind == 'params':
                used.add(target)
    for iid, issue in recs['issues'].items():
        for ref in as_list(issue.get('about')):
            kind, _, target = str(ref).partition('/')
            if target not in recs.get(kind, {}):
                errors.append(f'issues/{iid}: about {ref} is not declared')
        if issue.get('severity') not in SEVERITIES:
            errors.append(f'issues/{iid}: severity {issue.get("severity")!r} is not one of {sorted(SEVERITIES)}')
        check = issue.get('check')
        if check is not None:
            if not isinstance(check, dict) or check.get('kind') not in CHECK_KINDS:
                errors.append(f'issues/{iid}: check kind {(check or {}).get("kind")!r} is not one of {sorted(CHECK_KINDS)}')
            else:
                for field in ('param',):
                    if field in check and check[field] not in params:
                        errors.append(f'issues/{iid}: check param {check[field]!r} is not declared')
                for p in as_list(check.get('params')):
                    if p not in params:
                        errors.append(f'issues/{iid}: check param {p!r} is not declared')
                if 'data' in check and check['data'] not in data:
                    errors.append(f'issues/{iid}: check data {check["data"]!r} is not declared')
                if 'repeat' in check and check['repeat'] not in repeats:
                    errors.append(f'issues/{iid}: check repeat {check["repeat"]!r} is not declared')
    for pid, p in params.items():
        for place in as_list(p.get('set_in')):
            ref = place.get('derived') if isinstance(place, dict) else None
            if ref:
                rule = recs['rules'].get(str(ref).split('/', 1)[-1])
                table = (rule or {}).get('table') or {}
                if pid not in as_list(table.get('columns')):
                    errors.append(f'params/{pid}: derived from {ref}, but that rule has no table column {pid}')
                elif table.get('key') not in params:
                    errors.append(f"{ref}: table key {table.get('key')!r} is not a declared parameter")
        for place in as_list(p.get('set_in')):
            source = place.get('computed_by') if isinstance(place, dict) else None
            if source and str(source).split('/', 1)[-1] not in entries:
                errors.append(f'params/{pid}: computed_by {source} is not a declared entry')
        if pid not in used and 'derived' not in str(p.get('set_in')) and 'computed_by' not in str(p.get('set_in')):
            notes.append(f'params/{pid}: no entry, workflow or rule uses it')
    return errors, notes, recs


def is_dir(path: str) -> bool:
    try:
        return Path(path).is_dir()
    except OSError:
        return False


def compare_outputs(c: dict, values: Values, instance: dict) -> list:
    """Predicted files of one repeat instance vs the files really present in those folders."""
    findings, patterns, folders = [], [], set()
    repeats = {}
    for name in (c['pipeline'].get('repeats') or {}):
        if name in instance:
            repeats[name] = [instance[name]]
        else:
            try:
                repeats[name] = list_repeat(c, name, values)
            except Exception:
                pass
    for eid, entry in c['entries'].items():
        for did in as_list(entry.get('writes')):
            for pattern in file_patterns(c["data"][did]):
                if pattern == "{" + did + "}":
                    continue                    # chosen by the run, not a fixed place
                if values.condition(c["data"][did].get("written_when"), eid) is False:
                    continue
                per = as_list(c['data'][did].get('per'))
                if any(r not in repeats for r in per):
                    continue
                inst = {r: (repeats[r][0] if r in instance else '*') for r in per}
                path, missing = values.text(pattern, eid, inst)
                if missing:
                    findings.append(f"cannot place data/{did}: unresolved {sorted(set(missing))}")
                    continue
                path = re.sub(r'<[^>]*>', '*', PLACEHOLDER.sub('*', path))
                patterns.append((did, path))
                folders.add(str(Path(path).parent))
    for did, path in patterns:
        if '*' not in Path(path).parent.as_posix() and not glob.glob(path):
            findings.append(f'predicted but absent: data/{did} {path}')
    unexplained = {}
    for folder in sorted(folders):
        if not folder.startswith('/'):
            continue                            # relative to wherever it runs; nothing fixed to compare
        if '*' not in folder and not is_dir(folder):
            findings.append(f'predicted folder absent: {folder}')
        if '*' in folder or not is_dir(folder):
            continue
        try:
            listing = sorted(p for p in Path(folder).iterdir() if p.is_file())
        except OSError as error:
            findings.append(f"cannot list {folder}: {error.strerror}")
            continue
        for real in listing:
            if not any(fnmatch.fnmatch(str(real), path) for _, path in patterns):
                shape = str(real.parent / re.sub(r'\d+', '#', real.name))
                unexplained.setdefault(shape, []).append(real.name)
    for shape, members in unexplained.items():
        findings.append(f'present but not described by any data record: {shape} ({len(members)} files, e.g. {members[0]})')
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('contract', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--config', action='append', default=[], help='DATA_ID=PATH of a real parameter file')
    parser.add_argument('--unit', help='parameter-file section to use')
    parser.add_argument('--target', help='workflow or entry for check_run (default: pipeline start)')
    parser.add_argument('--outputs', action='append', default=[], help='REPEAT=NAME instance to compare with disk')
    args = parser.parse_args()
    errors, notes, recs = structure(args.contract, args.source)
    for e in errors:
        print('ERROR ', e)
    for n in notes:
        print('note  ', n)
    print(f"summary: {len(errors)} errors; " + ', '.join(f'{k} {len(v)}' for k, v in recs.items() if k != 'pipeline'))
    if errors or not args.config:
        return 1 if errors else 0
    from checks import check_run
    c = {'pipeline': recs['pipeline'], **{k: v for k, v in recs.items() if k != 'pipeline'}}
    files = dict(item.split('=', 1) for item in args.config)
    target = args.target or c['pipeline'].get('start')
    report = check_run(c, c['pipeline'].get('id', 'x'), target, files, args.unit,
                       str(args.source) if args.source else None, None)
    print(f"check_run {target}: {report['verdict']}")
    for p in report['problems']:
        print(f"  {p['level']:5} {p['where']}: {p['problem'][:200]}")
    for unit, info in report['runs'].items():
        print(f'  {unit}: entries {info.get("entries")} repeats {info.get("repeats")} inputs {info.get("inputs")}')
    if args.outputs:
        instance = dict(item.split('=', 1) for item in args.outputs)
        unit = args.unit or Values.units(c, files)[0]
        values = Values(c, files, unit)
        for finding in compare_outputs(c, values, instance):
            print('reality', finding)
    return 0


if __name__ == '__main__':
    sys.exit(main())
