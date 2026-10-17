"""Pre-run check: the contract's declarations, its known issues' checks and, when memory is
on, memory checks, for one planned run.

Check kinds (the `check` of an issue uses contract ids; the `prevent` of a memory entry uses
native names: `key`/`keys` for config keys, `{native_key}` in templates, `files` for a file
pattern). Every kind accepts `when` (a condition) to apply only then.
  allowed_values           {param, allowed}              value must be one of `allowed`
  at_least                 {param, min}                  numeric value >= min
  at_most_one_set          {params}                      at most one has a value (false/0 of a bool is unset)
  equals_template          {param, template}             value equals the filled template
  max_sections             {data, max}                   the parameter file holds at most `max` runs
  distinct_across_sections {template, label}             the filled template differs between runs
  repeat_names             {repeat, pattern, unique_numbers}
  tiff_planes_at_most      {data | files, param, sample} TIFF page count <= parameter value
  not_in_both_files        {files}                       no key set in more than one parameter file
"""
from __future__ import annotations

import getpass
import glob
import itertools
import json
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

import yaml

from contract import (MISSING, ContractError, Unsupported, Values, as_list, expected_files, file_patterns,
                      is_unset, key_value, list_repeat, location, memory_key, parameter_files, plan, read_parameter_file,
                      scalar_text, truthy, writes_now)

BLOCK, WARN = 'block', 'warn'
OUTSIDE = 'would write outside the allowed folders'      # start_run refuses this even when forced
BUSY = 'whose jobs are still queued or running'          # start_run shows this warning with its commands


def write_roots() -> list[Path]:
    """Folders a run may write to (IST_WRITE_ROOTS, colon-separated); none means unchecked."""
    return [Path(r).resolve() for r in os.environ.get('IST_WRITE_ROOTS', '').split(':') if r.strip()]


def is_outside(path: str, roots: list[Path]) -> bool:
    fixed = Path(re.split(r'[*?\[]', path, maxsplit=1)[0] or '/')
    target = fixed.resolve()
    return not any(target == r or r in target.parents for r in roots)
CHECK_KINDS = ('allowed_values', 'at_least', 'at_most_one_set', 'equals_template', 'max_sections',
               'distinct_across_sections', 'repeat_names', 'tiff_planes_at_most', 'not_in_both_files')
NUMBER = {'int': int, 'float': float}


def problem(level, where, text, fix=None, unit=None):
    item = {'level': level, 'where': where, 'problem': text}
    if fix:
        item['fix'] = fix
    if unit is not None:
        item['run_unit'] = unit
    return item


