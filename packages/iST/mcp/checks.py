"""Pre-run check: the contract's declarations, its known issues' checks and, when memory is
on, memory checks, for one planned run (docs/DESIGN.md, format 2.0).

Check kinds (the `check` of an issue uses contract ids; the `prevent` of a memory entry uses
native names: `key`/`keys` for config keys, `{native_key}` in templates, names in formulas).
Every kind accepts `when` (a condition) to apply only then.
  allowed_values   {param, allowed}    value must be one of `allowed`
  at_least         {param, min}        numeric value >= min
  at_most          {param, max}        numeric value <= max
  pattern          {param, pattern}    value (each item of a list) matches the regular expression
  at_most_one_set  {params}            at most one has a value (false/0 of a bool is unset)
  equals_template  {param, template}   value equals the filled template
  formula          {holds}             the formula over parameter names holds (contract.formula_holds)
An issue's check applies when an entry the issue is about would run; with no entry in `about`
(and in memory), when the parameters it tests belong to an entry that would run.
"""
from __future__ import annotations

import getpass
import glob
import itertools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

from contract import (NOT_READABLE, ContractError, Unknown, Unsupported, Values, as_list, describe_place,
                      expected_files, formula_holds, formula_names, is_unset, list_repeat, location, memory_key,
                      parameter_files, plan, read_tree, rename_formula, scalar_text, truthy, writes_now)

BLOCK, WARN = 'block', 'warn'
OUTSIDE = 'would write outside the allowed folders'      # start_run refuses this even when forced
BUSY = 'whose jobs are still queued or running'          # start_run shows this warning with its commands
CHECK_KINDS = ('allowed_values', 'at_least', 'at_most', 'pattern', 'at_most_one_set', 'equals_template', 'formula')
NUMBER = {'int': int, 'float': float}


def write_roots() -> list[Path]:
    """Folders a run may write to (IST_WRITE_ROOTS, colon-separated); none means unchecked."""
    return [Path(r).resolve() for r in os.environ.get('IST_WRITE_ROOTS', '').split(':') if r.strip()]


def is_outside(path: str, roots: list[Path]) -> bool:
    fixed = Path(re.split(r'[*?\[]', path, maxsplit=1)[0] or '/')
    target = fixed.resolve()
    return not any(target == r or r in target.parents for r in roots)


def problem(level, where, text, fix=None):
    item = {'level': level, 'where': where, 'problem': text}
    if fix:
        item['fix'] = fix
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
        for path in record.get('writes') or []:                      # an ad hoc command names its files
            files.setdefault(path, record['run_id'])
        frozen = record.get('plan')
        if not frozen:
            continue
        copies = {d: v['copy'] for d, v in record['parameter_files'].items()}
        try:
            values = Values(c, copies, record.get('values'))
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


def formula_value(kind, value):
    """A parameter value as a formula sees it: numbers, booleans and list items by the declared
    type, None when it has no value (also an empty string, whatever the type)."""
    kind = str(kind or '')
    base = kind.split('[')[0]
    if is_unset(value) or (isinstance(value, str) and not value.strip()):
        return None
    if '[' in kind:
        return [formula_value(base, item) for item in list_items(kind, value)]
    if base == 'bool':
        return truthy(value)
    if base in NUMBER:
        number = float(str(value).strip())
        return int(number) if base == 'int' and number.is_integer() else number
    if base in ('record', 'json') and isinstance(value, (dict, list)):
        return value
    return scalar_text(value)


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

def native_names(place: dict) -> set[str]:
    """How a place can be named natively: its JSONPath, the key at its end, and its keys joined
    by dots (`file_names.input_dir`); for a given place, its flag or variable name."""
    if 'given' in place:
        name = str(place.get('name') or '')
        return {name, name.lstrip('-')} - {''}
    at = str(place.get('at') or '')
    keys = re.findall(r"\.([A-Za-z_][\w-]*)|\[\s*['\"]([^'\"]+)['\"]\s*\]", at)
    names = [a or b for a, b in keys]
    out = {at} if at else set()
    if names:
        out |= {names[-1], '.'.join(n for n in names if '{' not in n)}
    return out - {''}


