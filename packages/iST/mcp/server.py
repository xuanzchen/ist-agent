"""iST processor tools as a standard MCP server (stdio).

Contracts follow docs/DESIGN.md (format 2.0): one folder per pipeline revision with
pipeline.yaml and one file per record under entries/, data/, params/, workflows/, rules/,
issues/. Memory is optional; without --memory no memory is returned and no memory check runs.

    python server.py --contracts DIR [--contracts DIR ...] [--memory DIR] [--tools read|run]

`read` serves read_contract, check_run and run_progress; `run` serves start_run and run_command,
which write a run folder and can execute commands, and record_experience, which writes memory,
so hosts can grant them separately.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_run as _check_run, native_names as place_names   # noqa: E402
from contract import KINDS, ContractError, as_list, formula_names, load, memory_key, parameter_files, to_json  # noqa: E402
from memory import record_experience as _record_experience             # noqa: E402
from runs import run_command as _run_command, run_progress as _run_progress, start_run as _start_run  # noqa: E402


def dump(value) -> str:
    return yaml.safe_dump(to_json(value), sort_keys=False, allow_unicode=True, width=100)


def native_names(c: dict, kind: str, record: dict) -> set:
    names = {record.get('id')}
    if kind == 'params':
        for place in as_list(record.get('set_in')):
            if isinstance(place, dict):
                names |= place_names(place)
    if kind == 'entries':
        names.add(record.get('file'))
    return {str(n).lower() for n in names if n}


def experience(memory: Path | None, c: dict) -> list:
    """The pipeline's run experience entries in the memory folder."""
    path = memory / f'{memory_key(c)}.yaml' if memory else None
    if not path or not path.is_file():
        return []
    return [item for item in as_list((yaml.safe_load(path.read_text()) or {}).get('experience')) if isinstance(item, dict)]


def experience_index(memory: Path | None, c: dict) -> dict:
    """One line per entry for the overview, so a session sees what earlier runs met before it reads a record."""
    return {str(item.get('id')): f"{str(item.get('what', ''))[:120]} Fix: {str(item.get('fix', ''))[:120]}"
            for item in experience(memory, c)}


def memory_for(memory: Path | None, c: dict, kind: str, record: dict) -> list:
    """Run experience whose `when` or `prevent` names one of this record's native names."""
    names = native_names(c, kind, record)
    hits = []
    for item in experience(memory, c):
        mentioned = set()
        for part in as_list(item.get('when')) + [item.get('prevent') or {}]:
            if isinstance(part, dict):
                for field in ('key', 'script'):
                    mentioned |= {str(v).lower() for v in as_list(part.get(field))}
                try:
                    mentioned |= {n.lower() for n in formula_names(part['holds'])} if part.get('holds') else set()
                except ContractError:
                    pass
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
        'notes': {k: c['pipeline'][k] for k in ('configuration', 'restart', 'environment') if c['pipeline'].get(k)},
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



