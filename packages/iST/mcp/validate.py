"""Check a contract folder against format 2.0 (docs/DESIGN.md); optionally against reality.

    python validate.py CONTRACT_DIR --source NATIVE_DIR
        [--config DATA_ID=PATH ...] [--target WORKFLOW]   pre-run check on real files
        [--outputs REPEAT=NAME ...]                    predicted outputs of that instance vs disk
        [--values PARAM=VALUE ...]                     values given at run time

ERROR lines must be fixed; note lines are for review; exit status 1 on any ERROR.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import glob
import re
import sys
from pathlib import Path

import jsonpath
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import (FORMAT, KINDS, PLACEHOLDER, ContractError, Values, as_list, citations, file_patterns,  # noqa: E402
                      formula_names, is_unset, list_repeat, location, parse_formula, plan, writes_now)

NOTES = ('configuration', 'restart', 'environment')     # prose for the agent, each citing the source
FIELDS = {
    'pipeline': {'format', 'id', 'name', 'purpose', 'assay', 'source', 'requires', 'start', 'repeats', *NOTES},
    'entries': {'id', 'file', 'kind', 'run', 'reads', 'reads_when', 'writes', 'params', 'per', 'steps', 'qc',
                'log', 'resources', 'env', 'note'},
    'data': {'id', 'meaning', 'location', 'format', 'layout', 'per', 'written_when', 'note'},
    'params': {'id', 'meaning', 'type', 'default', 'choices', 'unit', 'set_in', 'note'},
    'workflows': {'id', 'goal', 'launch', 'steps', 'note'},
    'rules': {'id', 'statement', 'applies_to'},
    'issues': {'id', 'about', 'severity', 'source', 'what', 'consequence', 'remedy', 'check'},
}
REQUIRED = {
    'pipeline': {'format', 'id', 'name', 'purpose', 'source', 'start'},
    'entries': {'file', 'kind'}, 'data': {'meaning', 'location'}, 'params': {'meaning', 'set_in'},
    'workflows': {'goal', 'steps'}, 'rules': {'statement', 'applies_to'},
    'issues': {'about', 'severity', 'source', 'what'},
}
ENTRY_KINDS = {'script', 'command', 'notebook', 'workflow', 'function', 'stage', 'manual'}
LOCATION_KINDS = {'file', 'object', 'workflow_input', 'managed'}
GIVEN_KINDS = {'flag', 'argument', 'variable', 'cell', 'input'}
RESOURCES = {'time', 'cpus', 'memory', 'gpus', 'partition'}
SEVERITIES = {'blocking', 'correctness', 'operational', 'minor'}
CHECK_FIELDS = {
    'allowed_values': {'param', 'allowed'}, 'at_least': {'param', 'min'}, 'at_most': {'param', 'max'},
    'pattern': {'param', 'pattern'}, 'at_most_one_set': {'params'}, 'equals_template': {'param', 'template'},
    'formula': {'holds'},
}
LISTED_BY = {'range', 'file', 'files', 'command'}
LIMITS = {'algorithm': 600, 'meaning': 120, 'note': 300, 'statement': 400, 'goal': 120, 'title': 80,
          'what': 400, 'consequence': 300, 'remedy': 300, 'configuration': 1200, 'restart': 600, 'environment': 600,
          'holds': 200}


def jsonpath_error(at: str) -> str | None:
    """Why `at` is not a JSONPath (placeholders count as names), or None."""
    if not str(at).startswith('$'):
        return 'must start with $'
    try:
        jsonpath.compile(PLACEHOLDER.sub('x', str(at)))
    except jsonpath.JSONPathError as error:
        return str(error).splitlines()[0]
    return None
TYPE = re.compile(r'(int|float|bool|str|dir|file|json|record)(\[\d*\])?')
CONDITION_PART = re.compile(r'\s*([A-Za-z_]\w*)\s*(?:(==|!=)\s*(\S+))?\s*')


def read_folder(folder: Path, errors: list) -> dict:
    recs = {'pipeline': {}}
    try:
        recs['pipeline'] = yaml.safe_load((folder / 'pipeline.yaml').read_text()) or {}
    except (OSError, yaml.YAMLError) as error:
        errors.append(f'pipeline.yaml: {str(error).splitlines()[0]}')
    for kind in KINDS:
        recs[kind] = {}
        for path in sorted((folder / kind).glob('*.yaml')):
            try:
                rec = yaml.safe_load(path.read_text()) or {}
            except yaml.YAMLError as error:
                errors.append(f'{kind}/{path.name}: not valid YAML: {str(error).splitlines()[-1]}')
                continue
            if not isinstance(rec, dict):
                errors.append(f'{kind}/{path.name}: not a mapping')
                continue
            if rec.get('id') != path.stem:
                errors.append(f'{kind}/{path.name}: id {rec.get("id")!r} differs from the file name')
            recs[kind][path.stem] = rec
    for path in folder.glob('*/'):
        if path.is_dir() and path.name not in KINDS:
            errors.append(f'{path.name}/: not a record kind; kinds are {list(KINDS)}')
    return recs


def condition_errors(expr, params: set, where: str) -> list[str]:
    if expr in (None, ''):
        return []
    out = []
    for part in re.split(r'\s+and\s+', str(expr).strip()):
        match = CONDITION_PART.fullmatch(part)
        if not match:
            out.append(f'{where}: condition {expr!r} is not `param`, `param == value` or `param != value` joined by and')
        elif match.group(1) not in params:
            out.append(f'{where}: condition names {match.group(1)!r}, which is not a declared parameter')
    return out


def structure(folder: Path, source: Path | None) -> tuple[list, list, dict]:
    errors, notes = [], []
    recs = read_folder(folder, errors)
    pipeline = recs['pipeline']
    data, params, entries, rules, issues = (recs[k] for k in ('data', 'params', 'entries', 'rules', 'issues'))
    repeats = pipeline.get('repeats') or {}

    # fields, required fields, empty values, length limits, unique ids
    for kind in ('pipeline',) + KINDS:
        items = {'pipeline': pipeline} if kind == 'pipeline' else recs[kind]
        for rid, rec in items.items():
            where = 'pipeline.yaml' if kind == 'pipeline' else f'{kind}/{rid}'
            if extra := set(rec) - FIELDS[kind]:
                errors.append(f'{where}: unknown fields {sorted(extra)}')
            if lost := REQUIRED[kind] - set(rec):
                errors.append(f'{where}: missing required fields {sorted(lost)}')
            for field, value in rec.items():
                if field != 'default' and value in ([], '', {}):
                    errors.append(f'{where}: {field} is empty; leave the field out instead')
            walk_limits(rec, where, errors)
    if pipeline and str(pipeline.get('format')) != FORMAT:
        errors.append(f'pipeline.yaml: format is {pipeline.get("format")!r}; this checker reads format {FORMAT}')
    seen = {}
    for kind in KINDS:
        for rid in recs[kind]:
            if rid in seen:
                errors.append(f'{kind}/{rid}: id also used by {seen[rid]}/{rid}; ids must be unique across kinds')
            seen.setdefault(rid, kind)
    names = set(data) | set(params) | set(repeats)

    def refs_ok(where, text):
        for token in PLACEHOLDER.findall(str(text)):
            if token not in names:
                errors.append(f'{where}: placeholder {{{token}}} is not a declared parameter, data or repeat')

    def at_ok(where, at):
        if (why := jsonpath_error(at)):
            errors.append(f'{where}: at {at!r} is not a JSONPath ({why})')
        for token in PLACEHOLDER.findall(str(at)):
            if token not in params:
                errors.append(f'{where}: placeholder {{{token}}} in at is not a declared parameter')

    # pipeline
    if pipeline.get('start') not in recs['workflows'] and pipeline.get('start') not in entries:
        errors.append(f'pipeline.yaml: start {pipeline.get("start")!r} is not a workflow or entry')
    for k, rep in repeats.items():
        spec = (rep or {}).get('listed_by') if isinstance(rep, dict) else None
        if isinstance(spec, dict):
            if len(set(spec) & LISTED_BY) != 1:
                errors.append(f'pipeline.repeats.{k}: listed_by needs exactly one of {sorted(LISTED_BY)} (or a sentence)')
            if 'command' in spec:
                refs_ok(f'pipeline.repeats.{k}', spec['command'])
            if 'files' in spec:
                refs_ok(f'pipeline.repeats.{k}', spec['files'])
            if 'file' in spec:
                if spec['file'] not in data:
                    errors.append(f'pipeline.repeats.{k}: listed_by file {spec["file"]!r} is not in data/')
                at_ok(f'pipeline.repeats.{k}', spec.get('at', ''))
        elif spec is not None and not isinstance(spec, str):
            errors.append(f'pipeline.repeats.{k}: listed_by must be a mapping or a sentence')
    for note in NOTES:
        if note in pipeline and not isinstance(pipeline[note], str):
            errors.append(f'pipeline.yaml: {note} is a note in words')

    # entries
    readers, writers, used = {}, {}, set()
    for eid, e in entries.items():
        where = f'entries/{eid}'
        if e.get('kind') not in ENTRY_KINDS:
            errors.append(f'{where}: kind {e.get("kind")!r} is not one of {sorted(ENTRY_KINDS)}')
        f = str(e.get('file', ''))
        if f.startswith('generated:'):
            if f.split(':', 1)[1] not in data:
                errors.append(f'{where}: file {f!r} names no data record')
        elif source and f and not (source / f).exists():
            errors.append(f'{where}: file {f!r} does not exist in the source')
        for d in as_list(e.get('reads')):
            readers.setdefault(d, []).append(eid)
        for d in as_list(e.get('writes')):
            writers.setdefault(d, []).append(eid)
        for field in ('reads', 'writes', 'qc'):
            for d in as_list(e.get(field)):
                if d not in data:
                    errors.append(f'{where}: {field} names {d!r}, which is not in data/')
        for d, cond in (e.get('reads_when') or {}).items():
            if d not in as_list(e.get('reads')):
                errors.append(f'{where}: reads_when names {d!r}, which is not in its reads')
            errors += condition_errors(cond, set(params), f'{where}.reads_when.{d}')
        for p in as_list(e.get('params')):
            used.add(p)
            if p not in params:
                errors.append(f'{where}: parameter {p!r} is not declared in params/')
        for r in as_list(e.get('per')):
            if r not in repeats:
                errors.append(f'{where}: repeat {r!r} is not declared in pipeline.yaml repeats')
        for line in as_list(e.get('env')) + as_list(e.get('run')):
            refs_ok(where, line)
            for token in PLACEHOLDER.findall(str(line)):
                if token in params and token not in as_list(e.get('params')):
                    errors.append(f'{where}: its run or env uses {{{token}}} but params does not list it')
        for line in as_list(e.get('log')):
            refs_ok(f'{where}.log', line)
        if isinstance(e.get('resources'), dict):
            if extra := set(e['resources']) - RESOURCES:
                errors.append(f'{where}: resources has unknown keys {sorted(extra)}; allowed {sorted(RESOURCES)}')
            refs_ok(f'{where}.resources', yaml.safe_dump(e['resources']))
        elif e.get('resources') is not None:
            errors.append(f'{where}: resources must be a mapping')

    # data
    patterns = {}
    for did, d in data.items():
        where = f'data/{did}'
        loc = location(d)
        kinds = LOCATION_KINDS & set(loc)
        if len(kinds) != 1:
            errors.append(f'{where}: location needs exactly one of {sorted(LOCATION_KINDS)}')
        if extra := set(loc) - LOCATION_KINDS - {'published'}:
            errors.append(f'{where}: location has unknown keys {sorted(extra)}')
        refs_ok(where, yaml.safe_dump(loc))
        for r in as_list(d.get('per')):
            if r not in repeats:
                errors.append(f'{where}: repeat {r!r} is not declared in pipeline.yaml repeats')
        errors += condition_errors(d.get('written_when'), set(params), f'{where}.written_when')
        for p in file_patterns(d):
            if p == '{' + did + '}':
                continue
            shape = PLACEHOLDER.sub('*', p)
            if shape in patterns and patterns[shape] != did:
                errors.append(f'{where}: its location {p!r} is the same file as data/{patterns[shape]}')
            patterns.setdefault(shape, did)
        if did not in readers and did not in writers and not any(
                isinstance(pl, dict) and pl.get('file') == did for r in params.values() for pl in as_list(r.get('set_in'))):
            errors.append(f'{where}: no entry reads or writes it')
        elif did not in writers:
            notes.append(f'{where}: external input (no entry writes it)')
        elif did not in readers:
            notes.append(f'{where}: final output (no entry reads it)')

    # params
    for pid, p in params.items():
        where = f'params/{pid}'
        if p.get('type') and not TYPE.fullmatch(str(p['type'])):
            errors.append(f'{where}: type {p["type"]!r} is not a known type')
        for place in as_list(p.get('set_in')):
            if not isinstance(place, dict):
                errors.append(f'{where}: set_in place {place!r} is not a mapping')
                continue
            if 'file' in place:
                if place['file'] not in data:
                    errors.append(f'{where}: set_in file {place["file"]!r} is not in data/')
                if 'at' not in place:
                    errors.append(f'{where}: a file place needs at (a JSONPath); key and keys are format 1.1')
                else:
                    at_ok(where, place['at'])
                for e in as_list(place.get('for')):
                    if str(e).removeprefix('entries/') not in entries:
                        errors.append(f'{where}: for names {e!r}, which is not a declared entry')
                if extra := set(place) - {'file', 'at', 'for'}:
                    errors.append(f'{where}: a file place has unknown keys {sorted(extra)}')
            elif 'given' in place:
                if place['given'] not in GIVEN_KINDS or not place.get('name'):
                    errors.append(f'{where}: a given place needs given in {sorted(GIVEN_KINDS)} and a name')
            elif 'computed_by' in place:
                if str(place['computed_by']).removeprefix('entries/') not in entries:
                    errors.append(f'{where}: computed_by {place["computed_by"]!r} is not a declared entry')
            else:
                errors.append(f'{where}: set_in place {place} is not file/at, given or computed_by')

    # workflows
    for wid, w in recs['workflows'].items():
        where = f'workflows/{wid}'
        for eid in as_list(w.get('launch')):
            if eid not in entries:
                errors.append(f'{where}: launch entry {eid!r} is not declared')
            elif not entries[eid].get('run'):
                errors.append(f'{where}: launch entry {eid!r} has no run line')
        for step in as_list(w.get('steps')):
            if not isinstance(step, dict) or step.get('entry') not in entries:
                errors.append(f'{where}: step {step!r} does not name a declared entry')
                continue
            errors += condition_errors(step.get('when'), set(params), f'{where}.{step["entry"]}.when')
            used.update(t for t in re.findall(r'[A-Za-z_]\w*', str(step.get('when', ''))) if t in params)

    # rules
    for rid, r in rules.items():
        where = f'rules/{rid}'
        for ref in as_list(r.get('applies_to')):
            kind, _, target = str(ref).partition('/')
            if target not in recs.get(kind, {}):
                errors.append(f'{where}: applies_to {ref} is not declared')
            if kind == 'params':
                used.add(target)

    # issues
    for iid, issue in issues.items():
        where = f'issues/{iid}'
        for ref in as_list(issue.get('about')):
            kind, _, target = str(ref).partition('/')
            if target not in recs.get(kind, {}):
                errors.append(f'{where}: about {ref} is not declared')
        if issue.get('severity') not in SEVERITIES:
            errors.append(f'{where}: severity {issue.get("severity")!r} is not one of {sorted(SEVERITIES)}')
        if source and issue.get('source'):
            errors += source_errors(str(issue['source']), source, where)
        check = issue.get('check')
        if check is None:
            continue
        if not isinstance(check, dict) or check.get('kind') not in CHECK_FIELDS:
            errors.append(f'{where}: check kind {(check or {}).get("kind") if isinstance(check, dict) else check!r} '
                          f'is not one of {sorted(CHECK_FIELDS)}')
            continue
        if lost := CHECK_FIELDS[check['kind']] - set(check):
            errors.append(f'{where}: check {check["kind"]} needs {sorted(lost)}')
        named = []
        if check['kind'] == 'formula' and 'holds' in check:
            try:
                named = formula_names(check['holds'])
                body = parse_formula(check['holds'])[1]
                if any(isinstance(n, ast.Constant) and isinstance(n.value, str) and is_unset(n.value or 'none')
                       for n in ast.walk(body)):
                    errors.append(f'{where}: check compares with an empty string or the text none or null; such a '
                                  'value is None in a formula, so test it with == None or != None')
            except ContractError as error:
                errors.append(f'{where}: check {error}')
        for p in as_list(check.get('param')) + as_list(check.get('params')) + named:
            used.add(p)
            if p not in params:
                errors.append(f'{where}: check names parameter {p!r}, which is not declared')
        if check['kind'] == 'pattern':
            try:
                re.compile(str(check.get('pattern', '')))
            except re.error as error:
                errors.append(f'{where}: check pattern is not a regular expression ({error})')
        if 'template' in check:
            refs_ok(f'{where}.check', check['template'])
            used.update(t for t in PLACEHOLDER.findall(str(check['template'])) if t in params)
        errors += condition_errors(check.get('when'), set(params), f'{where}.check.when')

    # parameters used only inside locations, logs or other places still count as used
    for text in [yaml.safe_dump(location(d)) for d in data.values()] + \
            [str(pl.get('at', '')) for p in params.values() for pl in as_list(p.get('set_in')) if isinstance(pl, dict)] + \
            [yaml.safe_dump(r) for r in repeats.values()] + \
            [str(line) for e in entries.values() for line in as_list(e.get('log'))]:
        used.update(t for t in PLACEHOLDER.findall(text) if t in params)
    for pid, p in params.items():
        kinds = {next(iter(pl)) for pl in as_list(p.get('set_in')) if isinstance(pl, dict) and pl}
        if pid not in used and not kinds & {'computed_by'}:
            notes.append(f'params/{pid}: no entry, workflow, rule, issue or location uses it')
    for suffix, members in per_entry_families(params):
        notes.append(f'size: {len(members)} parameters read *_{suffix} per stage ({", ".join(members[:4])}, ...); '
                     f'if they are one setting, write one parameter with one place per stage (for)')
    shared = {}
    for eid, e in entries.items():
        shared.setdefault(str(e.get('file')), []).append(eid)
    for file, ids in shared.items():
        if len(ids) > 1:
            notes.append(f'size: entries {", ".join(sorted(ids))} all have file {file}; the parts of one file are one entry '
                         f'(described in its steps) unless a user runs each part on its own')
    return errors, notes, recs


def per_entry_families(params: dict, minimum: int = 5) -> list[tuple[str, list[str]]]:
    """Parameters that look like one setting read per entry under prefixed keys
    (gr_partition, ls_partition, ...): `minimum` or more single-key parameters sharing a key
    suffix, whose prefixes (the stages) also share another such suffix (gr_cpus, ls_cpus, ...).
    The second condition keeps out unrelated settings that merely end alike (*_dir, *_mode)."""
    keys = {}
    for pid, p in params.items():
        places = [pl for pl in as_list(p.get('set_in')) if isinstance(pl, dict) and 'at' in pl]
        names = re.findall(r"[A-Za-z_][\w]*", str(places[0]['at'])) if len(places) == 1 else []
        if names:
            keys[pid] = names[-1].lower().split('_')
    counts = {}
    for pid, tokens in keys.items():
        for n in range(1, len(tokens)):
            counts.setdefault('_'.join(tokens[-n:]), set()).add(pid)
    families = {}
    for pid, tokens in keys.items():
        for n in range(len(tokens) - 1, 0, -1):
            if len(counts['_'.join(tokens[-n:])]) >= minimum:
                families.setdefault('_'.join(tokens[-n:]), {})[pid] = '_'.join(tokens[:-n])
                break
    families = {s: m for s, m in families.items() if len(set(m.values())) >= minimum}
    stages = {s: set(m.values()) for s, m in families.items()}
    return sorted((s, sorted(m)) for s, m in families.items()
                  if any(len(stages[s] & stages[t]) >= 3 for t in stages if t != s))


def walk_limits(obj, where, errors):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in LIMITS and isinstance(value, str):
                spaced = key != 'holds'                  # a formula cannot fit by losing its spaces
                size = len(value) if spaced else len(''.join(value.split()))
                if size > LIMITS[key]:
                    errors.append(f"{where}: {key} has {size} characters{'' if spaced else ' besides spaces'}; "
                                  f"limit {LIMITS[key]}")
            walk_limits(value, where, errors)
    elif isinstance(obj, list):
        for value in obj:
            walk_limits(value, where, errors)


def source_errors(text: str, source: Path, where: str) -> list[str]:
    """Each cited `path:line[-line][,line[-line]]` must lie inside the source tree."""
    out = []
    for name, first, last in citations(text):
        if first is None:
            continue                                   # a bare file name is allowed
        part = f'{name}:{first}-{last}'
        path = (source / name).resolve()
        if source.resolve() not in path.parents and path != source.resolve():
            out.append(f'{where}: source {part!r} is outside the source tree')
            continue
        try:
            n = path.read_text(errors='replace').count('\n') + 1
        except OSError:
            out.append(f'{where}: source {part!r} names a file that does not exist')
            continue
        if not 1 <= first <= last <= n:
            out.append(f'{where}: source {part!r} is outside lines 1-{n}')
    return out


def is_dir(path: str) -> bool:
    try:
        return Path(path).is_dir()
    except OSError:
        return False


def compare_outputs(c: dict, values: Values, instance: dict, entries=None, base: Path | None = None) -> list:
    """Predicted files of one repeat instance vs the files really present in those folders.
    Only `entries` (those that would run) are compared when given."""
    findings, patterns, folders = [], [], set()
    repeats = {}
    for name in (c['pipeline'].get('repeats') or {}):
        if name in instance:
            repeats[name] = [instance[name]]
        else:
            try:
                repeats[name] = list_repeat(c, name, values, base)
            except Exception:                         # an unlisted repeat stays a wildcard
                pass
    for eid in (entries if entries is not None else list(c['entries'])):
        for did in writes_now(c, eid, values):
            for pattern in file_patterns(c['data'][did]):
                if pattern == '{' + did + '}':
                    continue
                per = as_list(c['data'][did].get('per'))
                inst = {r: (instance[r] if r in instance else '*') for r in per}
                path, missing = values.text(pattern, eid, inst)
                if missing:
                    findings.append(f'cannot place data/{did}: unresolved {missing}')
                    continue
                path = PLACEHOLDER.sub('*', path)
                if not Path(path).is_absolute():
                    if base is None:
                        continue
                    path = str(base / path)
                patterns.append((did, path))
                folders.add(str(Path(path).parent))
    for did, path in patterns:
        if '*' not in str(Path(path).parent) and is_dir(str(Path(path).parent)) and not glob.glob(path, recursive=True):
            findings.append(f'predicted but absent: data/{did} {path}')
    unexplained = {}
    for folder in sorted(folders):
        if '*' in folder:
            continue
        if not is_dir(folder):
            findings.append(f'predicted folder absent or unreadable: {folder}')
            continue
        try:
            listing = sorted(p for p in Path(folder).iterdir() if p.is_file())
        except OSError as error:
            findings.append(f'cannot list {folder}: {error.strerror}')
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
    parser.add_argument('--target', help='workflow or entry for the pre-run check (default: pipeline start)')
    parser.add_argument('--outputs', action='append', default=[], help='REPEAT=NAME instance to compare with disk')
    parser.add_argument('--values', action='append', default=[], help='PARAM=VALUE given at run time')
    args = parser.parse_args()
    errors, notes, recs = structure(args.contract, args.source)
    for e in errors:
        print('ERROR ', e)
    for n in notes:
        print('note  ', n)
    print('summary: ' + f'{len(errors)} errors; ' + ', '.join(f'{k} {len(recs[k])}' for k in KINDS))
    if errors or not args.config:
        return 1 if errors else 0
    from checks import check_run
    c = {'pipeline': recs['pipeline'], 'folder': args.contract.name, **{k: recs[k] for k in KINDS}}
    files = dict(item.split('=', 1) for item in args.config)
    given = dict(item.split('=', 1) for item in args.values)
    target = args.target or c['pipeline'].get('start')
    report = check_run(c, target, files, str(args.source) if args.source else None, None, given)
    print(f"check_run {target}: {report['verdict']}")
    for p in report['problems']:
        print(f"  {p['level']:5} {p['where']}: {p['problem'][:220]}")
    info = report['run']
    print(f'  entries {info.get("entries")} repeats {info.get("repeats")} inputs {info.get("inputs")}')
    for line in report.get('not_read', []):
        print('  not read:', line)
    if args.outputs:
        try:
            values = Values(c, files, given)
            _, enabled, _ = plan(c, target, values)
        except ContractError as error:
            print(f'reality cannot compare outputs: {error}')
            return 0
        instance = dict(item.split('=', 1) for item in args.outputs)
        for finding in compare_outputs(c, values, instance, enabled, args.source):
            print('reality', finding)
    return 0


if __name__ == '__main__':
    sys.exit(main())
