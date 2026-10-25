"""Which pipelines use each feature of the contract format (docs/DESIGN.md, rule 1).

    python format_usage.py CONTRACT_DIR [CONTRACT_DIR ...]

A feature is a field of a record kind, a kind of place, entry, location, repeat listing or
check, or a placeholder in a place. A feature used by one pipeline only is a candidate for
prose; one used by none is a candidate for removal. Prints a table, most widely used first.
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp'))
from validate import CHECK_FIELDS, ENTRY_KINDS, FIELDS, GIVEN_KINDS, LISTED_BY, LOCATION_KINDS  # noqa: E402

KINDS = ('entries', 'data', 'params', 'workflows', 'rules', 'issues')


def features(folder: Path) -> set[str]:
    out = set()
    pipeline = yaml.safe_load((folder / 'pipeline.yaml').read_text()) or {}
    out |= {f'pipeline.{k}' for k in pipeline}
    for name, rep in (pipeline.get('repeats') or {}).items():
        spec = (rep or {}).get('listed_by')
        out |= {f'repeats.listed_by.{k}' for k in (spec if isinstance(spec, dict) else {'sentence': 1}) if k in LISTED_BY | {'sentence'}}
    for kind in KINDS:
        for path in (folder / kind).glob('*.yaml'):
            record = yaml.safe_load(path.read_text()) or {}
            out |= {f'{kind}.{k}' for k in record}
            if kind == 'entries':
                out.add(f"entries.kind.{record.get('kind')}")
                if str(record.get('file', '')).startswith('generated:'):
                    out.add('entries.file.generated')
            if kind == 'data':
                out |= {f'data.location.{k}' for k in (record.get('location') or {})}
            if kind == 'params':
                places = record.get('set_in') if isinstance(record.get('set_in'), list) else [record.get('set_in')]
                for place in places:
                    if not isinstance(place, dict):
                        continue
                    if 'file' in place:
                        out.add('set_in.file')
                        out |= {'set_in.for'} if 'for' in place else set()
                        at = str(place.get('at', ''))
                        out |= {'set_in.at.placeholder'} if re.search(r'\{\w+\}', at) else set()
                        out |= {'set_in.at.filter'} if '?' in at else set()
                    out |= {f"set_in.given.{place['given']}"} if 'given' in place else set()
                    out |= {'set_in.computed_by'} if 'computed_by' in place else set()
            if kind == 'issues' and isinstance(record.get('check'), dict):
                out.add(f"issues.check.{record['check'].get('kind')}")
                out |= {'issues.check.when'} if 'when' in record['check'] else set()
    return out


def main():
    folders = [Path(p) for p in sys.argv[1:]]
    used = defaultdict(set)
    for folder in folders:
        name = (yaml.safe_load((folder / 'pipeline.yaml').read_text()) or {}).get('id', folder.name)
        for feature in features(folder):
            used[feature].add(name)
    offered = ({f'pipeline.{k}' for k in FIELDS['pipeline']} | {f'{k}.{f}' for k in KINDS for f in FIELDS[k]}
               | {f'entries.kind.{k}' for k in ENTRY_KINDS} | {f'data.location.{k}' for k in LOCATION_KINDS | {'published'}}
               | {f'set_in.given.{k}' for k in GIVEN_KINDS} | {'set_in.file', 'set_in.for', 'set_in.computed_by'}
               | {f'issues.check.{k}' for k in CHECK_FIELDS} | {f'repeats.listed_by.{k}' for k in LISTED_BY | {'sentence'}})
    rows = sorted(offered | set(used), key=lambda f: (-len(used[f]), f))
    print(f'{len(folders)} contracts: ' + ', '.join(sorted({n for s in used.values() for n in s})))
    for feature in rows:
        pipelines = sorted(used[feature])
        mark = 'unused' if not pipelines else 'one pipeline' if len(pipelines) == 1 else ''
        print(f'{len(pipelines)}  {feature:38} {mark:13} {", ".join(pipelines)}')


if __name__ == '__main__':
    main()
