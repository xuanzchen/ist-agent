#!/usr/bin/env python3
"""Run pre-submission gates for a native pipeline from its contract plus its memory.

Prototype for the processing role. Deliberately contains NO pipeline-specific knowledge:
every gate is described by a `gate:` record in the pipeline's memory file, and the core
contract supplies only source-declared facts such as parameter derivation tables.

Consequence, and the point of the design: run this without a memory file and no gate exists,
so a configuration that is known to be broken passes unchallenged. That is the causal
memory effect the ablation is meant to measure.

Usage:
  preflight.py --contract C.yaml [--memory M.yaml] --config native.ini [--data-root DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contract as K                                                   # noqa: E402
from contract import (config_units, derivations, load_config,          # noqa: E402
                      native_keys, num2str, resolve, resolve_text)

BLOCK, WARN, PASS, SKIP, UNIMPL = 'BLOCK', 'WARN', 'PASS', 'SKIP', 'UNIMPLEMENTED'














# --- gates -----------------------------------------------------------------
# Each takes (gate, ctx) and returns (status, detail). `ctx` is contract.Ctx, so adding a
# mechanism to the shared layer does not change any gate signature.

def gate_config_unit_count(gate, ctx):
    units = ctx.units
    limit, noun = gate.get('max', 1), gate.get('noun', 'config unit')
    if len(units) <= limit:
        return PASS, f'{len(units)} {noun}'
    return BLOCK, (f'{len(units)} {noun}s in one config: {", ".join(units)}; '
                   f'at most {limit} is safe here.')


def gate_unique_value(gate, ctx):
    """No two config units may resolve `expression` to the same string."""
    expression, label = gate['expression'], gate.get('label', 'value')
    seen, collisions = {}, []
    for unit in ctx.units:
        text, unresolved = ctx.resolve_text(unit, expression)
        if unresolved:
            return WARN, f'{unit}: cannot resolve {label}; unresolved {unresolved}'
        if text in seen:
            collisions.append(f'{seen[text]} and {unit} -> {text}')
        seen[text] = unit
    if collisions:
        return BLOCK, f'config units share one {label}: ' + '; '.join(collisions)
    return PASS, f'{len(seen)} distinct {label}(s)'


def gate_param_allowed_values(gate, ctx):
    param, allowed = gate['param'], gate['allowed']
    offenders = []
    for unit in ctx.units:
        value, error = ctx.resolve(unit, param)
        if error:
            continue
        if value not in allowed:
            offenders.append(f'{unit}: {param}={value!r}')
    if offenders:
        return BLOCK, f'allowed {allowed}; found ' + '; '.join(offenders)
    return PASS, f'{param} within the effective allowed set {allowed}'


def gate_derived_filename_match(gate, ctx):
    """A configured filename must equal the one this run's other settings produce."""
    param, template = gate['param'], gate['template']
    problems = []
    for unit in ctx.units:
        actual, error = ctx.resolve(unit, param)
        if error:
            continue
        expected, unresolved = ctx.resolve_text(unit, template)
        if unresolved:
            problems.append(f'{unit}: cannot derive the expected name; unresolved {unresolved}')
        elif actual != expected:
            problems.append(f'{unit}: {param}={actual!r} but this run produces {expected!r}')
    if problems:
        return BLOCK, '; '.join(problems)
    return PASS, f'{param} matches the filename this run produces'


def gate_scope_canonical(gate, ctx):
    """The instances of a declared scope must have unique, canonical identities."""
    import re
    if ctx.data_root is None and gate.get('needs') == 'input_data':
        return SKIP, 'needs --data-root to enumerate this scope'
    problems, report = [], {}
    for unit in ctx.units:
        try:
            names = ctx.scope(unit, gate['scope'])
        except K.Unsupported as error:
            return SKIP, str(error)
        report[unit] = len(names)
        pattern = gate.get('name_pattern')
        if pattern:
            bad = [n for n in names if not re.fullmatch(pattern, n)]
            if bad:
                problems.append(f'{unit}: names outside {pattern}: {bad[:5]}')
            numbers = [int(m.group(1)) for n in names
                       if (m := re.search(gate.get('numeric_from', r'(\d+)'), n))]
            dupes = sorted({n for n in numbers if numbers.count(n) > 1})
            if dupes:
                problems.append(f'{unit}: duplicate numeric identities {dupes[:5]}')
        if 'count_param' in gate:
            declared, error = ctx.resolve(unit, gate['count_param'])
            if error is None and int(declared) != len(names):
                problems.append(f'{unit}: {gate["count_param"]}={declared} but found {len(names)}')
    if problems:
        return BLOCK, '; '.join(problems)
    return PASS, f"scope {gate['scope']} canonical: " + json.dumps(report)


