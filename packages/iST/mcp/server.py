"""iST processor tools as a standard MCP server (stdio).

Contracts follow docs/DESIGN.md (format 1.1): one folder per pipeline revision with
pipeline.yaml and one file per record under entries/, data/, params/, workflows/, rules/,
issues/. Memory is optional; without --memory no memory is returned and no memory check runs.

    python server.py --contracts DIR [--memory DIR] [--tools read|run]

`read` serves read_contract, check_run and run_progress; `run` serves start_run, which writes
a run folder and can execute commands, and record_experience, which writes memory, so hosts can
grant them separately.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_run as _check_run                              # noqa: E402
from contract import KINDS, as_list, load, memory_key, parameter_files, to_json  # noqa: E402
from memory import record_experience as _record_experience             # noqa: E402
from runs import run_progress as _run_progress, start_run as _start_run  # noqa: E402


def dump(value) -> str:
    return yaml.safe_dump(to_json(value), sort_keys=False, allow_unicode=True, width=100)


def native_names(c: dict, kind: str, record: dict) -> set:
    names = {record.get('id')}
    if kind == 'params':
        for place in as_list(record.get('set_in')):
            if isinstance(place, dict):
                keys = place.get('keys')
                names |= set(keys.values()) if isinstance(keys, dict) else {place.get('key'), place.get('name')}
    if kind == 'entries':
        names.add(record.get('file'))
    return {str(n).lower() for n in names if n}


def memory_for(memory: Path | None, c: dict, kind: str, record: dict) -> list:
    """Run experience whose `when` or `prevent` names one of this record's native names."""
    path = memory / f'{memory_key(c)}.yaml' if memory else None
    if not path or not path.is_file():
        return []
    doc = yaml.safe_load(path.read_text()) or {}
    names = native_names(c, kind, record)
    hits = []
    for item in as_list(doc.get('experience')):
        if not isinstance(item, dict):
            continue
        mentioned = set()
        for part in as_list(item.get('when')) + [item.get('prevent') or {}]:
            if isinstance(part, dict):
                for field in ('key', 'keys', 'script'):
                    mentioned |= {str(v).lower() for v in as_list(part.get(field))}
        if mentioned & names or any(n.endswith(m) for n in names for m in mentioned if '/' in m):
            hits.append(item)
    return hits


def issues_for(c: dict, ref: str) -> list:
    return [{'issue': iid, **issue} for iid, issue in c['issues'].items() if ref in as_list(issue.get('about'))]


def overview(c: dict) -> dict:
    entries = c['entries']
    written = {d for e in entries.values() for d in as_list(e.get('writes'))}
    read = {d for e in entries.values() for d in as_list(e.get('reads'))}
    finals = sorted(written - read)
    given = sorted(p for p, r in c['params'].items()
                   if any(isinstance(pl, dict) and 'given' in pl for pl in as_list(r.get('set_in'))))
    return {
        'pipeline': {k: c['pipeline'].get(k) for k in ('id', 'name', 'purpose', 'assay', 'source', 'requires', 'start', 'format')},
        'repeats': {k: v.get('meaning') for k, v in (c['pipeline'].get('repeats') or {}).items()},
        'workflows': {wid: {'goal': w.get('goal'), 'launch': w.get('launch'),
                            'steps': [s['entry'] + (f" (when {s['when']})" if s.get('when') else '')
                                      for s in as_list(w.get('steps'))]}
                      for wid, w in c['workflows'].items()},
        'entries': {eid: {'file': e.get('file'), 'runs_alone': bool(e.get('run')),
                          'steps': [s.get('title') for s in as_list(e.get('steps'))]} for eid, e in entries.items()},
        'parameter_files': parameter_files(c),
        'given_at_run': given,
        'inputs': sorted(read - written),
        'final_outputs': finals if len(finals) <= 30 else finals[:30] + [f'... {len(finals) - 30} more'],
        'issues': {iid: f"{i.get('severity')}: {str(i.get('what', ''))[:100]}" for iid, i in c['issues'].items()},
        'record_counts': {kind: len(c[kind]) for kind in KINDS},
        'lookup': 'call read_contract with id, e.g. "entries/<id>", "params/<id>" or a bare id',
    }