def busy_outputs(c: dict) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Runs of this workspace with jobs still queued or running ({run id: jobs}), and the files
    those runs write ({path: run id}). A job belongs to the run that recorded its id, else (a
    controller's stage job, submitted from inside the workspace) to the latest run created
    before it was submitted."""
    workspace = os.environ.get('IST_WORKSPACE', '').rstrip('/')
    squeue = os.environ.get('IST_SQUEUE') or 'squeue'
    runs = []
    for path in sorted(Path(workspace, '.ist/runs').glob('*/run.json')) if workspace else []:
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if record.get('submitted') and record.get('pipeline') == c['folder']:
            runs.append(record)
    if not runs or not shutil.which(squeue):
        return {}, {}
    try:
        queue = subprocess.run([squeue, '-u', getpass.getuser(), '-h', '-o', '%i|%j|%Z|%V'], capture_output=True,
                               text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}, {}
    recorded = {str(j): r['run_id'] for r in runs for j in r.get('job_ids') or []}
    jobs: dict[str, list[str]] = {}
    for line in queue.splitlines():
        job, name, workdir, submitted = (line.strip().split('|') + ['', '', ''])[:4]
        owner = recorded.get(job.split('_')[0])
        if owner is None and (workdir == workspace or workdir.startswith(workspace + '/')):
            earlier = [r for r in runs if r['created'][:19] <= submitted[:19]]
            owner = max(earlier, key=lambda r: r['created'][:19])['run_id'] if earlier else None
        if owner:
            jobs.setdefault(owner, []).append(f'{job} {name}')
    files: dict[str, str] = {}
    for record in runs:
        if record['run_id'] not in jobs:
            continue
        copies = {d: v['copy'] for d, v in record['parameter_files'].items()}
        for unit, frozen in record['units'].items():
            try:
                values = Values(c, copies, None if unit == 'None' else unit, record.get('values'))
                for eid in frozen['entries']:
                    for _, path, _ in expected_files(c, eid, values, frozen['repeats'], Path(record['pipeline_dir'])):
                        if path:
                            files.setdefault(path, record['run_id'])
            except (ContractError, Unsupported, KeyError, OSError):
                continue
    return jobs, files


def list_items(kind, value) -> list:
    """The items of a value of a list type (`str[]`, `int[3]`), else the value alone."""
    if '[' not in str(kind or ''):
        return [value]
    return value if isinstance(value, list) else [v.strip() for v in str(value).strip('[]').split(',') if v.strip()]


def type_error(kind, value) -> str | None:
    if is_unset(value) or not kind:
        return None
    kind = str(kind)
    base, is_list = kind.split('[')[0], '[' in kind
    if is_list:
        items = list_items(kind, value)
        size = re.search(r'\[(\d+)\]', kind)
        if size and len(items) != int(size.group(1)):
            return f'not {kind} ({len(items)} values)'
        for item in items:
            error = type_error(base, item)
            if error:
                return f'not {kind} ({error})'
        return None
    if base == 'bool':
        ok = isinstance(value, bool) or str(value).strip().lower() in ('0', '1', 'true', 'false', 'yes', 'no', 'on', 'off')
        return None if ok else 'not a boolean'
    if base in NUMBER:
        try:
            NUMBER[base](str(value).strip())
        except ValueError:
            return f'not {base}'
    if base == 'json' and isinstance(value, str):
        try:
            json.loads(value)
        except ValueError:
            return 'not valid JSON'
    return None


def glob_of(path: str) -> str:
    return re.sub(r'<[^>]*>', '*', path)


def tiff_pages(path: Path) -> int:
    with path.open('rb') as handle:
        order = {b'II': '<', b'MM': '>'}[handle.read(2)]
        big = struct.unpack(order + 'H', handle.read(2))[0] == 43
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
    declared = str((c['pipeline'].get('source') or {}).get('revision') or '')
    head = subprocess.run(['git', '-C', pipeline_dir, 'rev-parse', 'HEAD'], capture_output=True, text=True)
    if head.returncode != 0:
        return [problem(WARN, 'pipeline', f'{pipeline_dir} is not a git checkout; code revision unknown')]
    actual = head.stdout.strip()
    found = []
    if declared and not (actual.startswith(declared) or declared.startswith(actual)):
        found.append(problem(BLOCK, 'pipeline', f'checkout is at {actual[:12]}, contract describes {declared[:12]}',
                             'use a contract for this revision, or check out the declared revision'))
    dirty = subprocess.run(['git', '-C', pipeline_dir, 'status', '--porcelain', '--untracked-files=no'],
                           capture_output=True, text=True).stdout.strip()
    if dirty:
        found.append(problem(WARN, 'pipeline', f'checkout has local changes: {dirty.splitlines()[:3]}'))
    return found


# ---------------------------------------------------------------- rules (issues and memory)

def native_key_to_param(c: dict, key: str) -> str | None:
    for pid, record in c['params'].items():
        for place in as_list(record.get('set_in')):
            if not isinstance(place, dict):
                continue
            keys = place.get('keys')
            names = list(keys.values()) if isinstance(keys, dict) else [place.get('key'), place.get('name')]
            if any(n and str(n).lower() == str(key).lower() for n in names):
                return pid
    return None


def translate_memory_check(c: dict, check: dict) -> tuple[dict | None, str | None]:
    """Map a memory check's native names to this contract's ids; return (check, error)."""
    out = dict(check)
    for field, target in (('key', 'param'), ('keys', 'params')):
        if field in out:
            names = as_list(out.pop(field))
            params = [native_key_to_param(c, n) for n in names]
            if None in params:
                return None, f'this contract sets none of {[n for n, p in zip(names, params) if p is None]}'
            out[target] = params[0] if field == 'key' else params
    for field in ('template',):
        if field in out:
            def swap(match):
                return '{' + (native_key_to_param(c, match.group(1)) or match.group(1)) + '}'
            out[field] = re.sub(r'\{([A-Za-z_][\w.-]*)\}', swap, str(out[field]))
    if out.get('when'):                       # `key`, `key == value` parts joined by `and`, with native keys
        parts = []
        for part in str(out['when']).split(' and '):
            name, rest = re.match(r'\s*([A-Za-z_][\w.-]*)(.*)', part).groups()
            if (pid := native_key_to_param(c, name)) is None:
                return None, f'this contract sets no parameter by native key {name!r} (in when)'
            parts.append(pid + rest)
        out['when'] = ' and '.join(parts)
    return out, None


def check_rules(c: dict, memory: Path | None) -> list[dict]:
    rules = [{'where': f'issues/{iid}', 'severity': issue.get('severity'), 'remedy': issue.get('remedy'),
              'check': issue['check']}
             for iid, issue in (c.get('issues') or {}).items() if isinstance(issue.get('check'), dict)]
    path = memory / f'{memory_key(c)}.yaml' if memory else None
    if not path or not path.is_file():
        return rules
    doc = yaml.safe_load(path.read_text()) or {}
    for item in as_list(doc.get('experience')):
        if not isinstance(item, dict) or not isinstance(item.get('prevent'), dict):
            continue
        check, error = translate_memory_check(c, item['prevent'])
        rules.append({'where': f"memory/{item.get('id')}", 'severity': item.get('severity', 'blocking'),
                      'remedy': item.get('fix'), 'check': check, 'error': error})
    return rules


def run_rule(rule, c, values, repeats, files, entries, unit) -> list[dict]:
    """Evaluate one rule for one run unit; any failure of the rule itself is a warning."""
    check, where, fix = rule.get('check') or {}, rule['where'], rule.get('remedy')
    level = BLOCK if rule.get('severity') == 'blocking' else WARN
    if rule.get('error'):
        return [problem(WARN, where, f"memory check not applied: {rule['error']}", unit=unit)]
    kind = check.get('kind')
    try:
        if check.get('when') is not None and values.condition(check['when'], entries[0] if entries else None) is not True:
            return []
        used = {p for e in entries for p in as_list(c['entries'][e].get('params'))}

        def value(pid):
            for e in entries:
                if pid in as_list(c['entries'][e].get('params')):
                    return values.get(pid, e)[0]
            return values.get(pid)[0]

        def fail(text):
            return [problem(level, where, text, fix, unit)]
        if kind == 'allowed_values':
            if check['param'] in used:
                v = value(check['param'])
                if not is_unset(v) and scalar_text(v) not in map(str, as_list(check['allowed'])):
                    return fail(f"{check['param']}={scalar_text(v)!r}; only {as_list(check['allowed'])} work")
        elif kind == 'at_least':
            if check['param'] in used:
                v = value(check['param'])
                if not is_unset(v) and float(scalar_text(v)) < float(check['min']):
                    return fail(f"{check['param']}={scalar_text(v)} is below {check['min']}")
        elif kind == 'at_most_one_set':
            present = []
            for pid in as_list(check['params']):
                v = value(pid)
                is_bool = str(c['params'].get(pid, {}).get('type')) == 'bool'
                if (truthy(v) if is_bool else not is_unset(v)):
                    present.append(pid)
            if len(present) > 1:
                return fail(f'{present} are all set; at most one may be')
        elif kind == 'equals_template':
            if check['param'] in used:
                actual = value(check['param'])
                expected, missing = values.text(str(check['template']), entries[-1] if entries else None)
                if missing:
                    return [problem(WARN, where, f'cannot fill {missing} to check {check["param"]}', unit=unit)]
                if scalar_text(actual) != expected:
                    return fail(f"{check['param']}={scalar_text(actual)!r} but this run produces {expected!r}")
        elif kind == 'repeat_names':
            names = repeats.get(check['repeat'])
            if names is not None:
                bad = [n for n in names if not re.fullmatch(str(check['pattern']), n)]
                if bad:
                    return fail(f"names outside {check['pattern']}: {bad[:5]}")
                if check.get('unique_numbers'):
                    numbers = [int(m.group()) for n in names if (m := re.search(r'\d+', n))]
                    dupes = sorted({n for n in numbers if numbers.count(n) > 1})
                    if dupes:
                        return fail(f'duplicate numbers {dupes[:5]}')
        elif kind == 'tiff_planes_at_most':
            limit = value(check['param'])
            if is_unset(limit):
                return []
            if 'data' in check:
                record = c['data'][check['data']]
                per = [r for r in as_list(record.get('per')) if repeats.get(r)]
                instance = {r: repeats[r][0] for r in per}
                patterns = [values.text(p, None, instance)[0] for p in file_patterns(record)]
            else:
                patterns = [values.text(re.sub(r'\{([A-Za-z_][\w.-]*)\}',
                                               lambda m: '{' + (native_key_to_param(c, m.group(1)) or m.group(1)) + '}',
                                               str(check['files'])))[0]]
            paths = sorted(p for pattern in patterns for p in glob.glob(glob_of(pattern)))
            over = [Path(p).name for p in paths[:int(check.get('sample', 8))]
                    if tiff_pages(Path(p)) > int(scalar_text(limit))]
            if over:
                return fail(f"{over[:3]} have more planes than {check['param']}={scalar_text(limit)}")
        elif kind in ('max_sections', 'distinct_across_sections', 'not_in_both_files'):
            return []                                   # whole-file kinds: see file_rules
        else:
            return [problem(WARN, where, f'check kind {kind!r} is not supported', unit=unit)]
    except (KeyError, ValueError, TypeError, OSError, struct.error, Unsupported, ContractError) as error:
        return [problem(WARN, where, f'check could not be evaluated: {type(error).__name__}: {error}', unit=unit)]
    return []


def file_rules(c, files, units, rules) -> list[dict]:
    found = []
    for rule in rules:
        check, where, fix = rule.get('check') or {}, rule['where'], rule.get('remedy')
        level = BLOCK if rule.get('severity') == 'blocking' else WARN
        kind = check.get('kind')
        try:
            if kind == 'max_sections':
                sectioned = check.get('data') in files or (rule['where'].startswith('memory/') and any(
                    (c['data'].get(d) or {}).get('sections') for d in files))
                if sectioned and len(units) > int(check['max']):
                    found.append(problem(level, where, f"{len(units)} runs in one file ({', '.join(map(str, units))}); "
                                                       f"at most {check['max']} is safe", fix))
            elif kind == 'distinct_across_sections' and len(units) > 1:
                seen = {}
                for unit in units:
                    text, missing = Values(c, files, unit).text(str(check['template']))
                    if not missing and text in seen:
                        found.append(problem(level, where, f"{seen[text]} and {unit} share one "
                                                           f"{check.get('label', 'value')}: {text}", fix))
                    seen.setdefault(text, unit)
            elif kind == 'not_in_both_files':
                sets = []
                for did in as_list(check['files']):
                    if did in files:
                        parsed = read_parameter_file(Path(files[did]))
                        if isinstance(parsed, dict):
                            sets.append({k for k, v in parsed.items() if not is_unset(v)})
                if len(sets) > 1 and (both := sorted(set.intersection(*sets))):
                    found.append(problem(level, where, f'{both[:8]} are set in more than one parameter file', fix))
        except (KeyError, ValueError, TypeError, ContractError) as error:
            found.append(problem(WARN, where, f'check could not be evaluated: {type(error).__name__}: {error}'))
    return found


# ---------------------------------------------------------------- one run unit

def check_input(c, did, values, entry, repeats, base) -> tuple[str, list[dict]]:
    record = c['data'][did]
    if did in values.files:
        return 'given', []
    loc = location(record)
    if 'workflow_input' in loc:
        name = loc['workflow_input']
        for fid, parsed in values.parsed.items():
            if (value := key_value(parsed, name)) is not MISSING:
                path = Path(scalar_text(value))
                if not path.is_absolute():
                    path = values.files[fid].parent / path
                if path.exists():
                    return 'present', []
                return 'missing', [problem(BLOCK, f'data/{did}', f'workflow input {name} points to {path}, which does not exist')]
        return 'not set in the given files', []
    patterns = [p for p in as_list(loc.get('file'))]
    if not patterns:
        return 'not on disk; not checked', []
    per = [r for r in as_list(record.get('per')) if r in repeats]
    instances = [dict(zip(per, combo)) for combo in itertools.product(*[repeats[r] for r in per])] or [{}]
    missing, total = [], 0
    for instance in instances:
        for pattern in patterns:
            path, unresolved = values.text(pattern, entry, instance)
            if unresolved:
                return 'unresolved', [problem(BLOCK, f'data/{did}', f'cannot resolve {unresolved} in its location')]
            if base is not None and not Path(path).is_absolute():
                path = str(base / path)
            total += 1
            if not glob.glob(glob_of(path)):
                missing.append(path)
    if missing:
        return f'{total - len(missing)}/{total} present', [problem(
            BLOCK, f'data/{did}', f'{len(missing)} of {total} expected input location(s) missing, e.g. {missing[:2]}')]
    return f'{total}/{total} present', []


def check_unit(c, target, files, unit, rules, given, base, busy=({}, {})) -> tuple[list, dict]:
    values = Values(c, files, unit, given)
    found, info = [], {}
    launch, entries, unknown = plan(c, target, values)
    info['entries'] = entries
    if launch:
        info['launch'] = launch
    for step in unknown:
        found.append(problem(WARN, f'workflows/{target}', f"cannot evaluate when {step.get('when')!r} for "
                                                          f"{step['entry']}; assumed enabled", unit=unit))
    if not entries:
        found.append(problem(WARN, f'workflows/{target}', 'no entry is enabled in this run unit; nothing would run', unit=unit))
        return found, info
    # parameters of every entry that would run, launchers included
    needed: dict[str, list[str]] = {}
    for eid in launch + entries:
        for pid in as_list(c['entries'][eid].get('params')):
            needed.setdefault(pid, []).append(eid)
    for pid, users in needed.items():
        record = c['params'].get(pid, {})
        try:
            value, where = values.get(pid, users[0])
        except (Unsupported, ContractError, KeyError) as error:
            found.append(problem(BLOCK, f'params/{pid}', f'cannot evaluate: {error}', unit=unit))
            continue
        if where is None:
            places = as_list(record.get('set_in'))
            if any(isinstance(p, dict) and 'given' in p for p in places):
                found.append(problem(BLOCK, f'params/{pid}', f'no value for {pid} (needed by {", ".join(users[:4])})',
                                     f'supply it in values: {{"{pid}": ...}}', unit))
            else:
                found.append(problem(BLOCK, f'params/{pid}', f'no value for {pid} (needed by {", ".join(users[:4])})',
                                     f'set it in {places}', unit))
            continue
        if where.startswith('computed'):
            continue
        error = type_error(record.get('type'), value)
        if error:
            found.append(problem(BLOCK, f'params/{pid}', f'{pid}={scalar_text(value)!r} is {error}', unit=unit))
        allowed = list(map(str, as_list(record.get('choices'))))
        outside = [scalar_text(v) for v in list_items(record.get('type'), value) if scalar_text(v) not in allowed]
        if allowed and not is_unset(value) and outside:
            found.append(problem(BLOCK, f'params/{pid}', f"{pid}={scalar_text(value)!r}: {', '.join(outside)} not in {record['choices']}",
                                 unit=unit))
    # repeats
    repeats = {}
    for name in (c['pipeline'].get('repeats') or {}):
        try:
            repeats[name] = list_repeat(c, name, values, base)
        except Unsupported as error:
            info.setdefault('not_listed', []).append(str(error))
        except (subprocess.SubprocessError, OSError) as error:
            found.append(problem(WARN, 'pipeline.repeats', f'listing {name} failed: {error}', unit=unit))
    info['repeats'] = {k: len(v) for k, v in repeats.items()}
    for name, items in repeats.items():
        if not items and any(name in as_list(c['entries'][e].get('per')) for e in entries):
            found.append(problem(BLOCK, f'pipeline.repeats.{name}', f'no {name} found', 'check the input location', unit))
    # inputs: read by an entry that would run and not written by an earlier one
    written, checked = set(), {}
    for eid in launch + entries:
        entry = c['entries'][eid]
        for did in as_list(entry.get('reads')):
            condition = (entry.get('reads_when') or {}).get(did)
            if did in written or did in checked or values.condition(condition, eid) is False:
                continue
            checked[did], problems = check_input(c, did, values, eid, repeats, base)
            found += [dict(p, run_unit=unit) for p in problems]
        written.update(writes_now(c, eid, values))
    info['inputs'] = checked
    # outputs that already exist would be overwritten or reused
    for eid in entries:
        present = total = 0
        for _, path, _ in expected_files(c, eid, values, repeats, base):
            if path:
                total += 1
                present += bool(glob.glob(glob_of(path)))
        if present:
            found.append(problem(WARN, f'entries/{eid}', f'{present} of {total} outputs already exist; this run would '
                                                         f'overwrite or reuse them', unit=unit))
    # outputs that an earlier run, its jobs still in the queue, writes too
    jobs, taken = busy
    for eid in entries if taken else []:
        paths = [p for _, p, _ in expected_files(c, eid, values, repeats, base) if p]
        shared = [p for p in paths if p in taken]
        if shared:
            owners = sorted({taken[p] for p in shared})
            listed = [j for o in owners for j in jobs[o]]
            found.append(problem(WARN, f'entries/{eid}', f"{len(shared)} of {len(paths)} outputs are also written by run "
                                 f"{', '.join(owners)}, {BUSY} ({', '.join(listed[:5])}{' ...' if len(listed) > 5 else ''}); "
                                 f"starting now lets both write them at once, e.g. {shared[0]}",
                                 'wait until those jobs leave the queue, or cancel them first, or write this run elsewhere',
                                 unit=unit))
    if (roots := write_roots()):
        for eid in entries:
            paths = [p for _, p, _ in expected_files(c, eid, values, repeats, base) if p]
            for pattern in as_list(c['entries'][eid].get('log')):
                text, lost = values.text(str(pattern).replace('*', '0'), eid)
                paths += [] if lost else [text if Path(text).is_absolute() or base is None else str(base / text)]
            away = sorted({p for p in paths if is_outside(p, roots)})
            if away:
                found.append(problem(BLOCK, f'entries/{eid}', f"{OUTSIDE}: {', '.join(away[:3])}"
                                     f"{f' and {len(away) - 3} more' if len(away) > 3 else ''}",
                                     f'point its outputs into {roots[0]}', unit=unit))
    for rule in rules:
        found += run_rule(rule, c, values, repeats, files, launch + entries, unit)
    return found, info


def merge(problems: list[dict]) -> list[dict]:
    """Report identical problems once, listing the run units they occur in."""
    merged = {}
    for p in problems:
        key = (p['level'], p['where'], p['problem'], p.get('fix'))
        item = merged.setdefault(key, {k: v for k, v in p.items() if k != 'run_unit'})
        if p.get('run_unit') is not None:
            item.setdefault('run_units', []).append(p['run_unit'])
    out = list(merged.values())
    for item in out:
        if len(item.get('run_units', [])) > 6:
            item['run_units'] = item['run_units'][:6] + [f"... {len(item['run_units']) - 6} more"]
    return sorted(out, key=lambda p: p['level'] != BLOCK)


def check_run(c, target, files, unit=None, pipeline_dir=None, memory=None, given=None) -> dict:
    rules = check_rules(c, Path(memory) if memory else None)
    base = Path(pipeline_dir).resolve() if pipeline_dir else None

    def refused(where, text):
        return {'verdict': 'blocked', 'problems': [problem(BLOCK, where, text)], 'runs': {},
                'check_rules': len(rules), 'rules_to_respect': []}
    for did, path in files.items():
        if did not in c['data']:
            return refused(f'data/{did}', f'{did!r} is not a data id; parameter files are {parameter_files(c)}')
        try:
            read_parameter_file(Path(path), str(c['data'][did].get('format', '')))
        except ContractError as error:
            return refused(f'data/{did}', str(error))
    try:
        units = Values.units(c, files)
    except ContractError as error:
        return refused('parameter files', str(error))
    if unit is not None and unit not in units:
        return refused('parameter files', f'run unit {unit!r} not in {units}')
    found = source_revision(c, pipeline_dir) + file_rules(c, files, units, rules)
    details, busy = {}, busy_outputs(c)
    for u in ([unit] if unit is not None else units):
        try:
            problems, info = check_unit(c, target, files, u, rules, given or {}, base, busy)
        except ContractError as error:
            problems, info = [problem(BLOCK, 'run', str(error), unit=u)], {}
        found += problems
        details[str(u) if u is not None else 'run'] = info
    found = merge(found)
    rules_note = [f"rules/{r}: {str(rec.get('statement', '')).strip()[:200]}"
                  for r, rec in c['rules'].items() if 'table' not in rec]
    return {'verdict': 'blocked' if any(p['level'] == BLOCK for p in found) else 'ok', 'problems': found,
            'runs': details, 'check_rules': len(rules), 'rules_to_respect': rules_note}
