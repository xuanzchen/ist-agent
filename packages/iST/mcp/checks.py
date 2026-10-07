"""Pre-run check: what the contract declares, then the check rules of its known issues and,
when memory is on, of memory entries.

Check kinds (the `check` of an issue, the `prevent` of a memory entry):
  allowed_values           {param, allowed}              value must be one of `allowed`
  at_most_one_set          {params}                      at most one of them has a value
  equals_template          {param, template}             value must equal the filled template
  max_sections             {data, max}                   the parameter file has at most `max` runs
  distinct_across_sections {template, label}             the filled template differs between runs
  repeat_names             {repeat, pattern, unique_numbers}
  tiff_planes_at_most      {data, param, sample}         TIFF page count <= parameter value
  not_in_both_files        {files}                       no key set in more than one of the files
Memory entries name native keys (`key`, `keys`); they are mapped to parameter ids first.
"""
from __future__ import annotations

import glob
import itertools
import re
import struct
import subprocess
from pathlib import Path

import yaml

from contract import (Unsupported, Values, as_list, file_patterns, is_null, list_repeat, plan,
                      read_parameter_file)

BLOCK, WARN = 'block', 'warn'
TYPES = {'int': int, 'float': float}


def problem(level, where, text, fix=None, unit=None):
    item = {'level': level, 'where': where, 'problem': text}
    if fix:
        item['fix'] = fix
    if unit:
        item['run_unit'] = unit
    return item


def type_error(kind: str, value) -> str | None:
    if is_null(value) or kind is None:
        return None
    base = str(kind).split('[')[0]
    if base == 'bool':
        return None if str(value).strip().lower() in ('0', '1', 'true', 'false', 'yes', 'no') else 'not a boolean'
    if base in TYPES:
        parts = str(value).split(',') if '[' in str(kind) else [value]
        try:
            for part in parts:
                TYPES[base](str(part).strip())
        except ValueError:
            return f'not {kind}'
    if base == 'json':
        try:
            yaml.safe_load(str(value))
        except yaml.YAMLError:
            return 'not valid JSON'
    return None


def glob_of(path: str) -> str:
    return re.sub(r'<[^>]*>', '*', path)


def tiff_pages(path: Path) -> int:
    with path.open('rb') as handle:
        order = {b'II': '<', b'MM': '>'}[handle.read(2)]
        magic = struct.unpack(order + 'H', handle.read(2))[0]
        big = magic == 43
        if big:
            handle.read(4)
            offset = struct.unpack(order + 'Q', handle.read(8))[0]
        else:
            offset = struct.unpack(order + 'I', handle.read(4))[0]
        pages = 0
        while offset and pages < 100000:
            pages += 1
            handle.seek(offset)
            if big:
                count = struct.unpack(order + 'Q', handle.read(8))[0]
                handle.seek(offset + 8 + count * 20)
                offset = struct.unpack(order + 'Q', handle.read(8))[0]
            else:
                count = struct.unpack(order + 'H', handle.read(2))[0]
                handle.seek(offset + 2 + count * 12)
                offset = struct.unpack(order + 'I', handle.read(4))[0]
        return pages


def source_revision(c: dict, pipeline_dir: str | None) -> list[dict]:
    if not pipeline_dir:
        return []
    declared = (c['pipeline'].get('source') or {}).get('revision')
    result = subprocess.run(['git', '-C', pipeline_dir, 'rev-parse', 'HEAD'], capture_output=True, text=True)
    actual = result.stdout.strip()
    if result.returncode != 0:
        return [problem(WARN, 'pipeline', f'{pipeline_dir} is not a git checkout; code revision unknown')]
    if declared and actual != declared:
        return [problem(BLOCK, 'pipeline', f'checkout is at {actual[:12]}, contract describes {declared[:12]}',
                        'use a contract for this revision, or check out the declared revision')]
    return []


