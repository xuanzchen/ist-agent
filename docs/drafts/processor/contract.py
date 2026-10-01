#!/usr/bin/env python3
"""Generic interpretation of a v4 pipeline contract.

This is the only layer that reads a contract, and it contains no knowledge of any specific
pipeline. Everything it needs it takes from declarations in the contract:

  pipeline.config_format   how to read the native configuration
  pipeline.config_units    how that configuration partitions into independent runs
  params[].native          which native key a contract parameter is bound to
  params[].derives/table   which facts a single switch sets at once
  paths                    reusable path templates
  scopes[].enumerate       how many instances of a scoped artifact exist, and how to list them
  artifacts[].scope        which scope keys an artifact is multiplied over

Mechanisms (`config_units.kind`, `enumerate.kind`) are implemented here per execution
paradigm. An undeclared or unimplemented mechanism raises rather than silently degrading.
"""
from __future__ import annotations

import configparser
import re
from pathlib import Path

import yaml


class Unsupported(Exception):
    """A contract declared a mechanism this adapter does not implement."""


class _Partial(dict):
    def __missing__(self, key):
        return '{' + key + '}'


def load_contract(path):
    return yaml.safe_load(Path(path).read_text())


# --- native configuration --------------------------------------------------

def invocation(contract):
    return contract.get('invocation') or {}


def load_config(contract, path):
    """Read the native configuration in the format the contract declares."""
    fmt = ((invocation(contract).get('config') or {}).get('format')) or 'ini'
    if fmt == 'ini':
        parser = configparser.ConfigParser(
            interpolation=configparser.BasicInterpolation(),
            inline_comment_prefixes=(';',),
        )
        with Path(path).open(encoding='utf-8') as handle:
            parser.read_file(handle)
        return parser
    if fmt in ('yaml', 'json'):
        return _MappingConfig(yaml.safe_load(Path(path).read_text()) or {})
    raise Unsupported(f'config_format {fmt!r}')


class _MappingConfig:
    """A flat mapping presented with the subset of the ConfigParser interface used here."""

    default_section = 'DEFAULT'

    def __init__(self, data):
        self._data = data

    def sections(self):
        return []

    def has_option(self, _unit, key):
        return key in self._data

    def get(self, _unit, key, fallback=None):
        """Return scalars as text. A nested record is NOT flattened into a string: callers
        must see that this adapter cannot address it, rather than receive a repr."""
        if key not in self._data:
            return fallback
        value = self._data[key]
        if isinstance(value, (dict, list)):
            raise Unsupported(
                f'configuration key {key!r} holds a nested {type(value).__name__}; this adapter '
                'addresses scalars only. Declare a scalar binding in the contract or extend '
                'the adapter with a path-addressing mechanism.')
        return str(value)

    def options(self, _unit):
        return list(self._data)

    def getint(self, unit, key):
        return int(self.get(unit, key))


def config_units(contract, parser):
    """The configuration's own partition into independent runs."""
    spec = (invocation(contract).get('config') or {}).get('units') or {'kind': 'whole_file'}
    kind = spec.get('kind')
    if kind == 'section_prefix':
        return tuple(sorted(n for n in parser.sections() if n.startswith(spec['prefix'])))
    if kind == 'whole_file':
        return (parser.default_section,)
    raise Unsupported(f'config_units kind {kind!r}')


def effective_values(parser, unit):
    """Every configuration value, for run identity. Values this adapter cannot address are
    kept as a typed marker so the digest stays stable and the limitation stays visible."""
    out = {}
    for key in sorted(parser.options(unit)):
        try:
            out[key] = parser.get(unit, key)
        except Unsupported:
            out[key] = {'_unaddressable': True}
    return out


# --- parameters ------------------------------------------------------------

def native_keys(contract):
    """Contract parameter id -> the native configuration key it is bound to."""
    out = {}

    def collect(params):
        for name, spec in (params or {}).items():
            if isinstance(spec, dict) and isinstance(spec.get('native'), str):
                out[name] = spec['native']

    collect(contract.get('params'))
    return out


def derivations(contract):
    """Derived fact -> (switch parameter, column index, table), from `derives` + `table`."""
    out = {}
    for name, spec in (contract.get('params') or {}).items():
        if isinstance(spec, dict) and 'derives' in spec and 'table' in spec:
            for index, target in enumerate(spec['derives']):
                out[target] = (name, index, spec['table'])
    return out


def num2str(value):
    """MATLAB num2str for the numeric cases these filenames use."""
    try:
        return f'{float(value):g}'
    except (TypeError, ValueError):
        return str(value)


