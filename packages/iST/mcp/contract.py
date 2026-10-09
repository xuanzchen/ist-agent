"""Read a contract (docs/DESIGN.md, format 1.1) and resolve it against one run.

Nothing here knows a particular pipeline. A parameter's value comes from the first place in
its `set_in` that has one: a parameter-file key (INI, YAML or JSON, read with standard
readers), a value given for this run, a rule-table column, or a value an entry computes while
it runs (unknown before the run). A data record with `sections` says which INI sections of a
parameter file are separate runs.
"""
from __future__ import annotations

import configparser
import fnmatch
import itertools
import json
import re
import shlex
import subprocess
from pathlib import Path

import yaml

FORMAT = '1.1'
KINDS = ('entries', 'data', 'params', 'workflows', 'rules', 'issues')
PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')
UNSET = ('null', 'none')
MISSING = object()               # key absent from a parameter file


CITATION = re.compile(r'(?:(.+?):)?(\d+)(?:-(\d+))?')


def citations(text) -> list[tuple[str, int | None, int | None]]:
    """Split `a.py:10-12,40, b.sh:7` into (path, first, last). A range without a path belongs
    to the path before it; a part that is not a range is a bare path (first and last None)."""
    out, path = [], None
    for part in [p.strip() for p in str(text or '').split(',') if p.strip()]:
        match = CITATION.fullmatch(part)
        if match and (match.group(1) or path):
            path = match.group(1) or path
            out.append((path, int(match.group(2)), int(match.group(3) or match.group(2))))
        else:
            out.append((part, None, None))
    return out


class Unsupported(Exception):
    """The contract describes something these tools cannot evaluate."""


class ContractError(ValueError):
    """The contract, or the files given for a run, cannot be used as they are."""


def load(contracts: Path, pipeline: str) -> dict:
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', pipeline or ''):
        raise ContractError(f'invalid pipeline name {pipeline!r}')
    folder = contracts / pipeline
    if not (folder / 'pipeline.yaml').is_file():
        known = sorted(p.parent.name for p in contracts.glob('*/pipeline.yaml'))
        raise ContractError(f'unknown pipeline {pipeline!r}; available: {known}')
    c = {'pipeline': yaml.safe_load((folder / 'pipeline.yaml').read_text()) or {}, 'folder': pipeline}
    for kind in KINDS:
        c[kind] = {p.stem: yaml.safe_load(p.read_text()) or {} for p in sorted((folder / kind).glob('*.yaml'))}
    return c


def memory_key(c: dict) -> str:
    """Memory is kept per pipeline, not per contract folder or revision."""
    return str(c['pipeline'].get('id') or c.get('folder'))


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def location(record: dict) -> dict:
    loc = record.get('location')
    return loc if isinstance(loc, dict) else {}


def file_patterns(record: dict) -> list[str]:
    """Path patterns where a data record can be found on disk (its file or published copy)."""
    loc = location(record)
    return [str(p) for p in as_list(loc.get('file')) + as_list(loc.get('published'))]


def parameter_files(c: dict) -> list[str]:
    """Data ids that parameters are read from."""
    ids = {place.get('file') for p in c['params'].values() for place in as_list(p.get('set_in'))
           if isinstance(place, dict) and place.get('file')}
    return sorted(i for i in ids if i)


def read_parameter_file(path: Path, fmt: str = ''):
    """Parse a parameter file; raise ContractError if it is missing or unreadable."""
    path = Path(path)
    if not path.is_file():
        raise ContractError(f'parameter file {path} does not exist')
    hint = (fmt or '').lower()
    try:
        if path.suffix.lower() in ('.ini', '.cfg', '.conf') or 'ini' in hint.split():
            parser = configparser.ConfigParser(interpolation=configparser.BasicInterpolation(),
                                               inline_comment_prefixes=(';',))
            if not parser.read(path, encoding='utf-8'):
                raise ContractError(f'cannot read {path}')
            return parser
        if path.suffix.lower() == '.json' or hint.startswith('json'):
            return json.loads(path.read_text())
        return yaml.safe_load(path.read_text())
    except (configparser.Error, ValueError, yaml.YAMLError, UnicodeDecodeError) as error:
        raise ContractError(f'cannot parse {path}: {str(error).splitlines()[0]}') from error


def key_value(parsed, key: str):
    """The value at `key` in a parsed JSON or YAML file: the key itself, else a dotted path
    into nested maps (`fov_positioning.x_locs`); MISSING when absent."""
    if not isinstance(parsed, dict):
        return MISSING
    if key in parsed:
        return parsed[key]
    node = parsed
    for part in str(key).split('.'):
        if not isinstance(node, dict) or part not in node:
            return MISSING
        node = node[part]
    return node


def is_unset(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in UNSET)


def truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def scalar_text(value) -> str:
    """How a value appears when written into a path or a command."""
    if isinstance(value, dict):                      # CWL File/Directory objects
        for key in ('path', 'location'):
            if key in value:
                return str(value[key])
        return json.dumps(value)
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, list):
        return ','.join(scalar_text(v) for v in value)
    return str(value)