def check_unit(c: dict, target: str, files: dict, unit, memory_rules: list) -> tuple[list, dict]:
    values = Values(c, files, unit)
    found, info = [], {}
    entries, unknown = plan(c, target, values)
    info['entries'] = entries
    for step in unknown:
        found.append(problem(WARN, f"workflows/{target}", f"cannot evaluate when {step.get('when')!r} for {step['entry']}; assumed enabled", unit=unit))
    # parameter values
    for eid in entries:
        for pid in c['entries'][eid].get('params') or []:
            record = c['params'].get(pid, {})
            try:
                value, where = values.get(pid, eid)
            except Exception as error:      # a contract the tools cannot evaluate is a finding
                found.append(problem(BLOCK, f'params/{pid}', f'cannot evaluate: {error}', unit=unit))
                continue
            if where is None:
                found.append(problem(BLOCK, f'params/{pid}', f'no value for {pid} (needed by {eid})',
                                     f"set it in {record.get('set_in')}", unit))
                continue
            error = type_error(record.get('type'), value)
            if error:
                found.append(problem(BLOCK, f'params/{pid}', f'{pid}={value!r} is {error}', unit=unit))
            if record.get('choices') and not is_null(value) and str(value) not in map(str, record['choices']):
                found.append(problem(BLOCK, f'params/{pid}', f"{pid}={value!r} not in {record['choices']}", unit=unit))
    # repeats
    repeats = {}
    for name in (c['pipeline'].get('repeats') or {}):
        try:
            repeats[name] = list_repeat(c, name, values)
        except Unsupported as error:
            info.setdefault('not_listed', []).append(str(error))
        except Exception as error:      # a failing listing command is a finding, not a crash
            found.append(problem(WARN, 'pipeline.repeats', f'listing {name} failed: {error}', unit=unit))
    info['repeats'] = {k: len(v) for k, v in repeats.items()}
    for name, items in repeats.items():
        if not items and any(name in as_list(c['entries'][e].get('per')) for e in entries):
            found.append(problem(BLOCK, f'pipeline.repeats.{name}', f'no {name} found', 'check the input location', unit))
    # inputs: read by an enabled entry, not written by an earlier enabled one
    written, checked = set(), {}
    for eid in entries:
        entry = c['entries'][eid]
        for did in entry.get('reads') or []:
            condition = (entry.get('reads_when') or {}).get(did)
            if did in written or values.condition(condition, eid) is False or did in checked:
                continue
            checked[did] = check_input(c, did, values, eid, repeats, found, unit)
        written.update(entry.get('writes') or [])
    info['inputs'] = checked
    if not entries:
        found.append(problem(WARN, f'workflows/{target}', 'no entry is enabled in this run unit; nothing would run', unit=unit))
        return found, info
    # memory check rules
    for item in memory_rules:
        run_gate(item, c, values, repeats, files, found, unit, entries)
    return found, info


def check_input(c, did, values, eid, repeats, found, unit) -> str:
    record = c['data'][did]
    if did in values.files:
        return 'given'
    patterns = file_patterns(record)
    if not patterns:
        return 'not a file; not checked'
    per = [r for r in as_list(record.get('per')) if r in repeats]
    instances = [dict(zip(per, combo)) for combo in itertools.product(*[repeats[r] for r in per])]
    missing, total = [], 0
    for instance in instances or [{}]:
        for pattern in patterns:
            path, unresolved = values.text(pattern, eid, instance)
            if unresolved:
                found.append(problem(BLOCK, f'data/{did}', f'cannot resolve {unresolved} in its location', unit=unit))
                return 'unresolved'
            total += 1
            if not glob.glob(glob_of(path)):
                missing.append(path)
    if missing:
        found.append(problem(BLOCK, f'data/{did}', f'{len(missing)} of {total} expected input location(s) missing, e.g. {missing[:3]}',
                             unit=unit))
        return f'{total - len(missing)}/{total} present'
    return f'{total}/{total} present'


def run_gate(item, c, values, repeats, files, found, unit, entries):
    gate = item.get('gate') or {}
    kind = gate.get('kind')
    level = BLOCK if item.get('severity') == 'blocking' else WARN
    where = item['where']
    fix = item.get('remedy')

    def fail(text):
        found.append(problem(level, where, text, fix, unit))
    used = {p for e in entries for p in c['entries'][e].get('params') or []}
    if kind == 'allowed_values':
        if gate['param'] in used:
            value, _ = values.get(gate['param'], entries[0])
            if not is_null(value) and str(value) not in map(str, gate['allowed']):
                fail(f"{gate['param']}={value!r}; only {gate['allowed']} work")
    elif kind == 'at_most_one_set':
        present = [p for p in gate['params'] if not is_null(values.get(p)[0])]
        if len(present) > 1:
            fail(f'{present} are all set')
    elif kind == 'equals_template':
        if gate['param'] in used:
            actual, _ = values.get(gate['param'], entries[-1])
            expected, missing = values.text(gate['template'])
            if missing:
                fail(f'cannot fill {missing} to check {gate["param"]}')
            elif str(actual) != expected:
                fail(f"{gate['param']}={actual!r} but this run produces {expected!r}")
    elif kind == 'repeat_names':
        names = repeats.get(gate['repeat'])
        if names is not None:
            bad = [n for n in names if not re.fullmatch(gate['pattern'], n)]
            if bad:
                fail(f"names outside {gate['pattern']}: {bad[:5]}")
            if gate.get('unique_numbers'):
                numbers = [int(m.group()) for n in names if (m := re.search(r'\d+', n))]
                dupes = sorted({n for n in numbers if numbers.count(n) > 1})
                if dupes:
                    fail(f'duplicate numbers {dupes[:5]}')
    elif kind == 'tiff_planes_at_most':
        limit, _ = values.get(gate['param'], entries[0])
        record = c['data'][gate['data']]
        per = [r for r in as_list(record.get('per')) if r in repeats]
        instance = {r: repeats[r][0] for r in per if repeats[r]}
        paths = []
        for pattern in file_patterns(record):
            path, _ = values.text(pattern, None, instance)
            paths += sorted(glob.glob(glob_of(path)))
        over = []
        for path in paths[:gate.get('sample', 8)]:
            try:
                if tiff_pages(Path(path)) > int(limit):
                    over.append(Path(path).name)
            except (OSError, KeyError, struct.error):
                pass
        if over:
            fail(f"{over[:3]} have more planes than {gate['param']}={limit}")
    elif kind == 'unmapped':
        found.append(problem(WARN, where, f"memory refers to {gate['names']}, which this contract does not declare", unit=unit))
    elif kind in ('max_sections', 'distinct_across_sections', 'not_in_both_files'):
        pass                                    # whole-file rules; see check_file_rules
    else:
        found.append(problem(WARN, where, f'check kind {kind!r} is not supported by this tool', unit=unit))


