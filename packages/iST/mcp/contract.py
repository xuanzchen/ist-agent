"""Read a contract (docs/DESIGN.md, format 2.0) and resolve it against one run.

Nothing here knows a particular pipeline. Parameter files in a readable format (JSON, YAML,
TOML, INI, CSV, TSV, dotenv) are read into a tree by their standard reader, and a place points
into it with JSONPath (RFC 9535), whose `{param}` placeholders are filled from given values. A
parameter's value is the one given for this run, else the first place in its `set_in` that has
one, else its default; a value an entry computes while it runs is unknown before the run.
Values the tools cannot read are given by the agent. In INI, CSV, TSV and dotenv files, which
have no null, an empty value means not set; in JSON, YAML and TOML, null does.
"""
from __future__ import annotations

import ast
import configparser
import csv
import glob
import itertools
import json
import operator
import re
import shlex
import subprocess
import tomllib
from pathlib import Path

import jsonpath
import yaml

FORMAT = '2.0'
KINDS = ('entries', 'data', 'params', 'workflows', 'rules', 'issues')
READABLE = ('json', 'yaml', 'toml', 'ini', 'csv', 'tsv', 'dotenv')
TEXT_ONLY = ('ini', 'csv', 'tsv', 'dotenv')    # formats without null: an empty value is how they leave a key unset
SUFFIXES = {'.json': 'json', '.yaml': 'yaml', '.yml': 'yaml', '.cwl': 'yaml', '.toml': 'toml', '.ini': 'ini',
            '.cfg': 'ini', '.csv': 'csv', '.tsv': 'tsv', '.env': 'dotenv'}
PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')
UNSET = ('null', 'none')
NOT_READABLE = object()          # a parameter file the tools do not read: its values are given


CITATION = re.compile(r'(?:(.+?):)?(\d+)(?:-(\d+))?')


def citations(text) -> list[tuple[str, int | None, int | None]]:
    """Split `a.py:10-12,40; b.sh:7` (commas or semicolons) into (path, first, last). A range
    without a path belongs to the path before it; a part that is not a range is a bare path (first
    and last None)."""
    out, path = [], None
    for part in [p.strip() for p in re.split(r'[,;]', str(text or '')) if p.strip()]:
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
    """Data ids that parameters are set in."""
    ids = {place.get('file') for p in c['params'].values() for place in as_list(p.get('set_in'))
           if isinstance(place, dict) and place.get('file')}
    return sorted(i for i in ids if i)


def readable_format(declared: str, path: Path) -> str | None:
    """The readable format of a parameter file: named in the data record's `format`, else by
    its suffix; None when the tools do not read it."""
    hint = str(declared or '').lower()
    for name in READABLE:
        if re.search(rf'\b{name}\b', hint):
            return name
    if re.search(r'[a-z]', hint) and not any(n in hint for n in ('yml', 'cfg')):
        return None                      # the record names another format (a Nextflow config, a script)
    return SUFFIXES.get(Path(path).suffix.lower())


def read_ini(path: Path) -> dict:
    """Sections → keys, the DEFAULT values in every section, interpolation applied, as Python's
    configparser reads an INI file; key case kept."""
    parser = configparser.ConfigParser(interpolation=configparser.BasicInterpolation(), inline_comment_prefixes=(';',))
    parser.optionxform = str
    if not parser.read(path, encoding='utf-8'):
        raise ContractError(f'cannot read {path}')

    def items(section):
        out = {}
        for key in (parser.options(section) if section != parser.default_section else parser.defaults()):
            try:
                out[key] = parser.get(section, key)
            except configparser.InterpolationError:
                out[key] = parser.get(section, key, raw=True)
        return out
    return {parser.default_section: items(parser.default_section), **{s: items(s) for s in parser.sections()}}