def shell_escape(value: str, context: str) -> str:
    if context == "'":
        return value.replace("'", "'\\''")
    if context == '"':
        return re.sub(r'([\\"$`])', r'\\\1', value)
    return shlex.quote(value)


class Values:
    """Parameter values of one run unit (one INI section, or the whole parameter file)."""

    def __init__(self, c: dict, files: dict[str, str], unit: str | None = None, given: dict | None = None):
        self.c, self.unit, self.given = c, unit, dict(given or {})
        self.files = {d: Path(p).resolve() for d, p in files.items()}
        self.parsed = {d: read_parameter_file(p, str((c['data'].get(d) or {}).get('format', '')))
                       for d, p in self.files.items()}

    @staticmethod
    def units(c: dict, files: dict[str, str]) -> list[str | None]:
        """Runs described by the given files: the matching INI sections, else one unit."""
        for did, path in files.items():
            pattern = str((c['data'].get(did) or {}).get('sections') or '').split()
            if not pattern:
                continue
            parsed = read_parameter_file(Path(path), str((c['data'].get(did) or {}).get('format', '')))
            if not isinstance(parsed, configparser.ConfigParser):
                raise ContractError(f'data/{did} declares sections but {path} is not an INI file')
            units = [s for s in parsed.sections() if fnmatch.fnmatch(s.lower(), pattern[0].lower())]
            if not units:
                raise ContractError(f'{path} has no section matching {pattern[0]!r} (sections: {parsed.sections()})')
            return units
        return [None]

    def _from_file(self, did: str, key: str):
        parsed = self.parsed.get(did)
        if parsed is None:
            return MISSING
        if isinstance(parsed, configparser.ConfigParser):
            section = self.unit if self.unit and parsed.has_section(self.unit) else parsed.default_section
            if not parsed.has_option(section, key):
                return MISSING
            try:
                return parsed.get(section, key)
            except configparser.Error as error:
                raise ContractError(f'data/{did}: cannot read {key}: {error}') from error
        return key_value(parsed, key)

    def get(self, pid: str, entry: str | None = None):
        """Return (value, where). `where` is 'file:key', 'given', 'derived', 'default',
        'computed by entries/x', or None when nothing sets it. A key set to null/none
        counts as set (where is its file:key) with value None."""
        record = self.c['params'].get(pid)
        if record is None:
            raise KeyError(pid)
        explicit, computed = None, None
        for place in as_list(record.get('set_in')):
            if not isinstance(place, dict):
                continue
            if 'computed_by' in place or 'given' in place:
                if pid in self.given:
                    return self.given[pid], 'given'
                if 'computed_by' in place:
                    computed = computed or f"computed by {place['computed_by']}"
                continue
            if 'derived' in place:
                return self._derived(pid, str(place['derived']), entry), 'derived'
            keys = place.get('keys')
            key = keys.get(entry) if isinstance(keys, dict) and entry else place.get('key')
            if key is None and isinstance(keys, dict) and not entry:
                continue
            if key is None:
                continue
            value = self._from_file(place.get('file'), key)
            if value is MISSING:
                continue
            if not is_unset(value):
                return value, f"{place.get('file')}:{key}"
            explicit = explicit or (None, f"{place.get('file')}:{key}")
        if pid in self.given:
            return self.given[pid], 'given'
        if explicit:
            return explicit
        if computed:
            return None, computed
        if 'default' in record:
            return record['default'], 'default'
        return None, None

    def _derived(self, pid: str, rule_ref: str, entry):
        rule = self.c['rules'].get(rule_ref.split('/', 1)[-1])
        table = (rule or {}).get('table') or {}
        if pid not in as_list(table.get('columns')):
            raise Unsupported(f'{rule_ref} has no table column {pid}')
        key_value, _ = self.get(table['key'], entry)
        row = (table.get('rows') or {}).get(str(key_value))
        return None if row is None else row[table['columns'].index(pid)]

    def text(self, template: str, entry: str | None = None, instance: dict | None = None,
             chosen: dict | None = None, shell: bool = False) -> tuple[str, list[str]]:
        """Fill {name} placeholders; return the text and the names left unresolved. With
        shell=True every filled value is quoted for the quoting context it sits in."""
        missing: list[str] = []
        paths = self.c['pipeline'].get('paths') or {}

        def value_of(name: str, depth: int = 0):
            if instance and name in instance:
                return str(instance[name])
            if chosen and name in chosen:
                return str(chosen[name])
            if name in self.files:
                return str(self.files[name])
            if name in paths and depth < 8:
                inner, lost = self.text(str(paths[name]), entry, instance, chosen)
                missing.extend(lost)
                return inner if not lost else None
            if name in self.c['params']:
                try:
                    value, _ = self.get(name, entry)
                except (Unsupported, KeyError, ContractError):
                    value = None
                if value is not None:
                    return scalar_text(value)
            return None

        out, quote, i = [], None, 0
        while i < len(template):
            ch = template[i]
            match = PLACEHOLDER.match(template, i)
            if match:
                value = value_of(match.group(1))
                alone = (i == 0 or template[i - 1].isspace()) and \
                    (match.end() == len(template) or template[match.end()].isspace())
                if value is None:
                    missing.append(match.group(1))
                    out.append(match.group(0))
                elif shell and value == '' and quote is None and alone:
                    pass                      # an empty value standing alone is no argument, as in a shell
                else:
                    out.append(shell_escape(value, quote or '') if shell else value)
                i = match.end()
                continue
            if shell and ch in ('"', "'") and (quote in (None, ch)) and not (i and template[i - 1] == '\\' and quote != "'"):
                quote = None if quote == ch else ch
            out.append(ch)
            i += 1
        return ''.join(out), list(dict.fromkeys(missing))

    def condition(self, expression, entry: str | None = None):
        """Evaluate `param`, `param == value`, `param != value`, joined by `and`.
        Returns None when not evaluable (unknown parameter, or a value known only at run time)."""
        if expression in (None, ''):
            return True
        results = []
        for part in re.split(r'\s+and\s+', str(expression).strip()):
            match = re.fullmatch(r'\s*([A-Za-z_]\w*)\s*(?:(==|!=)\s*(\S+))?\s*', part)
            if not match or match.group(1) not in self.c['params']:
                return None
            pid = match.group(1)
            value, where = self.get(pid, entry)
            if where is not None and where.startswith('computed'):
                return None
            is_bool = str(self.c['params'][pid].get('type')) == 'bool'
            if match.group(2) is None:
                results.append(truthy(value) if is_bool else not is_unset(value))
                continue
            literal = match.group(3).strip('"\'')
            if is_bool:
                equal = truthy(value) == truthy(literal) if not is_unset(value) else False
            else:
                equal = (not is_unset(value)) and scalar_text(value).strip().lower() == literal.lower()
            results.append(equal if match.group(2) == '==' else not equal)
        return all(results)


