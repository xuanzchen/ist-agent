"""Read a contract (docs/DESIGN.md format) and resolve it against a run's parameter files.

Nothing here knows a particular pipeline. Parameter values come from the files named in
`params/*.set_in`, read with standard readers (INI, YAML, JSON); a data record with
`sections` says which INI sections are separate runs.
"""
from __future__ import annotations

import configparser
import fnmatch
import itertools
import json
import re
import subprocess
from pathlib import Path

import yaml

KINDS = ('entries', 'data', 'params', 'workflows', 'rules', 'issues')
PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')
NULLS = ('', 'none', 'null')
MISSING = object()       # key absent from a parameter file (an explicit null is a value)


class Unsupported(Exception):
    """The contract describes something these tools cannot evaluate."""


def load(contracts: Path, pipeline: str) -> dict:
    folder = contracts / pipeline
    if not (folder / 'pipeline.yaml').is_file():
        known = sorted(p.parent.name for p in contracts.glob('*/pipeline.yaml'))
        raise ValueError(f'unknown pipeline {pipeline!r}; available: {known}')
    c = {'pipeline': yaml.safe_load((folder / 'pipeline.yaml').read_text())}
    for kind in KINDS:
        c[kind] = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((folder / kind).glob('*.yaml'))}
    return c


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def file_patterns(record: dict) -> list[str]:
    location = record.get('location') or {}
    return as_list(location.get('file')) if isinstance(location, dict) else []


def read_parameter_file(path: Path):
    if path.suffix.lower() in ('.ini', '.cfg', '.conf'):
        parser = configparser.ConfigParser(interpolation=configparser.BasicInterpolation(),
                                           inline_comment_prefixes=(';',))
        parser.read(path, encoding='utf-8')
        return parser
    if path.suffix.lower() == '.json':
        return json.loads(path.read_text()) or {}
    return yaml.safe_load(path.read_text()) or {}


def is_null(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in NULLS)


class Values:
    """Parameter values of one run unit (one INI section, or the whole file)."""

    def __init__(self, c: dict, files: dict[str, str], unit: str | None = None):
        self.c, self.unit = c, unit
        self.files = {d: Path(p).resolve() for d, p in files.items()}
        self.parsed = {d: read_parameter_file(p) for d, p in self.files.items()}

    @staticmethod
    def units(c: dict, files: dict[str, str]) -> list[str | None]:
        """Runs described by the given files: matching INI sections, else one unit."""
        for did, path in files.items():
            pattern = (c['data'].get(did) or {}).get('sections')
            if pattern:
                parsed = read_parameter_file(Path(path))
                if isinstance(parsed, configparser.ConfigParser):
                    return [s for s in parsed.sections() if fnmatch.fnmatch(s, pattern.split()[0])]
        return [None]

    def _from_file(self, did: str, key: str):
        parsed = self.parsed.get(did)
        if parsed is None:
            return MISSING
        if isinstance(parsed, configparser.ConfigParser):
            section = self.unit if self.unit and parsed.has_section(self.unit) else parsed.default_section
            try:
                return parsed.get(section, key) if parsed.has_option(section, key) else MISSING
            except configparser.Error as error:
                raise ValueError(f'{did}: cannot read {key}: {error}') from error
        return parsed.get(key, MISSING) if isinstance(parsed, dict) else MISSING

    def get(self, pid: str, entry: str | None = None):
        """Return (value, where): where is a file/key, 'derived', 'default' or None."""
        record = self.c['params'].get(pid)
        if record is None:
            raise KeyError(pid)
        explicit = None
        for place in as_list(record.get('set_in')):
            if 'computed_by' in place:
                return None, f"computed by {place['computed_by']}"
            if 'derived' in place:
                return self._derived(pid, place['derived'], entry), 'derived'
            keys = place.get('keys')
            key = keys.get(entry) if isinstance(keys, dict) else place.get('key')
            if key is None:
                continue
            value = self._from_file(place.get('file'), key)
            if value is MISSING:
                continue
            if not is_null(value):
                return value, f"{place.get('file')}:{key}"
            explicit = explicit or (value, f"{place.get('file')}:{key}")
        if explicit:
            return explicit
        if 'default' in record:
            return record['default'], 'default'
        return None, None

    def _derived(self, pid: str, rule_ref: str, entry):
        rule = self.c['rules'][rule_ref.split('/', 1)[1]]
        table = rule.get('table') or {}
        if pid not in table.get('columns', []):
            raise Unsupported(f'{rule_ref} does not define {pid}')
        key_value, _ = self.get(table['key'], entry)
        row = (table.get('rows') or {}).get(str(key_value))
        return None if row is None else row[table['columns'].index(pid)]

    def text(self, template: str, entry: str | None = None, instance: dict | None = None,
             chosen: dict | None = None) -> tuple[str, list[str]]:
        """Fill {name} placeholders; return the text and the names left unresolved."""
        missing: list[str] = []
        paths = self.c['pipeline'].get('paths') or {}

        def fill(match, depth=0):
            name = match.group(1)
            if instance and name in instance:
                return str(instance[name])
            if chosen and name in chosen:
                return str(chosen[name])
            if name in self.files:
                return str(self.files[name])
            if name in paths and depth < 8:
                return PLACEHOLDER.sub(lambda m: fill(m, depth + 1), paths[name])
            if name in self.c['params']:
                try:
                    value, _ = self.get(name, entry)
                except (Unsupported, KeyError, ValueError):
                    value = None
                if not is_null(value):
                    return str(value)
            missing.append(name)
            return match.group(0)
        return PLACEHOLDER.sub(fill, template), missing

    def condition(self, expression, entry: str | None = None):
        """Evaluate `param`, `param == value`, `param != value`, joined by `and`; None if not
        evaluable. A bare parameter means true for a bool, and "has a value" otherwise."""
        if expression in (None, ''):
            return True
        results = []
        for part in re.split(r'\s+and\s+', str(expression).strip()):
            match = re.fullmatch(r'\s*([A-Za-z_]\w*)\s*(?:(==|!=)\s*(\S+))?\s*', part)
            if not match or match.group(1) not in self.c['params']:
                return None
            value, _ = self.get(match.group(1), entry)
            if match.group(2) is None:
                is_bool = str(self.c['params'][match.group(1)].get('type')) == 'bool'
                results.append(truthy(value) if is_bool else not is_null(value))
                continue
            equal = str(value).strip().lower() == match.group(3).strip('"\'').lower()
            results.append(equal if match.group(2) == '==' else not equal)
        return all(results)


def truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def list_repeat(c: dict, name: str, values: Values, cwd: Path | None = None) -> list[str]:
    spec = ((c['pipeline'].get('repeats') or {}).get(name) or {}).get('listed_by')
    if isinstance(spec, dict) and 'range' in spec:
        low, high = spec['range']
        return [str(i) for i in range(int(low), int(high) + 1)]
    if isinstance(spec, dict) and 'command' in spec:
        command, missing = values.text(spec['command'])
        if missing:
            raise Unsupported(f'cannot list {name}: unresolved {missing}')
        result = subprocess.run(['bash', '-c', command], capture_output=True, text=True, timeout=60, cwd=cwd)
        names = [line for line in result.stdout.splitlines() if line.strip()]
        if spec.get('names') == 'basename':
            names = [Path(n).name for n in names]
        return names
    raise Unsupported(f'repeat {name!r} has no executable listed_by')


def plan(c: dict, target: str, values: Values) -> tuple[list[str], list[dict]]:
    """Entries a target runs, in order, and steps whose `when` could not be evaluated."""
    if target in c['workflows']:
        enabled, unknown = [], []
        for step in c['workflows'][target].get('steps') or []:
            state = values.condition(step.get('when'))
            if state is None:
                unknown.append(step)
            if state is not False:
                enabled.append(step['entry'])
        return enabled, unknown
    if target in c['entries']:
        return [target], []
    raise ValueError(f'{target!r} is neither a workflow nor an entry')


def expected_files(c: dict, entry: str, values: Values, repeats: dict[str, list[str]], unit=None):
    """Yield (data id, path or None, reason) for every file an entry should write."""
    for did in c['entries'][entry].get('writes') or []:
        record = c['data'][did]
        if record.get('written_when') is not None and values.condition(record['written_when'], entry) is False:
            continue
        patterns = file_patterns(record)
        if not patterns:
            yield did, None, 'not a file; cannot be checked on disk'
            continue
        per = as_list(record.get('per'))
        lists = [repeats.get(r) for r in per]
        if any(l is None for l in lists):
            yield did, None, f'repeat {per} not listed'
            continue
        for combo in itertools.product(*lists):
            instance = dict(zip(per, combo))
            for pattern in patterns:
                path, missing = values.text(pattern, entry, instance)
                yield did, (None if missing else path), (f'unresolved {missing}' if missing else '')


def to_json(value):
    return json.loads(json.dumps(value, default=str))