def check_file_rules(c, files, units, memory_rules) -> list:
    found = []
    for item in memory_rules:
        gate = item.get('gate') or {}
        level = BLOCK if item.get('severity') == 'blocking' else WARN
        where, fix = item['where'], item.get('remedy')
        if gate.get('kind') == 'max_sections' and gate.get('data') in files and len(units) > gate['max']:
            found.append(problem(level, where, f"{len(units)} runs in one file ({', '.join(map(str, units))}); at most {gate['max']} is safe", fix))
        elif gate.get('kind') == 'distinct_across_sections' and len(units) > 1:
            seen = {}
            for unit in units:
                text, missing = Values(c, files, unit).text(gate['template'])
                if not missing and text in seen:
                    found.append(problem(level, where, f"{seen[text]} and {unit} share one {gate.get('label', 'value')}: {text}", fix))
                seen.setdefault(text, unit)
        elif gate.get('kind') == 'not_in_both_files':
            present = [d for d in gate['files'] if d in files]
            keys = [set(k for k, v in (read_parameter_file(Path(files[d])) or {}).items() if not is_null(v))
                    for d in present if not hasattr(read_parameter_file(Path(files[d])), 'sections')]
            if len(keys) > 1:
                both = sorted(set.intersection(*keys))
                if both:
                    found.append(problem(level, where, f'{both[:8]} are set in more than one of {present}', fix))
    return found


def native_key_to_param(c: dict, key: str) -> str | None:
    """The contract parameter set by a native key (config key, flag or input name)."""
    for pid, record in c['params'].items():
        for place in as_list(record.get('set_in')):
            if not isinstance(place, dict):
                continue
            keys = place.get('keys')
            names = list(keys.values()) if isinstance(keys, dict) else [place.get('key')]
            if any(str(n).lower() == str(key).lower() for n in names if n):
                return pid
    return key if key in c['params'] else None


def check_rules(c: dict, pipeline: str, memory: Path | None) -> list:
    """Executable checks: the contract's known issues always, memory entries only when given.
    Memory refers to native keys; they are mapped to this contract's parameter ids here."""
    rules = [{'where': f'issues/{iid}', 'severity': issue.get('severity'), 'remedy': issue.get('remedy'),
              'gate': issue['check']} for iid, issue in (c.get('issues') or {}).items() if issue.get('check')]
    if memory is None or not (memory / f'{pipeline}.yaml').is_file():
        return rules
    doc = yaml.safe_load((memory / f'{pipeline}.yaml').read_text()) or {}
    for item in doc.get('experience') or []:
        gate = dict(item.get('prevent') or {})
        if not gate:
            continue
        for field in ('key', 'keys'):
            if field in gate:
                names = as_list(gate.pop(field))
                params = [native_key_to_param(c, n) for n in names]
                if None in params:
                    rules.append({'where': f"memory/{item.get('id')}", 'severity': 'minor',
                                  'gate': {'kind': 'unmapped', 'names': names}})
                    gate = None
                    break
                gate['param' if field == 'key' else 'params'] = params[0] if field == 'key' else params
        if gate:
            rules.append({'where': f"memory/{item.get('id')}", 'severity': item.get('severity', 'correctness'),
                          'remedy': item.get('fix'), 'gate': gate})
    return rules


def check_run(c, pipeline, target, files, unit=None, pipeline_dir=None, memory=None) -> dict:
    rules = check_rules(c, pipeline, memory)
    for did, path in files.items():
        if did not in c['data']:
            raise ValueError(f'{did!r} is not a data id of {pipeline}')
        try:
            read_parameter_file(Path(path))
        except Exception as error:              # unreadable parameter file: report, do not crash
            return {'verdict': 'blocked', 'problems': [problem(BLOCK, f'data/{did}', f'cannot read {path}: {error}')],
                    'runs': {}, 'check_rules': len(rules), 'rules_to_respect': []}
    units = Values.units(c, files)
    if unit is not None:
        if unit not in units:
            raise ValueError(f'run unit {unit!r} not in {units}')
    found = source_revision(c, pipeline_dir) + check_file_rules(c, files, units, rules)
    details = {}
    for u in ([unit] if unit is not None else units):
        problems, info = check_unit(c, target, files, u, rules)
        found += problems
        details[str(u) if u is not None else 'run'] = info
    blocked = any(p['level'] == BLOCK for p in found)
    rules_note = [f"rules/{r}: {rec['statement'].strip()}" for r, rec in c['rules'].items() if 'table' not in rec]
    return {'verdict': 'blocked' if blocked else 'ok', 'problems': found, 'runs': details,
            'check_rules': len(rules), 'rules_to_respect': rules_note}
