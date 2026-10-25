"""Convert a format 1.1 contract to 2.0 in place (docs/DESIGN.md); the rules are mechanical.

    python convert_1_1.py CONTRACT_DIR

- `{file, key}` becomes `{file, at}` (JSONPath): in an INI file whose data record declared
  `sections` (each section a run), `$['{job_section}'].<key>`, with a new parameter
  `job_section` that names the section of the run being checked; in another INI file a key
  `section.key` becomes `$.section.key`; in JSON or YAML a dotted key becomes the same path.
- `{file, keys: {entry: key}}` becomes one place per entry, with `for: [entries/<entry>]`.
- `{derived: rules/<id>}` becomes `{computed_by: entries/<the rule's entry>}`; the rule keeps
  its table in words, and the agent gives the value when it needs it.
- `sections`, `paths` and rule tables are removed; entry kind `workflow-file` becomes
  `workflow`; checks of kinds that 2.0 dropped are removed from their issues, which stay.
Prints what it changed. Notes (configuration, restart, environment) are written afterwards.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

DROPPED_CHECKS = ('max_sections', 'distinct_across_sections', 'repeat_names', 'tiff_planes_at_most',
                  'not_in_both_files')
SECTION_PARAM = 'job_section'


def step(name: str) -> str:
    return f'.{name}' if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) else f"['{name}']"


def path_of(key: str, fmt: str, sectioned: bool) -> str:
    if sectioned:
        return f"$['{{{SECTION_PARAM}}}']" + step(key)
    parts = str(key).split('.') if ('ini' in fmt or '.' in str(key)) else [str(key)]
    return '$' + ''.join(step(p) for p in parts)


def dump(path: Path, record: dict):
    path.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100))


def main():
    folder = Path(sys.argv[1])
    load = lambda p: yaml.safe_load(p.read_text()) or {}       # noqa: E731
    pipeline = load(folder / 'pipeline.yaml')
    data = {p.stem: load(p) for p in (folder / 'data').glob('*.yaml')}
    rules = {p.stem: load(p) for p in (folder / 'rules').glob('*.yaml')}
    changes = []
    sectioned = {d for d, r in data.items() if r.get('sections')}
    for did in sectioned:
        changes.append(f"data/{did}: sections {data[did].pop('sections')!r} removed; places use {{{SECTION_PARAM}}}")
        dump(folder / 'data' / f'{did}.yaml', data[did])
    for path in sorted((folder / 'params').glob('*.yaml')):
        record, places, changed = load(path), [], False
        for place in record.get('set_in') if isinstance(record.get('set_in'), list) else [record.get('set_in')]:
            if isinstance(place, dict) and 'file' in place and ('key' in place or 'keys' in place):
                fmt = str(data.get(place['file'], {}).get('format', '')).lower()
                on = place['file'] in sectioned
                if isinstance(place.get('keys'), dict):
                    places += [{'file': place['file'], 'at': path_of(k, fmt, on), 'for': [f'entries/{e}']}
                               for e, k in place['keys'].items()]
                else:
                    places.append({'file': place['file'], 'at': path_of(place['key'], fmt, on)})
                changed = True
            elif isinstance(place, dict) and 'derived' in place:
                rule = rules.get(str(place['derived']).removeprefix('rules/'), {})
                entry = next((r for r in rule.get('applies_to', []) if str(r).startswith('entries/')), None)
                places.append({'computed_by': entry} if entry else {'given': 'argument', 'name': record['id']})
                changed = True
            else:
                places.append(place)
        if changed:
            record['set_in'] = places if len(places) > 1 else places[0]
            dump(path, record)
            changes.append(f'params/{path.stem}: places rewritten')
    if sectioned and not (folder / 'params' / f'{SECTION_PARAM}.yaml').exists():
        dump(folder / 'params' / f'{SECTION_PARAM}.yaml', {
            'id': SECTION_PARAM, 'meaning': 'the INI section that holds the run being checked or started', 'type': 'str',
            'set_in': {'given': 'argument', 'name': SECTION_PARAM},
            'note': 'chosen by whoever checks one run; the pipeline itself runs every such section of the file'})
        changes.append(f'params/{SECTION_PARAM}: added')
    for rid, rule in rules.items():
        table = rule.pop('table', None)
        if table:
            rows = '; '.join(f'{k} gives {", ".join(map(str, v))}' for k, v in (table.get('rows') or {}).items())
            text = f"{str(rule.get('statement', '')).rstrip('.')}: {table.get('key')} → {', '.join(table.get('columns', []))}: {rows}."
            rule['statement'] = text[:400]
            dump(folder / 'rules' / f'{rid}.yaml', rule)
            changes.append(f'rules/{rid}: table written into the statement')
    for path in sorted((folder / 'entries').glob('*.yaml')):
        record = load(path)
        if record.get('kind') == 'workflow-file':
            record['kind'] = 'workflow'
            dump(path, record)
            changes.append(f'entries/{path.stem}: kind workflow')
    for path in sorted((folder / 'issues').glob('*.yaml')):
        record = load(path)
        if isinstance(record.get('check'), dict) and record['check'].get('kind') in DROPPED_CHECKS:
            changes.append(f"issues/{path.stem}: check {record.pop('check')['kind']} removed (the issue stays in words)")
            dump(path, record)
    if pipeline.pop('paths', None) is not None:
        changes.append('pipeline.yaml: paths removed')
    pipeline['format'] = '2.0'
    dump(folder / 'pipeline.yaml', pipeline)
    print('\n'.join(changes))
    print(f'{len(changes)} changes')


if __name__ == '__main__':
    main()