def resolve(parser, unit, token, derived, natives=None):
    """One placeholder's effective value: a bound parameter, a native key, or a derivation."""
    key = (natives or {}).get(token, token)
    if parser.has_option(unit, key):
        try:
            return parser.get(unit, key), None
        except Unsupported as error:
            return None, str(error)
    if token in derived:
        switch, index, table = derived[token]
        switch_key = (natives or {}).get(switch, switch)
        if not parser.has_option(unit, switch_key):
            return None, f'{token} needs {switch_key}, which this unit does not set'
        value = parser.get(unit, switch_key)
        if value not in table:
            return None, f'{switch} = {value!r} is not a row of its derivation table'
        return str(table[value][index]), None
    return None, (f'{token} resolves to native key {key!r}, which is neither set in this unit '
                  'nor a source-declared derivation')


def resolve_text(text, parser, unit, derived, natives):
    """Substitute every placeholder in `text`; return (text, unresolved tokens)."""
    unresolved = []
    for token in re.findall(r'\{([^}]+)\}', text):
        value, error = resolve(parser, unit, token, derived, natives)
        if error:
            unresolved.append(token)
            continue
        text = text.replace('{' + token + '}', num2str(value) if token.endswith('threshold') else value)
    return text, unresolved


# --- paths, scopes and artifacts -------------------------------------------

def resolve_paths(contract, values, natives):
    """Expand `paths` templates against each other and the run's parameter values."""
    scalar = {k: v for k, v in values.items() if isinstance(v, str)}
    bound = {pid: scalar[key] for pid, key in natives.items() if key in scalar}
    merged = {**scalar, **bound}
    out = dict(contract.get('paths') or {})
    for _ in range(len(out) + 1):
        for name, template in list(out.items()):
            out[name] = template.format_map(_Partial({**merged, **out}))
    return out


def enumerate_scope(contract, key, parser, unit, paths, derived, natives):
    """List the instances of one scope unit, using the mechanism the contract declares."""
    spec = ((contract.get('scopes') or {}).get(key) or {}).get('enumerate')
    if not spec:
        raise Unsupported(f'scope {key!r} declares no `enumerate`')
    kind = spec.get('kind')
    if kind == 'integer_range':
        start = int(spec.get('from', 0))
        if 'count' in spec:
            count = int(spec['count'])
        else:
            value, error = resolve(parser, unit, spec['count_param'], derived, natives)
            if error:
                raise Unsupported(f'scope {key!r}: {error}')
            count = int(value)
        return [str(i) for i in range(start, start + count)]
    if kind == 'directory_listing':
        under = spec['under'].format_map(_Partial(paths))
        under, unresolved = resolve_text(under, parser, unit, derived, natives)
        if unresolved:
            raise Unsupported(f'scope {key!r}: cannot resolve {unresolved} in `under`')
        root = Path(under)
        if not root.is_dir():
            return []
        names = [p.name for p in root.glob(spec.get('match', '*')) if p.is_dir()]
        return sorted(names, key=_version_key) if spec.get('sort') == 'version' else sorted(names)
    raise Unsupported(f'enumerate kind {kind!r} for scope {key!r}')


def _version_key(name):
    return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', name)]


def artifact_pattern(artifact, paths, parser, unit, derived, natives, scope_keys):
    """One artifact's path with parameters resolved and scope placeholders left in place."""
    template = artifact.get('path')
    if not template:
        return None, []
    text = template.format_map(_Partial(paths))
    held = {'{' + k + '}': '\x00' + k + '\x00' for k in scope_keys}
    for token, guard in held.items():
        text = text.replace(token, guard)
    text, unresolved = resolve_text(text, parser, unit, derived, natives)
    for token, guard in held.items():
        text = text.replace(guard, token)
    return text, unresolved


def expand_scope(pattern, artifact_scope, instances):
    """Cross-product one pattern over the scope units the artifact is multiplied over."""
    rows = [({}, pattern)]
    for key in artifact_scope or []:
        rows = [({**bound, key: value}, text.replace('{' + key + '}', value))
                for bound, text in rows for value in instances[key]]
    return rows


def producers(contract):
    """Artifact id -> the step ids that declare it as an output."""
    out = {}
    for step in contract.get('steps') or []:
        for aid in step.get('out') or []:
            if isinstance(aid, str):
                out.setdefault(aid, []).append(step['id'])
    return out


def param_defaults(contract):
    """Parameter id -> the default the contract declares, for predicates on unset inputs."""
    out = {}

    def collect(params):
        for name, spec in (params or {}).items():
            if isinstance(spec, dict) and 'default' in spec:
                out[name] = spec['default']

    collect(contract.get('params'))
    return out