def read_dotenv(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.removeprefix('export ').split('=', 1)
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        out[key.strip()] = value
    return out


def read_tree(path: Path, declared: str = ''):
    """A parameter file as a tree (maps, lists, values); NOT_READABLE for formats the tools do
    not read; ContractError when the file is missing or cannot be parsed."""
    path = Path(path)
    if not path.is_file():
        raise ContractError(f'parameter file {path} does not exist')
    kind = readable_format(declared, path)
    if kind is None:
        return NOT_READABLE
    try:
        if kind == 'ini':
            return read_ini(path)
        text = path.read_text()
        if kind == 'json':
            return json.loads(text)
        if kind == 'toml':
            return tomllib.loads(text)
        if kind in ('csv', 'tsv'):
            return [dict(row) for row in csv.DictReader(text.splitlines(), delimiter=',' if kind == 'csv' else '\t')]
        if kind == 'dotenv':
            return read_dotenv(text)
        return yaml.safe_load(text)
    except (configparser.Error, ValueError, yaml.YAMLError, UnicodeDecodeError, tomllib.TOMLDecodeError,
            csv.Error) as error:
        raise ContractError(f'cannot parse {path} as {kind}: {str(error).splitlines()[0]}') from error


def find(tree, at: str) -> list:
    """The values at a JSONPath in a tree."""
    try:
        return jsonpath.findall(at, tree)
    except jsonpath.JSONPathError as error:
        raise ContractError(f'invalid JSONPath {at!r}: {error}') from error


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


# ---------------------------------------------------------------- formulas (check kind `formula`)

FUNCTIONS = {'len': len, 'lower': lambda text: str(text).lower()}
ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
              ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
           ast.Gt: operator.gt, ast.GtE: operator.ge,
           ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
ORDERED = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)


class Unknown(Exception):
    """A value a formula needs is not known before the run."""