def checkout_of(path: str, known: dict) -> str | None:
    """The one contract whose source revision the git checkout holding `path` is at."""
    where = Path(path).expanduser()
    if '/' not in path or not where.exists():
        return None
    head = subprocess.run(['git', '-C', str(where if where.is_dir() else where.parent), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True)
    if head.returncode:
        return None
    hits = [name for name, folder in known.items()
            if ((yaml.safe_load((folder / name / 'pipeline.yaml').read_text()) or {}).get('source') or {}).get('revision')
            == head.stdout.strip()]
    return hits[0] if len(hits) == 1 else None


class Session:
    """Where one tool call works. A host that knows the session sets IST_WORKSPACE (scripts/ist
    does); otherwise the agent passes `workspace`, its working directory, with the call. Runs may
    write only inside the workspace unless the site widened that with IST_WRITE_ROOTS, and a
    workspace holding .ist/memory-off runs without memory."""

    def __init__(self, contracts: list[Path], memory: Path | None):
        self.contracts, self.memory = contracts, memory
        self.host_workspace = os.environ.get('IST_WORKSPACE')
        self.site_roots = os.environ.get('IST_WRITE_ROOTS')

    def contract(self, pipeline: str) -> dict:
        """The first contract folder on the search path that has this pipeline, named as its folder
        (case ignored) or by the path of a checkout, or a folder in it, at its source revision."""
        known = {}
        for folder in self.contracts:
            for path in sorted(folder.glob('*/pipeline.yaml')):
                known.setdefault(path.parent.name, folder)
        name = str(pipeline)
        if name not in known:
            name = next((n for n in known if n.lower() == name.lower()), None) or checkout_of(name, known)
        if name:
            return load(known[name], name)
        raise ContractError(f'no contract for pipeline {pipeline!r}; known: {sorted(known)}')

    def workspace(self, given: str | None, required: bool = True) -> Path | None:
        chosen = given or self.host_workspace
        if not chosen:
            if required:
                raise ContractError('pass workspace: the absolute path of your working directory')
            return None
        path = Path(chosen).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ContractError(f'workspace {chosen!r} is not an existing absolute directory')
        path = path.resolve()
        if given and self.host_workspace and path != Path(self.host_workspace).resolve():
            raise ContractError(f"workspace {given!r} differs from this session's workspace {self.host_workspace!r}")
        os.environ['IST_WORKSPACE'] = str(path)
        os.environ['IST_WRITE_ROOTS'] = self.site_roots or str(path)
        return path

    def memory_for(self, workspace: Path | None) -> Path | None:
        if self.memory is None or (workspace and (workspace / '.ist/memory-off').exists()):
            return None
        return self.memory


def build(contracts: list[Path] | Path, memory: Path | None, tools: str = 'read') -> FastMCP:
    server = FastMCP('ist-processor')
    session = Session([contracts] if isinstance(contracts, Path) else list(contracts), memory)

    if tools == 'read':
        @server.tool()
        def read_contract(pipeline: str, id: str | None = None, workspace: str | None = None) -> str:
            """Read a pipeline contract.

            pipeline: the contract's name, e.g. "merlin" (case does not matter), or the path of the
            pipeline's checkout. Without `id`: the overview (workflows, entries, parameter files, values given at run,
            inputs, final outputs, known issues, record counts and, when memory is on, one line per
            entry of run experience). With `id` ("entries/gr" or a bare id): that record, which
            records refer to it, its known issues and, when memory is on, the run experience that
            names it. workspace: your working directory (absolute path).
            """
            memory_now = session.memory_for(session.workspace(workspace, required=False))
            c = session.contract(pipeline)
            if id is None:
                result = overview(c)
                if (index := experience_index(memory_now, c)):
                    result['run_experience'] = index
                return dump(result)
            kind, record = lookup(c, id)
            ref = f'{kind}/{record.get("id", id.split("/")[-1])}'
            result = {'record': ref, **record}
            links = referenced_by(c, kind, ref.split('/', 1)[1])
            if links:
                result['referenced_by'] = links
            if (known := issues_for(c, ref)):
                result['known_issues'] = known
            if (notes := memory_for(memory_now, c, kind, record)):
                result['run_experience'] = notes
            return dump(result)

        @server.tool()
        def check_run(pipeline: str, target: str, parameter_files: dict[str, str], pipeline_dir: str | None = None,
                      values: dict | None = None, workspace: str | None = None) -> str:
            """Check a planned run before starting it. Nothing is executed or changed.

            target: a workflow id or an entry id. parameter_files: the files that set this run's
            parameters, keyed by their data id (see read_contract's `parameter_files`); the tools
            read JSON, YAML, TOML, INI, CSV, TSV and dotenv files. values: parameter values you
            give, e.g. {"job_section": "JOB_010"} or a value set in a file the tools do not read;
            a given value is used, and one that differs from what a file says is reported. A repeat
            listed by a sentence is given as a list, e.g. {"position": ["Position001"]}.
            pipeline_dir: the native checkout (enables the code-revision check and resolves relative
            paths). workspace: your working directory (absolute path); runs, their logs and outputs
            stay inside it. Returns verdict ok/blocked, problems with fixes, entries that would run,
            input counts.
            """
            ws = session.workspace(workspace)
            return dump(_check_run(session.contract(pipeline), target, parameter_files, pipeline_dir,
                                   session.memory_for(ws), values))

        @server.tool()
        def run_progress(pipeline: str, run_id: str, workspace: str | None = None) -> str:
            """Progress of a run started with start_run or run_command: per entry, how many of the
            files it should write were written by this run, are missing, or are older than the run
            (for run_command, the files you named); recent logs of unfinished entries; job states of
            this run. workspace: the run's working directory (absolute path)."""
            session.workspace(workspace)
            return dump(_run_progress(session.contract(pipeline), run_id))

    if tools == 'run':
        @server.tool()
        def start_run(pipeline: str, target: str, parameter_files: dict[str, str], pipeline_dir: str,
                      submit: bool = False, values: dict | None = None, allow_blocked: bool = False,
                      reason: str | None = None, workspace: str | None = None) -> str:
            """Start a workflow (through its declared launch entries) or an entry that can run alone,
            exactly as the contract's env and run lines say, from pipeline_dir. With submit=false
            (default) nothing is executed: the commands are only shown. With submit=true they run;
            a blocked pre-run check refuses unless allow_blocked=true and a reason is given. values:
            as for check_run. workspace: your working directory (absolute path); runs, their logs
            and outputs stay inside it. Returns the run_id for run_progress."""
            ws = session.workspace(workspace)
            return dump(_start_run(session.contract(pipeline), target, parameter_files, pipeline_dir,
                                   session.memory_for(ws), submit, allow_blocked, reason, values))

        @server.tool()
        def run_command(pipeline: str, command: str, writes: list[str], reason: str, cwd: str, submit: bool = False,
                        workspace: str | None = None) -> str:
            """Run a command the contract does not describe (a step it lacks, a helper, a fix-up),
            with the same run record and safety check as start_run but no contract checks. command:
            one shell command line, run with a login shell from cwd; sbatch submissions record their
            job ids. writes: every file or folder it writes, which must lie inside the allowed
            folders. reason: why the contract's entries do not do this. With submit=false (default)
            nothing runs. pipeline: the pipeline it belongs to. workspace: your working directory
            (absolute path). Returns the run_id for run_progress."""
            session.workspace(workspace)
            session.contract(pipeline)
            return dump(_run_command(command, writes, reason, cwd, pipeline, submit))

        @server.tool()
        def record_experience(pipeline: str, id: str, when: list[dict], what: str, cause: str, fix: str,
                              run_id: str, prevent: dict | None = None, source: str | None = None,
                              severity: str = 'blocking', job: str | None = None, log: str | None = None,
                              pipeline_dir: str | None = None, workspace: str | None = None) -> str:
            """After resolving a problem in a run, record what it taught so later runs avoid it.

            Name native things only, never contract ids: when = [{"key": "<config key>", "equals": v},
            {"script": "<path in the checkout>"}, {"error": "<text quoted from a log>"}]. cause: the root
            cause; source: the code lines that show it ("path:line[-line]"). fix: what resolved it.
            prevent: a pre-run check written with native keys, e.g. {"kind": "allowed_values",
            "key": "<config key>", "allowed": [...]}, {"kind": "at_least", "key": ..., "min": n},
            {"kind": "formula", "holds": "<config key> >= <other config key>"}; it may add
            "when": "<config key> == value". run_id: the run where it happened (evidence): a run id
            of start_run or run_command, or the id of a Slurm job submitted from this workspace.
            workspace: the run's working directory (absolute path). The same id again counts one
            more sighting. Refused when memory is off.
            """
            ws = session.workspace(workspace)
            item = {'id': id, 'when': when, 'what': what, 'cause': cause, 'fix': fix, 'run_id': run_id,
                    'prevent': prevent, 'source': source, 'severity': severity, 'job': job, 'log': log}
            return dump(_record_experience(session.contract(pipeline), session.memory_for(ws), item, pipeline_dir))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--contracts', type=Path, action='append', required=True,
                        help='a folder of contracts; repeat for a search path, the first match wins')
    parser.add_argument('--memory', type=Path)
    parser.add_argument('--tools', choices=('read', 'run'), default='read')
    args = parser.parse_args()
    build([c.resolve() for c in args.contracts], args.memory.resolve() if args.memory else None,
          args.tools).run('stdio')


if __name__ == '__main__':
    main()