def gate_artifact_dimension(gate, ctx):
    """An input artifact's measured dimension must not exceed a declared parameter."""
    if ctx.data_root is None and gate.get('needs') == 'input_data':
        return SKIP, 'needs --data-root to read the input files'
    art = ctx.artifact(gate['artifact'])
    if art is None:
        return WARN, f"artifact {gate['artifact']!r} is not declared in the contract"
    if 'TIFF' not in (art.get('format') or '').upper():
        return SKIP, f"no reader for artifact format {art.get('format')!r}"
    try:
        import tifffile
    except ImportError:
        return SKIP, 'needs tifffile in the active environment'
    offenders, checked = [], 0
    for unit in ctx.units:
        pattern, _ = ctx.artifact_pattern(unit, art)
        if pattern is None:
            return WARN, f"artifact {gate['artifact']!r} has no path"
        for key in ctx.scope_keys:
            pattern = pattern.replace('{' + key + '}', '*')
        limit, error = ctx.resolve(unit, gate['max_param'])
        if error:
            return WARN, error
        for path in sorted(Path('/').glob(pattern.lstrip('/')))[:gate.get('sample_limit', 8)]:
            checked += 1
            planes = len(tifffile.TiffFile(path).pages)
            if planes > int(limit):
                offenders.append(f'{path.name}: {planes} planes > {gate["max_param"]} {limit}')
    if offenders:
        return BLOCK, '; '.join(offenders[:5])
    return (PASS, f'{checked} file(s) within {gate["max_param"]}') if checked else (SKIP, 'no files found')


def gate_mutually_exclusive_params(gate, ctx):
    """At most one of a declared group of parameters may be set."""
    group = gate['params']
    for unit in ctx.units:
        present = []
        for param in group:
            value, error = ctx.resolve(unit, param)
            if error is None and value is not None and str(value).strip().lower() not in ('', 'null', 'none'):
                present.append(param)
        if len(present) > 1:
            return BLOCK, f'{unit}: {present} are mutually exclusive but all are set'
    return PASS, f'at most one of {group} is set'


def gate_shadowed_parameters(gate, ctx):
    """A declared override source must not silently shadow keys set directly in the config."""
    source = gate['override']
    for unit in ctx.units:
        path, error = ctx.resolve(unit, source)
        if error or not path:
            return PASS, f'{source} is not in use, so nothing is shadowed'
        candidate = Path(path)
        if not candidate.is_file():
            return SKIP, f'{source} = {path!r} is not readable from here'
        try:
            override = json.loads(candidate.read_text())
        except (ValueError, OSError) as failure:
            return WARN, f'cannot read {source}: {failure}'
        if not isinstance(override, dict):
            return WARN, f'{source} does not hold a mapping'
        direct = {k for k, v in ctx.values(unit).items() if not isinstance(v, dict)}
        shadowed = sorted(set(override) & direct - {source})
        if shadowed:
            return BLOCK, (f'{unit}: {len(shadowed)} key(s) set both directly and in {source}, '
                           f'where {source} wins: {shadowed[:8]}')
    return PASS, f'no key is set both directly and in {source}'