def list_repeat(c: dict, name: str, values: Values, cwd: Path | None = None) -> list[str]:
    spec = ((c['pipeline'].get('repeats') or {}).get(name) or {}).get('listed_by')
    if isinstance(spec, dict) and 'range' in spec:
        low, high = spec['range']
        return [str(i) for i in range(int(low), int(high) + 1)]
    if isinstance(spec, dict) and 'command' in spec:
        command, missing = values.text(str(spec['command']), shell=True)
        if missing:
            raise Unsupported(f'cannot list {name}: unresolved {missing}')
        result = subprocess.run(['bash', '-c', command], capture_output=True, text=True, timeout=60, cwd=cwd)
        names = [line for line in result.stdout.splitlines() if line.strip()]
        if spec.get('names') == 'basename':
            names = [Path(n).name for n in names]
        return names
    raise Unsupported(f'repeat {name!r} has no executable listed_by')


def plan(c: dict, target: str, values: Values) -> tuple[list[str], list[str], list[dict]]:
    """(launch entries, entries that would run in order, steps whose `when` was not evaluable)."""
    if target in c['workflows']:
        workflow = c['workflows'][target]
        enabled, unknown = [], []
        for step in as_list(workflow.get('steps')):
            state = values.condition(step.get('when'))
            if state is None:
                unknown.append(step)
            if state is not False:
                enabled.append(step['entry'])
        return [e for e in as_list(workflow.get('launch')) if e in c['entries']], enabled, unknown
    if target in c['entries']:
        return [], [target], []
    raise ContractError(f'{target!r} is neither a workflow nor an entry; workflows: {sorted(c["workflows"])}')


def writes_now(c: dict, entry: str, values: Values) -> list[str]:
    """Data an entry writes under these values (its `written_when` not false)."""
    out = []
    for did in as_list(c['entries'][entry].get('writes')):
        cond = (c['data'].get(did) or {}).get('written_when')
        if cond is None or values.condition(cond, entry) is not False:
            out.append(did)
    return out


def expected_files(c: dict, entry: str, values: Values, repeats: dict[str, list[str]], base: Path | None = None):
    """Yield (data id, path or None, reason) for every file an entry should write.
    Relative patterns are resolved against `base` (the pipeline checkout)."""
    for did in writes_now(c, entry, values):
        record = c['data'][did]
        patterns = file_patterns(record)
        if not patterns:
            yield did, None, 'not on disk (object or engine-managed without a published location)'
            continue
        per = as_list(record.get('per'))
        lists = [repeats.get(r) for r in per]
        if any(lst is None for lst in lists):
            yield did, None, f'repeat {per} not listed'
            continue
        for combo in itertools.product(*lists):
            instance = dict(zip(per, combo))
            for pattern in patterns:
                path, missing = values.text(pattern, entry, instance)
                if not missing and base is not None and not Path(path).is_absolute():
                    path = str(base / path)
                yield did, (None if missing else path), (f'unresolved {missing}' if missing else '')


def to_json(value):
    return json.loads(json.dumps(value, default=str))
