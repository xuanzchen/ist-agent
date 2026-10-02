"""iST processor tools as a standard MCP server (stdio).

Contracts follow docs/DESIGN.md: one folder per pipeline with pipeline.yaml and one
file per record under entries/, data/, params/, workflows/, rules/. Memory is optional;
without --memory no memory is ever returned.

    python server.py --contracts DIR [--memory DIR]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

KINDS = ('entries', 'data', 'params', 'workflows', 'rules')


def load(contracts: Path, pipeline: str) -> dict:
    folder = contracts / pipeline
    if not (folder / 'pipeline.yaml').is_file():
        known = sorted(p.parent.name for p in contracts.glob('*/pipeline.yaml'))
        raise ValueError(f'unknown pipeline {pipeline!r}; available: {known}')
    records = {'pipeline': yaml.safe_load((folder / 'pipeline.yaml').read_text())}
    for kind in KINDS:
        records[kind] = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((folder / kind).glob('*.yaml'))}
    return records


def memory_for(memory: Path | None, pipeline: str, ref: str) -> list:
    if memory is None:
        return []
    found = []
    path = memory / f'{pipeline}.yaml'
    if path.is_file():
        for item in (yaml.safe_load(path.read_text()) or {}).get('cautions') or []:
            anchors = item.get('anchor')
            if ref in (anchors if isinstance(anchors, list) else [anchors]):
                found.append(item)
    return found


def overview(c: dict) -> dict:
    entries = c['entries']
    written = {d for e in entries.values() for d in e.get('writes') or []}
    read = {d for e in entries.values() for d in e.get('reads') or []}
    return {
        'pipeline': c['pipeline'],
        'workflows': {wid: {'goal': w.get('goal'), 'launch': w.get('launch'),
                            'steps': [s['entry'] + (f" (when {s['when']})" if s.get('when') else '')
                                      for s in w.get('steps') or []]}
                      for wid, w in c['workflows'].items()},
        'inputs': sorted(read - written),
        'final_outputs': sorted(written - read),
        'entries': {eid: [s.get('title') for s in e.get('steps') or []] for eid, e in entries.items()},
        'records': {kind: sorted(c[kind]) for kind in ('data', 'params', 'rules')},
        'lookup': 'call read_contract again with id, e.g. "entries/<id>" or a bare id',
    }


def used_by(c: dict, kind: str, rid: str) -> dict:
    fields = {'data': {'reads': 'read_by', 'writes': 'written_by'}, 'params': {'params': 'used_by'}}.get(kind, {})
    links = {}
    for eid, e in c['entries'].items():
        for field, label in fields.items():
            if rid in (e.get(field) or []):
                links.setdefault(label, []).append(f'entries/{eid}')
    rules = [f'rules/{r}' for r, rec in c['rules'].items() if f'{kind}/{rid}' in (rec.get('applies_to') or [])]
    if rules:
        links['rules'] = rules
    return links


def lookup(c: dict, ident: str) -> tuple[str, dict]:
    kind, _, rid = ident.partition('/')
    if rid:
        if kind not in KINDS or rid not in c[kind]:
            raise ValueError(f'no record {ident!r}')
        return kind, c[kind][rid]
    hits = [k for k in KINDS if ident in c[k]]
    if len(hits) != 1:
        raise ValueError(f'{ident!r} matches {[f"{k}/{ident}" for k in hits] or "nothing"}; give <kind>/<id>')
    return hits[0], c[hits[0]][ident]


def build(contracts: Path, memory: Path | None) -> FastMCP:
    server = FastMCP('ist-processor')

    @server.tool()
    def read_contract(pipeline: str, id: str | None = None) -> str:
        """Read a pipeline contract.

        Without `id`: the overview (pipeline, workflows, inputs, final outputs, entries and
        the ids of all other records). With `id` ("entries/gr" or a bare id such as "gr"):
        that record, which records refer to it, and the memory attached to it.
        """
        c = load(contracts, pipeline)
        if id is None:
            result = overview(c)
        else:
            kind, record = lookup(c, id)
            ref = f'{kind}/{record["id"]}'
            result = {'record': ref, **record}
            links = used_by(c, kind, record['id'])
            if links:
                result['referenced_by'] = links
            notes = memory_for(memory, pipeline, ref)
            if notes:
                result['memory'] = notes
        return yaml.safe_dump(result, sort_keys=False, allow_unicode=True, width=100)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--contracts', type=Path, required=True)
    parser.add_argument('--memory', type=Path)
    args = parser.parse_args()
    build(args.contracts.resolve(), args.memory.resolve() if args.memory else None).run('stdio')


if __name__ == '__main__':
    main()