def dotted(node) -> str | None:
    """`a` or `a.b` for a name or a chain of attributes on one (native keys may hold dots)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (base := dotted(node.value)):
        return f'{base}.{node.attr}'
    return None


def formula_nodes(node, text: str) -> list[tuple[ast.expr, str]]:
    """The names in a formula as (node, name). ContractError on anything a formula may not use:
    it holds names, numbers, strings, None/True/False, lists, x[i], + - * / // %, comparisons,
    in, and/or/not, len() and lower()."""
    if (name := dotted(node)) is not None:
        return [(node, name)]
    if isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, (bool, int, float, str))):
        return []
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
        children = node.args
    elif isinstance(node, ast.Subscript):
        children = [node.value, node.slice]
    elif isinstance(node, ast.BoolOp):
        children = node.values
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub, ast.UAdd)):
        children = [node.operand]
    elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC:
        children = [node.left, node.right]
    elif isinstance(node, ast.Compare) and all(type(op) in COMPARE for op in node.ops):
        children = [node.left, *node.comparators]
    elif isinstance(node, (ast.List, ast.Tuple)):
        children = node.elts
    else:
        raise ContractError(f'formula {text!r} uses {ast.get_source_segment(text, node) or type(node).__name__!r}, '
                            'which a formula may not')
    return [found for child in children for found in formula_nodes(child, text)]


def parse_formula(expr) -> tuple[str, ast.expr, list[tuple[ast.expr, str]]]:
    """(the formula on one line, its parsed body, its names)."""
    text = ' '.join(str(expr or '').split())
    try:
        body = ast.parse(text, mode='eval').body
    except SyntaxError as error:
        raise ContractError(f'formula {text!r} is not an expression ({error.msg})') from None
    return text, body, formula_nodes(body, text)


def formula_names(expr) -> list[str]:
    return list(dict.fromkeys(name for _, name in parse_formula(expr)[2]))


def rename_formula(expr, rename) -> str:
    """The formula with every name replaced by rename(name)."""
    text, _, found = parse_formula(expr)
    raw = text.encode()                           # ast offsets count UTF-8 bytes
    for node, name in sorted(found, key=lambda f: f[0].col_offset, reverse=True):
        raw = raw[:node.col_offset] + rename(name).encode() + raw[node.end_col_offset:]
    return raw.decode()


def formula_holds(expr, value_of) -> bool | None:
    """Whether the formula holds; None when a value it needs is unknown. value_of(name) returns
    the value (None when the parameter has none) or raises Unknown. Ordering, arithmetic, `in` a
    list, len() and lower() of a parameter with no value are unknown, so the check does not apply."""
    def need(value):
        if value is None:
            raise Unknown
        return value

    def value(node):
        if (name := dotted(node)) is not None:
            return value_of(name)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [value(e) for e in node.elts]
        if isinstance(node, ast.Call):
            return FUNCTIONS[node.func.id](*[need(value(a)) for a in node.args])
        if isinstance(node, ast.Subscript):
            return need(value(node.value))[need(value(node.slice))]
        if isinstance(node, ast.BoolOp):          # unknown only when the known parts do not decide it
            decides, unknown = isinstance(node.op, ast.Or), False
            for part in node.values:
                try:
                    if bool(value(part)) == decides:
                        return decides
                except Unknown:
                    unknown = True
            if unknown:
                raise Unknown
            return not decides
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                return not value(node.operand)
            operand = need(value(node.operand))
            return -operand if isinstance(node.op, ast.USub) else +operand
        if isinstance(node, ast.BinOp):
            return ARITHMETIC[type(node.op)](need(value(node.left)), need(value(node.right)))
        left = value(node.left)                    # ast.Compare
        for op, comparator in zip(node.ops, node.comparators):
            right = value(comparator)
            if isinstance(op, ORDERED):
                need(left), need(right)
            elif isinstance(op, (ast.In, ast.NotIn)):
                need(right)
            if not COMPARE[type(op)](left, right):
                return False
            left = right
        return True

    try:
        return bool(value(parse_formula(expr)[1]))
    except Unknown:
        return None


def shell_escape(value: str, context: str) -> str:
    if context == "'":
        return value.replace("'", "'\\''")
    if context == '"':
        return re.sub(r'([\\"$`])', r'\\\1', value)
    return shlex.quote(value)


def describe_place(place: dict) -> str:
    if 'file' in place:
        return f"{place['file']} at {place.get('at')}"
    if 'given' in place:
        return f"{place['given']} {place.get('name')}"
    if 'computed_by' in place:
        return f"computed by {place['computed_by']}"
    return str(place)


def place_applies(place: dict, entry: str | None) -> bool:
    """A place limited by `for` applies only to those entries (and to no lookup without one)."""
    limited = [str(e).removeprefix('entries/') for e in as_list(place.get('for'))]
    return not limited or (entry is not None and entry in limited)


class Values:
    """Parameter values of one run: given values, the parameter files and the defaults."""

    def __init__(self, c: dict, files: dict[str, str], given: dict | None = None):
        self.c, self.given = c, dict(given or {})
        self.files = {d: Path(p).resolve() for d, p in files.items()}
        formats = {d: str((c['data'].get(d) or {}).get('format', '')) for d in self.files}
        self.trees = {d: read_tree(p, formats[d]) for d, p in self.files.items()}
        self.text_only = {d for d, p in self.files.items() if readable_format(formats[d], p) in TEXT_ONLY}
        self.differences: dict[str, str] = {}       # given values that differ from what a file says

    def _fill(self, at: str, entry: str | None, depth: int) -> str | None:
        """The JSONPath with its placeholders filled, or None when one has no value."""
        out = at
        for name in dict.fromkeys(PLACEHOLDER.findall(at)):
            value = self.given.get(name)
            if value is None and name in self.c['params'] and depth < 4:
                value, _ = self.get(name, entry, depth + 1)
            if value is None:
                return None
            out = out.replace('{' + name + '}', scalar_text(value))
        return out

    def from_files(self, pid: str, entry: str | None = None, depth: int = 0):
        """(value, where) from the first readable place that has the key; (None, where) for a
        key set to null; None when no readable place has it."""
        unset = None
        for place in as_list((self.c['params'].get(pid) or {}).get('set_in')):
            if not isinstance(place, dict) or 'file' not in place or not place_applies(place, entry):
                continue
            tree = self.trees.get(place['file'])
            if tree is None or tree is NOT_READABLE:
                continue
            at = self._fill(str(place.get('at') or ''), entry, depth)
            if at is None:
                continue
            matches = find(tree, at)
            if not matches:
                continue
            value, where = (matches[0] if len(matches) == 1 else matches), f"{place['file']}:{at}"
            if value == '' and place['file'] in self.text_only:
                value = None                              # a key left empty in INI, CSV or dotenv is not set
            if not is_unset(value):
                return value, where
            unset = unset or (None, where)
        return unset

    def get(self, pid: str, entry: str | None = None, depth: int = 0):
        """Return (value, where). `where` is '<data id>:<path>', 'given', 'default',
        'computed by entries/x', or None when nothing sets it. A key set to null/none counts as
        set (where is its place) with value None."""
        record = self.c['params'].get(pid)
        if record is None:
            raise KeyError(pid)
        read = self.from_files(pid, entry, depth)
        if pid in self.given:
            if read and read[0] is not None and scalar_text(read[0]) != scalar_text(self.given[pid]):
                self.differences[pid] = (f'{pid} is given as {scalar_text(self.given[pid])!r}, but {read[1]} '
                                         f'has {scalar_text(read[0])!r}')
            return self.given[pid], 'given'
        if read:
            return read
        computed = next((p['computed_by'] for p in as_list(record.get('set_in'))
                         if isinstance(p, dict) and 'computed_by' in p), None)
        if computed:
            return None, f'computed by {computed}'
        if 'default' in record:
            return record['default'], 'default'
        return None, None

    def unreadable_places(self, pid: str) -> list[str]:
        """Places of a parameter in files the tools do not read (their values must be given)."""
        return [describe_place(p) for p in as_list((self.c['params'].get(pid) or {}).get('set_in'))
                if isinstance(p, dict) and 'file' in p and self.trees.get(p['file']) is NOT_READABLE]

    def text(self, template: str, entry: str | None = None, instance: dict | None = None,
             chosen: dict | None = None, shell: bool = False) -> tuple[str, list[str]]:
        """Fill {name} placeholders; return the text and the names left unresolved. With
        shell=True every filled value is quoted for the quoting context it sits in."""
        missing: list[str] = []

        def value_of(name: str):
            if instance and name in instance:
                return str(instance[name])
            if chosen and name in chosen:
                return str(chosen[name])
            if name in self.files:
                return str(self.files[name])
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
        Returns None when not evaluable: an unknown parameter, one that nothing sets (it may be
        set in a file the tools do not read), or a value known only at run time."""
        if expression in (None, ''):
            return True
        results = []
        for part in re.split(r'\s+and\s+', str(expression).strip()):
            match = re.fullmatch(r'\s*([A-Za-z_]\w*)\s*(?:(==|!=)\s*(\S+))?\s*', part)
            if not match or match.group(1) not in self.c['params']:
                return None
            pid = match.group(1)
            value, where = self.get(pid, entry)
            if where is None or where.startswith('computed'):
                return None                       # nothing sets it (yet): unknown, not false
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
    """The items of a repeat: given in values, else by its `listed_by` (a range, a place in a
    parameter file, a file pattern or a command); a sentence means the agent lists them."""
    if name in values.given:
        return [scalar_text(v) for v in as_list(values.given[name])]
    spec = ((c['pipeline'].get('repeats') or {}).get(name) or {}).get('listed_by')
    if isinstance(spec, dict) and 'range' in spec:
        low, high = spec['range']
        return [str(i) for i in range(int(low), int(high) + 1)]
    if isinstance(spec, dict) and 'file' in spec:
        tree = values.trees.get(spec['file'])
        at = values._fill(str(spec.get('at') or ''), None, 0)
        if tree is None or tree is NOT_READABLE or at is None:
            raise Unsupported(f'cannot list {name}: {spec["file"]} is not given or not readable, or {spec.get("at")} '
                              'is not filled; give the list in values')
        return list(dict.fromkeys(scalar_text(v) for v in find(tree, at)))
    if isinstance(spec, dict) and 'files' in spec:
        pattern, missing = values.text(str(spec['files']))
        if missing:
            raise Unsupported(f'cannot list {name}: unresolved {missing}')
        if cwd is not None and not Path(pattern).is_absolute():
            pattern = str(cwd / pattern)
        paths = sorted(glob.glob(pattern, recursive=True))
        how = spec.get('names', 'basename')
        return [p if how == 'path' else Path(p).stem if how == 'stem' else Path(p).name for p in paths]
    if isinstance(spec, dict) and 'command' in spec:
        command, missing = values.text(str(spec['command']), shell=True)
        if missing:
            raise Unsupported(f'cannot list {name}: unresolved {missing}')
        result = subprocess.run(['bash', '-c', command], capture_output=True, text=True, timeout=60, cwd=cwd)
        names = [line for line in result.stdout.splitlines() if line.strip()]
        if spec.get('names') == 'basename':
            names = [Path(n).name for n in names]
        return names
    raise Unsupported(f'repeat {name!r} is listed by a sentence; give its items in values as {name}: [...]')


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
