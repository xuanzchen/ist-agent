"""iST processor tools as a standard MCP server (stdio).

Contracts follow docs/DESIGN.md: one folder per pipeline with pipeline.yaml and one
file per record under entries/, data/, params/, workflows/, rules/. Memory is optional;
without --memory no memory is returned and no memory check rule runs.

    python server.py --contracts DIR [--memory DIR] [--tools read|run]

`read` serves read_contract, check_run and run_progress; `run` serves start_run, which
writes a run folder and can submit jobs, so hosts can grant it separately.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_run as _check_run                      # noqa: E402
from contract import KINDS, as_list, load, to_json              # noqa: E402
from runs import run_progress as _run_progress, start_run as _start_run  # noqa: E402


def dump(value) -> str:
    return yaml.safe_dump(to_json(value), sort_keys=False, allow_unicode=True, width=100)


def native_names(c: dict, kind: str, record: dict) -> set:
    """Native names a record stands for: its parameter keys or its entry file."""
    names = {record.get('id')}
    if kind == 'params':
        for place in as_list(record.get('set_in')):
            if isinstance(place, dict):
                keys = place.get('keys')
                names |= set(keys.values()) if isinstance(keys, dict) else {place.get('key')}
    if kind == 'entries':
        names.add(record.get('file'))
    return {str(n).lower() for n in names if n}


def memory_for(memory: Path | None, pipeline: str, c: dict, kind: str, record: dict) -> list:
    """Run experience whose `when` or `prevent` names one of this record's native names."""
    if memory is None or not (memory / f'{pipeline}.yaml').is_file():
        return []
    doc = yaml.safe_load((memory / f'{pipeline}.yaml').read_text()) or {}
    names = native_names(c, kind, record)
    hits = []
    for item in doc.get('experience') or []:
        mentioned = set()
        for part in as_list(item.get('when')) + [item.get('prevent') or {}]:
            if isinstance(part, dict):
                for field in ('key', 'keys', 'script'):
                    mentioned |= {str(v).lower() for v in as_list(part.get(field))}
        if mentioned & names or any(n.endswith(m) for n in names for m in mentioned if '/' in m):
            hits.append(item)
    return hits


def issues_for(c: dict, ref: str) -> list:
    return [{'issue': iid, **issue} for iid, issue in (c.get('issues') or {}).items()
            if ref in as_list(issue.get('about'))]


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
        'records': {kind: sorted(c[kind]) for kind in ('data', 'params', 'rules', 'issues')},
        'lookup': 'call read_contract again with id, e.g. "entries/<id>" or a bare id',
    }


def referenced_by(c: dict, kind: str, rid: str) -> dict:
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


def build(contracts: Path, memory: Path | None, tools: str = 'read') -> FastMCP:
    server = FastMCP('ist-processor')

    if tools == 'read':
        @server.tool()
        def read_contract(pipeline: str, id: str | None = None) -> str:
            """Read a pipeline contract.

            Without `id`: the overview (pipeline, workflows, inputs, final outputs, entries and
            the ids of all other records). With `id` ("entries/gr" or a bare id such as "gr"):
            that record, which records refer to it, its known issues and, when memory is on, the
            run experience that names it.
            """
            c = load(contracts, pipeline)
            if id is None:
                return dump(overview(c))
            kind, record = lookup(c, id)
            ref = f'{kind}/{record["id"]}'
            result = {'record': ref, **record}
            links = referenced_by(c, kind, record['id'])
            if links:
                result['referenced_by'] = links
            known = issues_for(c, ref)
            if known:
                result['known_issues'] = known
            notes = memory_for(memory, pipeline, c, kind, record)
            if notes:
                result['memory'] = notes
            return dump(result)

        @server.tool()
        def check_run(pipeline: str, target: str, parameter_files: dict[str, str],
                      run_unit: str | None = None, pipeline_dir: str | None = None) -> str:
            """Check a planned run before starting it. Nothing is executed or changed.

            target: a workflow id or an entry id. parameter_files: the files that set this run's
            parameters, keyed by their data id, e.g. {"config_file": "/path/run.ini"}.
            run_unit: check only this unit (e.g. one INI section); default all. pipeline_dir: the
            native checkout, to compare its code revision with the contract.
            Returns verdict ok/blocked, problems with fixes, enabled entries, input counts.
            """
            c = load(contracts, pipeline)
            return dump(_check_run(c, pipeline, target, parameter_files, run_unit, pipeline_dir, memory))

        @server.tool()
        def run_progress(pipeline: str, run_id: str) -> str:
            """Progress of a run started with start_run: for every entry and run unit, how many of
            the files it should write exist, examples of missing ones, and scheduler job states."""
            return dump(_run_progress(load(contracts, pipeline), run_id))

    if tools == 'run':
        @server.tool()
        def start_run(pipeline: str, target: str, parameter_files: dict[str, str], pipeline_dir: str,
                      submit: bool = False, allow_blocked: bool = False) -> str:
            """Start a workflow (through its declared launch entries) or an entry, exactly as the
            contract's run lines say. Always records a run folder with copies of the parameter
            files, code revision and the commands. With submit=false (default) nothing is executed:
            the commands are only shown. With submit=true they are executed; a blocked pre-run
            check refuses unless allow_blocked=true. Returns the run_id for run_progress."""
            c = load(contracts, pipeline)
            return dump(_start_run(c, pipeline, target, parameter_files, pipeline_dir, memory, submit, allow_blocked))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--contracts', type=Path, required=True)
    parser.add_argument('--memory', type=Path)
    parser.add_argument('--tools', choices=('read', 'run'), default='read')
    args = parser.parse_args()
    build(args.contracts.resolve(), args.memory.resolve() if args.memory else None, args.tools).run('stdio')


if __name__ == '__main__':
    main()