def gate_selection_fallthrough(gate, ctx):
    """When a step input is a first-available selection, say which alternative a run will use.

    A guarded step that is switched off produces nothing, and the selection falls through to
    an earlier artifact. The run then succeeds on the wrong input rather than failing.

    Some fall-throughs are the normal path for a pipeline, so memory may declare a `baseline`
    of step -> artifact normally consumed. Only departures from that baseline are reported: a
    check that fires on the ordinary path teaches people to ignore it.
    """
    baseline = gate.get('baseline') or {}
    producers = ctx.producers()
    steps = ctx.steps_by_id()
    notes, problems, unknown = [], [], []
    for unit in ctx.units:
        for step in ctx.contract.get('steps') or []:
            if ctx.step_enabled(unit, step) is False:
                continue
            for port in step.get('in') or []:
                if not isinstance(port, dict) or port.get('select') != 'first_available':
                    continue
                chain = port['from']
                chosen = None
                for aid in chain:
                    owners = producers.get(aid) or []
                    if not owners:                      # an external input is always available
                        chosen = (aid, 'external input')
                        break
                    states = [ctx.step_enabled(unit, steps[o]) for o in owners if o in steps]
                    if True in states:
                        chosen = (aid, f"produced by {', '.join(owners)}")
                        break
                    if None in states:
                        unknown.append(f'{step["id"]}: cannot tell whether {owners} run')
                        chosen = (aid, 'undeterminable')
                        break
                if chosen is None:
                    problems.append(f'{step["id"]}: no alternative of {chain} is available')
                    continue
                    continue
                declared = baseline.get(step['id'], [])
                declared = declared if isinstance(declared, list) else [declared]
                # a step may hold several selections; a baseline entry applies only to the
                # chain it actually names
                relevant = [a for a in declared if a in chain]
                expected_set = set(relevant) if relevant else {chain[0]}
                if chosen[0] not in expected_set:
                    notes.append(f'{step["id"]} will consume {chosen[0]} ({chosen[1]}), '
                                 f'not the expected {" or ".join(sorted(expected_set))}')
    if problems:
        return BLOCK, '; '.join(problems)
    if unknown:
        return WARN, '; '.join(sorted(set(unknown))[:4])
    if notes:
        status = BLOCK if gate.get('require_preferred') else WARN
        return status, '; '.join(notes)
    return PASS, 'every selection resolves to its preferred alternative'


GATES = {
    'config_unit_count': gate_config_unit_count,
    'unique_value': gate_unique_value,
    'param_allowed_values': gate_param_allowed_values,
    'derived_filename_match': gate_derived_filename_match,
    'scope_canonical': gate_scope_canonical,
    'artifact_dimension': gate_artifact_dimension,
    'mutually_exclusive_params': gate_mutually_exclusive_params,
    'shadowed_parameters': gate_shadowed_parameters,
    'selection_fallthrough': gate_selection_fallthrough,
}


def run(contract_path, memory_path, config_path, data_root):
    ctx = K.Ctx.open(contract_path, config_path, data_root)
    memory = K.load_contract(memory_path) if memory_path else {}

    results, advisories = [], []
    for caution in memory.get('cautions') or []:
        if 'gate' not in caution:
            advisories.append({'id': caution['id'], 'severity': caution.get('severity'),
                               'what': ' '.join((caution.get('what') or '').split())[:200]})
            continue
        gate = caution['gate']
        handler = GATES.get(gate['kind'])
        if handler is None:
            status, detail = UNIMPL, f"no handler for gate kind {gate['kind']!r}"
        else:
            try:
                status, detail = handler(gate, ctx)
            except K.Unsupported as error:
                status, detail = UNIMPL, str(error)
        results.append({'id': caution['id'], 'gate': gate['kind'],
                        'severity': caution.get('severity'), 'status': status,
                        'detail': detail, 'remedy': caution.get('remedy')})

    return {
        'pipeline': ctx.contract.get('pipeline', {}).get('name'),
        'config': str(config_path),
        'memory': str(memory_path) if memory_path else None,
        'source_revision': (memory.get('source_revision')
                            or ctx.contract.get('pipeline', {}).get('source', {}).get('revision')),
        'config_units': list(ctx.units),
        'gates': results,
        'advisories': advisories,
        'blocked': [r['id'] for r in results if r['status'] == BLOCK],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--contract', required=True)
    p.add_argument('--memory')
    p.add_argument('--config', required=True)
    p.add_argument('--data-root')
    p.add_argument('--json', action='store_true')
    args = p.parse_args()

    report = run(args.contract, args.memory, args.config, args.data_root)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"preflight {report['pipeline']}  config={Path(report['config']).name}  "
              f"memory={'none' if not report['memory'] else Path(report['memory']).name}")
        print(f"  source revision {report['source_revision']}")
        print(f"  {len(report['config_units'])} config unit(s): {', '.join(report['config_units'])}")
        if not report['gates']:
            print('  no gates: without memory there is nothing to check')
        for r in report['gates']:
            print(f"  [{r['status']:13s}] {r['id']:26s} {r['detail']}")
            if r['status'] == BLOCK and r['remedy']:
                print(f"                  remedy: {r['remedy']}")
        for a in report['advisories']:
            print(f"  [ADVISORY     ] {a['id']:26s} {a['what']}")
        print(f"  => {'BLOCKED: ' + ', '.join(report['blocked']) if report['blocked'] else 'no blocking gate failed'}")
    return 1 if report['blocked'] else 0


if __name__ == '__main__':
    sys.exit(main())