BOOLS = {'true': True, 'false': False, '1': True, '0': False, 'yes': True, 'no': False,
         'null': None, 'none': None, '': None}


def _same(actual, expected):
    """Compare a configuration value against a declared literal, tolerating text booleans."""
    if isinstance(expected, bool):
        if isinstance(actual, bool):
            return actual == expected
        return BOOLS.get(str(actual).strip().lower()) == expected
    if expected is None:
        return actual is None or str(actual).strip().lower() in ('', 'null', 'none')
    return str(actual) == str(expected)


def evaluate(predicate, lookup):
    """Evaluate a declared predicate. Returns True, False, or None when a value is unknown.

    Forms: {param, equals} | {param, is_set} | {all_of: [...]} | {any_of: [...]}
    Unknown is propagated rather than coerced, so a caller can say so instead of guessing.
    """
    if 'all_of' in predicate:
        results = [evaluate(p, lookup) for p in predicate['all_of']]
        if False in results:
            return False
        return None if None in results else True
    if 'any_of' in predicate:
        results = [evaluate(p, lookup) for p in predicate['any_of']]
        if True in results:
            return True
        return None if None in results else False
    value, known = lookup(predicate['param'])
    if 'is_set' in predicate:
        if not known:
            return None
        present = value is not None and str(value).strip().lower() not in ('', 'null', 'none')
        return present == bool(predicate['is_set'])
    if not known:
        return None
    return _same(value, predicate['equals'])


def stage_outputs(contract, stage):
    """Artifact ids produced by one invocation unit, in declaration order.

    `stage` names a group of steps where the source groups them, and a single step id where
    each step is its own invocation. Both are accepted so a caller need not know which shape
    a pipeline has.
    """
    ids = []
    for step in contract.get('steps') or []:
        if step.get('stage', step['id']) == stage:
            for a in step.get('out') or []:
                if isinstance(a, str) and a not in ids:
                    ids.append(a)
    return ids


# --- run context -----------------------------------------------------------

class Ctx:
    """Everything needed to talk about one run of one config unit.

    Gates and ledger commands take this instead of five positional arguments, so adding a
    mechanism does not change every call site.
    """

    def __init__(self, contract, parser, data_root=None):
        self.contract = contract
        self.parser = parser
        self.data_root = data_root
        self.natives = native_keys(contract)
        self.derived = derivations(contract)
        self._paths = {}

    @classmethod
    def open(cls, contract_path, config_path, data_root=None):
        contract = load_contract(contract_path)
        return cls(contract, load_config(contract, config_path), data_root)

    @property
    def units(self):
        return config_units(self.contract, self.parser)

    @property
    def scope_keys(self):
        return list(self.contract.get('scopes') or {})

    def values(self, unit):
        return effective_values(self.parser, unit)

    def paths(self, unit):
        if unit not in self._paths:
            self._paths[unit] = resolve_paths(self.contract, self.values(unit), self.natives)
        return self._paths[unit]

    def resolve(self, unit, token):
        return resolve(self.parser, unit, token, self.derived, self.natives)

    def resolve_text(self, unit, text):
        return resolve_text(text, self.parser, unit, self.derived, self.natives)

    def scope(self, unit, key):
        return enumerate_scope(self.contract, key, self.parser, unit,
                               self.paths(unit), self.derived, self.natives)

    def defaults(self):
        if not hasattr(self, '_defaults'):
            self._defaults = param_defaults(self.contract)
        return self._defaults

    def lookup(self, unit):
        """A predicate lookup: the native value if set, else the contract's declared default."""
        def get(param):
            value, error = self.resolve(unit, param)
            if error is None:
                return value, True
            declared = self.defaults()
            if param in declared:
                return declared[param], True
            return None, False
        return get

    def step_enabled(self, unit, step):
        """True / False / None (undeterminable) for one step's declared `enabled_by`."""
        predicate = step.get('enabled_by')
        if not predicate:
            return True
        return evaluate(predicate, self.lookup(unit))

    def producers(self):
        if not hasattr(self, '_producers'):
            self._producers = producers(self.contract)
        return self._producers

    def steps_by_id(self):
        if not hasattr(self, '_steps'):
            self._steps = {s['id']: s for s in (self.contract.get('steps') or [])}
        return self._steps

    def artifact(self, aid):
        return (self.contract.get('artifacts') or {}).get(aid)

    def artifact_pattern(self, unit, artifact):
        return artifact_pattern(artifact, self.paths(unit), self.parser, unit,
                                self.derived, self.natives, self.scope_keys)