def native_key_to_param(c: dict, key: str) -> str | None:
    wanted = str(key).lower()
    for pid, record in c['params'].items():
        for place in as_list(record.get('set_in')):
            if isinstance(place, dict) and wanted in {n.lower() for n in native_names(place)}:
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
    if 'holds' in out:
        unknown = []

        def rename(name):
            pid = native_key_to_param(c, name)
            if pid is None:
                unknown.append(name)
            return pid or name
        try:
            out['holds'] = rename_formula(out['holds'], rename)
        except ContractError as error:
            return None, str(error)
        if unknown:
            return None, f'this contract sets none of {unknown}'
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
              'check': issue['check'],
              'entries': [str(r).removeprefix('entries/') for r in as_list(issue.get('about')) if str(r).startswith('entries/')]}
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


def run_rule(rule, c, values, entries) -> list[dict]:
    """Evaluate one rule for this run; any failure of the rule itself is a warning."""
    check, where, fix = rule.get('check') or {}, rule['where'], rule.get('remedy')
    level = BLOCK if rule.get('severity') == 'blocking' else WARN
    if rule.get('error'):
        return [problem(WARN, where, f"memory check not applied: {rule['error']}")]
    kind = check.get('kind')
    try:
        if check.get('when') is not None and values.condition(check['when'], entries[0] if entries else None) is not True:
            return []
        used = {p for e in entries for p in as_list(c['entries'][e].get('params'))}
        about = rule.get('entries')
        if about and not set(about) & set(entries):
            return []                                     # no step its issue is about would run

        def placed(pid):
            for e in entries:
                if pid in as_list(c['entries'][e].get('params')):
                    return values.get(pid, e)
            return values.get(pid)

        def value(pid):
            return placed(pid)[0]

        def fail(text):
            return [problem(level, where, text, fix)]
        param = check.get('param')
        if not about and kind in ('allowed_values', 'at_least', 'at_most', 'pattern', 'equals_template') \
                and param not in used:
            return []
        if kind == 'allowed_values':
            v = value(param)
            if not is_unset(v) and scalar_text(v) not in map(str, as_list(check['allowed'])):
                return fail(f"{param}={scalar_text(v)!r}; only {as_list(check['allowed'])} work")
        elif kind == 'at_least':
            v = value(param)
            if not is_unset(v) and float(scalar_text(v)) < float(check['min']):
                return fail(f"{param}={scalar_text(v)} is below {check['min']}")
        elif kind == 'at_most':
            v = value(param)
            if not is_unset(v) and float(scalar_text(v)) > float(check['max']):
                return fail(f"{param}={scalar_text(v)} is above {check['max']}")
        elif kind == 'pattern':
            v = value(param)
            if not is_unset(v):
                bad = [scalar_text(i) for i in list_items(c['params'][param].get('type'), v)
                       if not re.fullmatch(str(check['pattern']), scalar_text(i))]
                if bad:
                    return fail(f"{param} has {bad[:3]}, which do not match {check['pattern']}")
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
            actual = value(param)
            expected, missing = values.text(str(check['template']), entries[-1] if entries else None)
            if missing:
                return [problem(WARN, where, f'cannot fill {missing} to check {param}')]
            if scalar_text(actual) != expected:
                return fail(f"{param}={scalar_text(actual)!r} but this run produces {expected!r}")
        elif kind == 'formula':
            names = formula_names(check['holds'])
            if not about and not set(names) <= used:
                return []

            def known(name):
                v, at = placed(name)
                if at is None or at.startswith('computed'):
                    raise Unknown(name)                   # nothing sets it before the run
                return formula_value(c['params'][name].get('type'), v)
            if formula_holds(check['holds'], known) is False:
                shown = ', '.join(f'{n}={scalar_text(value(n))}' for n in names)
                return fail(f"{check['holds']} does not hold ({shown})")
        else:
            return [problem(WARN, where, f'check kind {kind!r} is not one of {list(CHECK_KINDS)}')]
    except (KeyError, ValueError, TypeError, IndexError, ZeroDivisionError, OSError, re.error, Unsupported,
            ContractError) as error:
        return [problem(WARN, where, f'check could not be evaluated: {type(error).__name__}: {error}')]
    return []


# ---------------------------------------------------------------- the run