def referenced_by(c: dict, kind: str, rid: str) -> dict:
    fields = {'data': {'reads': 'read_by', 'writes': 'written_by'}, 'params': {'params': 'used_by'}}.get(kind, {})
    links = {}
    for eid, e in c['entries'].items():
        for field, label in fields.items():
            if rid in as_list(e.get(field)):
                links.setdefault(label, []).append(f'entries/{eid}')
    rules = [f'rules/{r}' for r, rec in c['rules'].items() if f'{kind}/{rid}' in as_list(rec.get('applies_to'))]
    if rules:
        links['rules'] = rules
    for label, items in links.items():
        if len(items) > 20:
            links[label] = items[:20] + [f'... {len(items) - 20} more']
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

            Without `id`: the overview (workflows, entries, parameter files, values given at run,
            inputs, final outputs, known issues, record counts). With `id` ("entries/gr" or a bare
            id): that record, which records refer to it, its known issues and, when memory is on,
            the run experience that names it.
            """
            c = load(contracts, pipeline)
            if id is None:
                return dump(overview(c))
            kind, record = lookup(c, id)
            ref = f'{kind}/{record.get("id", id.split("/")[-1])}'
            result = {'record': ref, **record}
            links = referenced_by(c, kind, ref.split('/', 1)[1])
            if links:
                result['referenced_by'] = links
            if (known := issues_for(c, ref)):
                result['known_issues'] = known
            if (notes := memory_for(memory, c, kind, record)):
                result['run_experience'] = notes
            return dump(result)

        @server.tool()
        def check_run(pipeline: str, target: str, parameter_files: dict[str, str], run_unit: str | None = None,
                      pipeline_dir: str | None = None, values: dict | None = None) -> str:
            """Check a planned run before starting it. Nothing is executed or changed.

            target: a workflow id or an entry id. parameter_files: the files that set this run's
            parameters, keyed by their data id (see read_contract's `parameter_files`).
            values: parameter values given at run time, e.g. {"controller_job_name": "gbm010"}.
            run_unit: check one INI section only. pipeline_dir: the native checkout (enables the
            code-revision check and resolves relative paths).
            Returns verdict ok/blocked, problems with fixes, entries that would run, input counts.
            """
            c = load(contracts, pipeline)
            return dump(_check_run(c, target, parameter_files, run_unit, pipeline_dir, memory, values))

        @server.tool()
        def run_progress(pipeline: str, run_id: str) -> str:
            """Progress of a run started with start_run: per entry and run unit, how many of the files
            it should write were written by this run, are missing, or are older than the run; recent
            logs of unfinished entries; job states of this run."""
            return dump(_run_progress(load(contracts, pipeline), run_id))

    if tools == 'run':
        @server.tool()
        def start_run(pipeline: str, target: str, parameter_files: dict[str, str], pipeline_dir: str,
                      submit: bool = False, values: dict | None = None, allow_blocked: bool = False,
                      reason: str | None = None) -> str:
            """Start a workflow (through its declared launch entries) or an entry that can run alone,
            exactly as the contract's env and run lines say, from pipeline_dir. With submit=false
            (default) nothing is executed: the commands are only shown. With submit=true they run;
            a blocked pre-run check refuses unless allow_blocked=true and a reason is given.
            values: parameter values given at run time. Returns the run_id for run_progress."""
            c = load(contracts, pipeline)
            return dump(_start_run(c, target, parameter_files, pipeline_dir, memory, submit, allow_blocked,
                                   reason, values))

        @server.tool()
        def record_experience(pipeline: str, id: str, when: list[dict], what: str, cause: str, fix: str,
                              run_id: str, prevent: dict | None = None, source: str | None = None,
                              severity: str = 'blocking', job: str | None = None, log: str | None = None,
                              pipeline_dir: str | None = None) -> str:
            """After resolving a problem in a run, record what it taught so later runs avoid it.

            Name native things only, never contract ids: when = [{"key": "<config key>", "equals": v},
            {"script": "<path in the checkout>"}, {"error": "<text quoted from a log>"}]. cause: the root
            cause; source: the code lines that show it ("path:line[-line]"). fix: what resolved it.
            prevent: a pre-run check written with native keys, e.g. {"kind": "allowed_values",
            "key": "<config key>", "allowed": [...]}, {"kind": "at_least", "key": ..., "min": n}; it
            may add "when": "<config key> == value". run_id: the run where it happened (evidence).
            The same id again counts one more sighting. Refused when memory is off.
            """
            c = load(contracts, pipeline)
            item = {'id': id, 'when': when, 'what': what, 'cause': cause, 'fix': fix, 'run_id': run_id,
                    'prevent': prevent, 'source': source, 'severity': severity, 'job': job, 'log': log}
            return dump(_record_experience(c, memory, item, pipeline_dir))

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