def check_input(c, did, values, entry, repeats, base) -> tuple[str, list[dict]]:
    record = c['data'][did]
    if did in values.files:
        return 'given', []
    loc = location(record)
    if 'workflow_input' in loc:
        name = loc['workflow_input']
        for fid, tree in values.trees.items():
            if isinstance(tree, dict) and name in tree:
                path = Path(scalar_text(tree[name]))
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
                give = ', '.join(f"{n} in {'files' if n in c['data'] else 'values'}" for n in unresolved)
                return 'unresolved', [problem(BLOCK, f'data/{did}', f'cannot resolve {unresolved} in its location',
                                             f'give {give}, or set what it is made from')]
            if re.match(r'^[a-z][a-z0-9+.-]*://', path):
                return 'remote; not checked', []
            if base is not None and not Path(path).is_absolute():
                path = str(base / path)
            total += 1
            if not glob.glob(glob_of(path), recursive=True):
                missing.append(path)
    if missing:
        return f'{total - len(missing)}/{total} present', [problem(
            BLOCK, f'data/{did}', f'{len(missing)} of {total} expected input location(s) missing, e.g. {missing[:2]}')]
    return f'{total}/{total} present', []


def no_value(c, values, pid, users) -> dict:
    """A parameter that nothing sets: where it could be set, so the agent can find it."""
    record = c['params'].get(pid, {})
    places = [describe_place(p) for p in as_list(record.get('set_in')) if isinstance(p, dict)]
    if any(isinstance(p, dict) and 'given' in p for p in as_list(record.get('set_in'))):
        fix = f'supply it in values: {{"{pid}": ...}}'
    else:
        fix = f'set it at {"; ".join(places) or "its place"}, or give it in values'
    return problem(BLOCK, f'params/{pid}', f'no value for {pid} (needed by {", ".join(users[:4])})', fix)


def check_plan(c, target, files, rules, given, base, busy=({}, {})) -> tuple[list, dict]:
    values = Values(c, files, given)
    found, info, to_read = [], {}, {}
    launch, entries, unknown = plan(c, target, values)
    info['entries'] = entries
    if launch:
        info['launch'] = launch
    for step in unknown:
        found.append(problem(WARN, f'workflows/{target}', f"cannot evaluate when {step.get('when')!r} for "
                                                          f"{step['entry']}; assumed enabled"))
    if not entries:
        found.append(problem(WARN, f'workflows/{target}', 'no entry is enabled in this run; nothing would run'))
        if not launch:                            # a launcher still runs, with its own settings and checks
            return found, info
    for eid in entries:
        if c['entries'][eid].get('kind') == 'manual':
            found.append(problem(WARN, f'entries/{eid}', 'this step needs a person; the tools cannot run it',
                                 'ask the user to do it (its steps say what), then go on'))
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
            found.append(problem(BLOCK, f'params/{pid}', f'cannot evaluate: {error}'))
            continue
        if where is None:
            unreadable = [p for p in as_list(record.get('set_in'))
                          if isinstance(p, dict) and values.trees.get(p.get('file')) is NOT_READABLE]
            for place in unreadable:                  # one problem per such file, below
                to_read.setdefault(place['file'], []).append(f"{pid} (at {place.get('at')})")
            if not unreadable:
                found.append(no_value(c, values, pid, users))
            continue
        if where.startswith('computed'):
            continue
        error = type_error(record.get('type'), value)
        if error:
            found.append(problem(BLOCK, f'params/{pid}', f'{pid}={scalar_text(value)!r} is {error}'))
        allowed = list(map(str, as_list(record.get('choices'))))
        outside = [scalar_text(v) for v in list_items(record.get('type'), value) if scalar_text(v) not in allowed]
        if allowed and not is_unset(value) and outside:
            found.append(problem(BLOCK, f'params/{pid}', f"{pid}={scalar_text(value)!r}: {', '.join(outside)} not in "
                                                         f"{record['choices']}"))
    for did, names in to_read.items():
        found.append(problem(BLOCK, f'data/{did}', f'no values for {len(names)} parameters set in {did}, a file the '
                                                   f'tools do not read', f'read them there and give them in values: '
                                                                         f'{", ".join(names)}'))
    for pid, text in values.differences.items():
        found.append(problem(WARN, f'params/{pid}', text, 'the given value is used; check which one is meant'))
    # repeats
    repeats = {}
    for name in (c['pipeline'].get('repeats') or {}):
        try:
            repeats[name] = list_repeat(c, name, values, base)
        except Unsupported as error:
            info.setdefault('not_listed', []).append(str(error))
        except (subprocess.SubprocessError, OSError, ContractError) as error:
            found.append(problem(WARN, 'pipeline.repeats', f'listing {name} failed: {error}'))
    info['repeats'] = {k: len(v) for k, v in repeats.items()}
    for name, items in repeats.items():
        if not items and any(name in as_list(c['entries'][e].get('per')) for e in entries):
            found.append(problem(BLOCK, f'pipeline.repeats.{name}', f'no {name} found', 'check the input location'))
    # inputs: read by an entry that would run and not written by an earlier one
    written, checked = set(), {}
    for eid in launch + entries:
        entry = c['entries'][eid]
        for did in as_list(entry.get('reads')):
            condition = (entry.get('reads_when') or {}).get(did)
            if did in written or did in checked or values.condition(condition, eid) is False:
                continue
            checked[did], problems = check_input(c, did, values, eid, repeats, base)
            found += problems
        written.update(writes_now(c, eid, values))
    info['inputs'] = checked
    # outputs that already exist would be overwritten or reused
    for eid in entries:
        present = total = 0
        for _, path, _ in expected_files(c, eid, values, repeats, base):
            if path:
                total += 1
                present += bool(glob.glob(glob_of(path), recursive=True))
        if present:
            found.append(problem(WARN, f'entries/{eid}', f'{present} of {total} outputs already exist; this run would '
                                                         f'overwrite or reuse them'))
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
                                 'wait until those jobs leave the queue, or cancel them first, or write this run elsewhere'))
    if (roots := write_roots()):
        for eid in entries:
            paths = [p for _, p, _ in expected_files(c, eid, values, repeats, base) if p]
            for pattern in as_list(c['entries'][eid].get('log')):
                text, lost = values.text(str(pattern).replace('*', '0'), eid)
                paths += [] if lost else [text if Path(text).is_absolute() or base is None else str(base / text)]
            away = sorted({p for p in paths if not re.match(r'^[a-z][a-z0-9+.-]*://', p) and is_outside(p, roots)})
            if away:
                found.append(problem(BLOCK, f'entries/{eid}', f"{OUTSIDE}: {', '.join(away[:3])}"
                                     f"{f' and {len(away) - 3} more' if len(away) > 3 else ''}",
                                     f'point its outputs into {roots[0]}'))
    for rule in rules:
        found += run_rule(rule, c, values, launch + entries)
    return found, info


def merge(problems: list[dict]) -> list[dict]:
    """Report identical problems once."""
    merged = {}
    for p in problems:
        merged.setdefault((p['level'], p['where'], p['problem'], p.get('fix')), p)
    return sorted(merged.values(), key=lambda p: p['level'] != BLOCK)


def check_run(c, target, files, pipeline_dir=None, memory=None, given=None) -> dict:
    rules = check_rules(c, Path(memory) if memory else None)
    base = Path(pipeline_dir).resolve() if pipeline_dir else None

    def refused(where, text):
        return {'verdict': 'blocked', 'problems': [problem(BLOCK, where, text)], 'run': {},
                'check_rules': len(rules), 'rules_to_respect': []}
    for did, path in files.items():
        if did not in c['data']:
            return refused(f'data/{did}', f'{did!r} is not a data id; parameter files are {parameter_files(c)}')
        try:
            read_tree(Path(path), str(c['data'][did].get('format', '')))
        except ContractError as error:
            return refused(f'data/{did}', str(error))
    found = source_revision(c, pipeline_dir)
    try:
        problems, info = check_plan(c, target, files, rules, given or {}, base, busy_outputs(c))
    except ContractError as error:
        problems, info = [problem(BLOCK, 'run', str(error))], {}
    found = merge(found + problems)
    rules_note = [f"rules/{r}: {str(rec.get('statement', '')).strip()[:200]}" for r, rec in c['rules'].items()]
    unread = [d for d, p in files.items() if read_tree(Path(p), str(c['data'][d].get('format', ''))) is NOT_READABLE]
    out = {'verdict': 'blocked' if any(p['level'] == BLOCK for p in found) else 'ok', 'problems': found,
           'run': info, 'check_rules': len(rules), 'rules_to_respect': rules_note}
    if unread:
        out['not_read'] = [f'{d}: not a format the tools read; give the values set in it' for d in unread]
    return out
