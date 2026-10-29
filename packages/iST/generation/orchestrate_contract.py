"""Generate a pipeline contract in code-controlled rounds (docs/DESIGN.md, "Generating a contract").

Every round is a fresh Magenta session that receives file paths and the open problems, never an
earlier conversation. Code decides what happens next:

  write (skeleton, entry groups, issues) -> check -> repair* -> full audit
      -> (respond -> check -> repair* -> verify)* -> audit of what changed since -> ... -> stop

The writer changes only the contract and checks.yaml (the source checkout and the real input
files are mounted read-only by the launcher, and code checks the checkout after every writer
round). Auditors and the verifier have read-only tools and a bare profile; code keeps only
findings whose record exists and whose cited lines lie inside the source tree. Near its tool-call
limit an auditor is asked for its findings and the records it did not finish; those, and a group
that ended without an answer (split in two), are audited again, up to AUDIT_TRIES tries; records
never audited do not count as clean. The writer answers each finding (RESPOND_BATCH
per session): fixed (the cited field or an issue about the record must change; the verifier
then judges it; the records it saw in full count as audited), disputed (with its own source
citation) or declined (with a reason). Before stopping, records the writer added or changed that no
auditor or verifier saw are audited, up to FINAL_AUDITS times. Reality
problems may be declared not applicable, and so may a suspected per-stage setting family (one
setting read under prefixed keys, which should be one parameter with one place per stage).
Entries are written in at most MAX_WRITE_GROUPS sessions; a failed writing round is tried once
more. Stop when the checks are clean and no finding is open; when the open problems stop
changing for two writer rounds; at the budget (dollars and active minutes, checked before every
session); or when sessions in a row end without reaching the model.
State: WORKDIR/state.json; report: WORKDIR/report.yaml. Running it again resumes.

    python orchestrate_contract.py TASK.yaml [--reconsider-rejected]

TASK.yaml: name (pipeline id), source, workdir, scope, parameter_files ([{path, describes}]),
outputs ({folder, instance, describes}), known_good (the parameter files come from a run that
completed, so an issue check that refuses them is wrong), budget_usd, budget_minutes, auditors,
audit_records_per_session, entries_per_write_group, max_attempts; for an update, update_from (the
contract of an earlier revision; `source` is checked out at the new one) and update_checks (its
checks.yaml); for a contract converted from format 1.1 (convert_1_1.py), convert_from (its
folder) and update_checks: a writer adds the notes, the checks run, and only what then changes
is audited; for an installed contract after the guide changed, revise_from (its folder),
revise_note (what changed) and update_checks, handled the same way.

Update: code compares the revisions (contract_diff.py), moves citations whose lines did not change
and sets the new revision; writer sessions update only the records the change touches; the checks
run as usual and only records that changed are audited. Above contract_diff's share of affected
records the run regenerates the contract instead, with the earlier contract as a reference.
"""
from __future__ import annotations

import concurrent.futures as futures
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
from checks import check_run                                  # noqa: E402
from contract import KINDS, ContractError, Values, as_list, citations, plan  # noqa: E402
from validate import compare_outputs, structure               # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import contract_diff                                           # noqa: E402

GUIDE = ROOT / 'packages/iST/generation/write-contract.md'
IST = Path(os.environ.get('IST_ORCH_IST') or ROOT / 'scripts/ist')   # a test can substitute a fake host
ROLE = 'generating'                      # the ist role of every session this orchestrator starts
PYTHON = ROOT / '.local/envs/mcp/bin/python'
VALIDATE = ROOT / 'packages/iST/mcp/validate.py'
WRITER_TOOLS = 'read,write,edit,bash,todo'
READER_TOOLS = 'read,grep,find,ls'
MAX_GAPS = 12
MAX_WRITE_GROUPS = 8                     # more entries make larger groups, not more sessions
WAIVABLE = ('reality', 'size', 'check')  # gap kinds the writer may declare not applicable, with a reason
RESPOND_BATCH = 25                       # audit findings the writer answers in one session
VERIFY_BATCH = 25                        # claimed fixes one verifier session judges
UNREACHED_LIMIT = 3                      # sessions in a row with no model reply before the run stops
AUDIT_TRIES = 3                          # a group that ends without an answer is split in two for the next try
AUDIT_CALLS = 120                        # tool calls per audit session
FINAL_AUDITS = 2                         # audits, before stopping, of records changed since and not verified
VERIFY_DIFF = 6000                       # characters of diff a verifier sees per finding
AUDIT_WRAP_UP = ('Stop reading now and reply with the JSON array of the findings you have. Add one item '
                 '{"not_audited": ["<kind>/<id>.yaml", ...]} naming every record you did not check completely; '
                 'they are audited again in a smaller group.')


def finding_key(item: dict) -> tuple:
    """What makes two findings the same: record, field and the claim (for a missing fact, what is
    missing)."""
    what = item.get('correction') if item.get('verdict') == 'missing' else item.get('claim')
    return item.get('record'), str(item.get('field', '')), norm(str(what or ''))[:60]


def about(text: str) -> list[str]:
    """The records an issue file says it is about."""
    try:
        return [str(a) for a in as_list((yaml.safe_load(text) or {}).get('about'))]
    except yaml.YAMLError:
        return []


def norm(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text)).strip().lower()


class Run:
    def __init__(self, task_file: Path):
        self.task = yaml.safe_load(task_file.read_text())
        self.work = Path(self.task['workdir']).resolve()
        self.contract = self.work / 'contract'
        self.source = Path(self.task['source']).resolve()
        self.state_file = self.work / 'state.json'
        self.contract.mkdir(parents=True, exist_ok=True)
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {
            'phase': 'write', 'rounds': [], 'findings': [], 'rejected': [], 'waived': {}, 'usd': 0.0,
            'active_seconds': 0.0, 'audited': {}, 'stall': {'signature': None, 'count': 0}, 'stop': None}
        self.state['stop'] = None                      # a resumed run continues
        self.state['unreached'] = 0
        self.state['stall'] = {'signature': None, 'count': 0}     # and counts its rounds afresh
        self.source_head = self.git_state()
        self.lock = threading.RLock()          # parallel auditor sessions update the state
        if self.task.get('update_from') and 'update' not in self.state:
            self.prepare_update()
        if self.task.get('convert_from') and 'convert' not in self.state:
            self.prepare_convert()
        if self.task.get('revise_from') and 'revise' not in self.state:
            self.prepare_revise()

    # ------------------------------------------------------------ revision after a guide change
    def prepare_revise(self):
        """Take over an installed contract after the guide changed: its records count as audited;
        a writer applies the change (revise_note) to the records it concerns, the checks run on
        the real files, and only what then changes is audited."""
        old = Path(self.task['revise_from']).resolve()
        if not any(self.contract.iterdir()):
            shutil.copytree(old, self.contract, dirs_exist_ok=True)
        if self.task.get('update_checks') and not (self.work / 'checks.yaml').exists():
            shutil.copy(self.task['update_checks'], self.work / 'checks.yaml')
        self.state['phase'] = 'revise' if self.task.get('revise_note') else 'check'
        self.state['audited'] = self.hashes()
        self.state['revise'] = {'from': str(old)}
        self.save()

    def revise_phase(self):
        self.write_once(self.common() + "\nThis contract was written and audited under an earlier version of the guide "
                        f"above. The guide changed: {self.task['revise_note']}\nThis round: apply that change to the "
                        "records it concerns, reading the source they cite. Run the check and fix its ERROR lines. Do not "
                        "change other records.", 'revise', 40, 250)
        self.state['phase'] = 'check'
        self.save()

    # ------------------------------------------------------------ conversion from 1.1
    def prepare_convert(self):
        """Take over a contract converted from 1.1 (convert_1_1.py): its records count as audited;
        a writer adds the notes 2.0 asks for, the checks run on the real files, and only what then
        changes is audited."""
        old = Path(self.task['convert_from']).resolve()
        if not any(self.contract.iterdir()):
            shutil.copytree(old, self.contract, dirs_exist_ok=True)
        if self.task.get('update_checks') and not (self.work / 'checks.yaml').exists():
            shutil.copy(self.task['update_checks'], self.work / 'checks.yaml')
        self.state['phase'] = 'notes'
        self.state['audited'] = self.hashes()
        self.state['convert'] = {'from': str(old)}
        self.save()

    def notes_prompt(self) -> str:
        return (self.common() + "\nThis contract was converted mechanically from format 1.1 to 2.0 (the guide above "
                "describes 2.0): parameter places now use JSONPath; a parameter file whose INI sections are separate runs "
                "is read through a given parameter naming the section; checks of kinds 2.0 dropped were removed from their "
                "issues. This round: write the configuration, restart and environment notes of pipeline.yaml from the "
                "source, each citing the lines it rests on: which files, flags and defaults make up one run and how one "
                "run is chosen, what overrides what, how stages are switched and what is off by default; what a rerun "
                "skips, reuses or overwrites and how to continue a stopped run; interpreters, modules, environments, "
                "containers and network the pipeline needs. Then run the check and fix its ERROR lines. Do not change "
                "other records unless an ERROR line or a check_run problem on the real files concerns them.")

    def notes_phase(self):
        self.write_once(self.notes_prompt(), 'write-notes', 30, 200)
        self.state['phase'] = 'check'
        self.save()

    # ------------------------------------------------------------ update
    def prepare_update(self):
        old = Path(self.task['update_from']).resolve()
        if not any(self.contract.iterdir()):
            shutil.copytree(old, self.contract, dirs_exist_ok=True)
        plan = contract_diff.impact(self.contract, self.source, 'HEAD')
        changes = self.work / 'changes'
        changes.mkdir(exist_ok=True)
        index = []
        for n, change in enumerate(plan['files'], 1):
            name = f"{n:02d}-{Path(change['new'] or change['old']).name}.diff"
            (changes / name).write_text(contract_diff.diff_of(self.source, plan['old'], plan['new'], change, context=5))
            index.append({'diff': name, **change})
        (changes / 'index.yaml').write_text(yaml.safe_dump(index, sort_keys=False))
        (self.work / 'update-plan.yaml').write_text(yaml.safe_dump({k: v for k, v in plan.items() if k != 'files'},
                                                                   sort_keys=False, width=110))
        if plan['full_regeneration']:
            shutil.rmtree(self.contract)
            self.contract.mkdir()
            self.state['phase'], self.state['reference'] = 'write', str(old)
        else:
            contract_diff.apply_moves(self.contract, plan)
            self.state['phase'] = 'update'
            self.state['audited'] = self.hashes()          # records the update leaves alone stay audited
        if self.task.get('update_checks') and not (self.work / 'checks.yaml').exists():
            shutil.copy(self.task['update_checks'], self.work / 'checks.yaml')
        self.state['update'] = {k: plan[k] for k in ('old', 'new', 'affected_records', 'total_records', 'share',
                                                     'full_regeneration')}
        self.save()

    def update_intro(self, plan: dict) -> str:
        return (self.common() + f"\nThe pipeline changed from revision {plan['old'][:12]} to {plan['new'][:12]}; the source "
                f"above is at the new revision. The contract described the old one; code has already moved citations "
                f"whose lines did not change and set the new revision. The diffs are in {self.work}/changes/ "
                f"(index.yaml lists the file each one concerns); the whole plan is {self.work}/update-plan.yaml.\n")

    def update_prompt(self, group: list[str], plan: dict) -> str:
        via = {e: plan['entries']['through_called_code'][e] for e in group if e in plan['entries']['through_called_code']}
        gone = [e for e in group if e in plan['entries']['deleted']]
        return (self.update_intro(plan) + f"This round: update entries {', '.join(group)}"
                + (f" (changed through code they call: {via})" if via else '') + (f"; their code was deleted: {gone}" if gone else '')
                + ". Read their diffs and the new code, then change these entries and the data and params records they "
                "name to describe the new revision: delete what the new code no longer has, add what new code in scope "
                "needs, keep ids unless a thing was renamed. Leave other records as they are. Run the check and fix its "
                "ERROR lines that concern these entries.")

    def update_rest_prompt(self, plan: dict) -> str:
        c = plan['config']
        return (self.update_intro(plan) + "This round: (1) known issues whose cited lines changed: "
                f"{', '.join(plan['issues']['touched']) or 'none'}. Re-read the new code: update their source, what, "
                "consequence, remedy and check, or delete an issue whose problem is gone. (2) Parameter-file keys added: "
                f"{c['added'] or 'none'}; removed: {c['removed'] or 'none'}; changed values: {c['changed'] or 'none'}; "
                f"parameters to review: {plan['params_affected'] or 'none'}. (3) New scripts no entry covers: "
                f"{plan['new_files'] or 'none'}; add an entry only if a user or a launcher runs one (rule 2). (4) Write "
                "issues for new problems in the changed code. Do not change other records except to fix ERROR lines.")

    def update_phase(self):
        plan = yaml.safe_load((self.work / 'update-plan.yaml').read_text())
        entries = plan['entries']['changed'] + plan['entries']['deleted']
        size = max(3, -(-len(entries) // MAX_WRITE_GROUPS))
        for i in range(0, len(entries), size):
            self.write_once(self.update_prompt(entries[i:i + size], plan), f'update-group-{i // size + 1}', 40, 300)
        self.write_once(self.update_rest_prompt(plan), 'update-issues', 30, 250)
        self.state['phase'] = 'check'
        self.save()

    # ------------------------------------------------------------ bookkeeping
    def save(self):
        with self.lock:
            tmp = self.state_file.with_name(f'state.{threading.get_ident()}.tmp')
            tmp.write_text(json.dumps(self.state, indent=1))
            tmp.replace(self.state_file)

    def records(self) -> dict[str, str]:
        return {str(p.relative_to(self.contract)): p.read_text() for p in sorted(self.contract.rglob('*.yaml'))}

    def hashes(self) -> dict[str, str]:
        return {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in self.records().items()}

    def halt_reason(self) -> str | None:
        """Why no further session may start: the budget is spent, or the model cannot be reached."""
        if self.state.get('unreached', 0) >= UNREACHED_LIMIT:
            return f"{self.state['unreached']} sessions in a row did not reach the model (network or host failure)"
        if self.state['usd'] >= self.task.get('budget_usd', 25):
            return f"budget of ${self.task.get('budget_usd', 25)} spent"
        if self.state['active_seconds'] >= 60 * self.task.get('budget_minutes', 180):
            return f"active-time budget of {self.task.get('budget_minutes', 180)} min spent"
        return None

    def git_state(self) -> str:
        head = subprocess.run(['git', '-C', str(self.source), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(['git', '-C', str(self.source), 'status', '--porcelain'], capture_output=True, text=True).stdout
        return head + ('+dirty:' + hashlib.sha256(dirty.encode()).hexdigest()[:8] if dirty.strip() else '')

    # ------------------------------------------------------------ sessions
    def session(self, role: str, prompt: str, name: str, minutes: int, calls: int, count_time: bool = True,
                wrap_up: str | None = None) -> dict:
        """Run one fresh Magenta session; return its answer, cost and whether it completed.
        Nothing starts once the budget is spent, so queued parallel sessions stop too. Near its
        tool-call limit the session is asked for its answer (wrap_up says in what form)."""
        if (reason := self.halt_reason()):
            return {'name': name, 'role': role, 'status': 'skipped', 'error': reason, 'answer': '', 'ok': False}
        folder = self.work / 'sessions' / name
        folder.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, 'IST_FRESH_SESSION': '1', 'IST_SESSION_SECONDS': str(minutes * 60),
               'IST_MAX_TOOL_CALLS': str(calls), 'IST_AGENT_TOOLS': WRITER_TOOLS if role == 'writer' else READER_TOOLS,
               'IST_EGRESS_WRAPPER': os.environ.get('IST_INNER_EGRESS_WRAPPER', os.environ.get('IST_EGRESS_WRAPPER', ''))}
        env['IST_BARE_PROFILE'] = '1'          # the prompt says everything; the processor's instructions do not apply
        if wrap_up:
            env['IST_WRAP_UP_MESSAGE'] = wrap_up
        if role == 'verifier':
            env['IST_THINKING_LEVEL'] = 'medium'          # a targeted judgement of one diff per finding
        started = time.time()
        try:
            result = subprocess.run([str(IST), ROLE, prompt], cwd=folder, env=env, capture_output=True,
                                    text=True, timeout=minutes * 60 + 600)
            returncode, error = result.returncode, result.stderr[-400:] if result.returncode else ''
        except subprocess.TimeoutExpired:
            returncode, error = None, 'session did not end in time'
        seconds = time.time() - started
        sessions = [p for p in (folder / '.ist/sessions').glob(f'{ROLE}-*') if p.stat().st_mtime >= started - 5]
        last = max(sessions, key=lambda p: p.stat().st_mtime) if sessions else None
        usd = tokens = tool_calls = 0
        status = 'missing'
        if last:
            for line in ((last / 'events.jsonl').read_text().splitlines() if (last / 'events.jsonl').exists() else []):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'assistant_end':
                    u = event.get('usage') or {}
                    usd += float((u.get('cost') or {}).get('total') or 0)
                    tokens += (u.get('input') or 0) + (u.get('cacheRead') or 0) + (u.get('output') or 0)
                elif event.get('type') == 'tool_execution_start':
                    tool_calls += 1
            if (last / 'receipt.json').exists():
                status = json.loads((last / 'receipt.json').read_text()).get('status', 'unknown')
        answer = (last / 'answer.md').read_text() if last and (last / 'answer.md').exists() else ''
        with self.lock:
            self.state['usd'] += usd
            self.state['active_seconds'] += seconds if count_time else 0
            self.state['unreached'] = 0 if usd or tool_calls else self.state.get('unreached', 0) + 1
        record = {'name': name, 'role': role, 'status': status, 'returncode': returncode, 'usd': round(usd, 3),
                  'tokens': tokens, 'tool_calls': tool_calls, 'seconds': round(seconds), 'error': error}
        with self.lock:
            self.state['rounds'].append(record)
        self.save()
        return {**record, 'answer': answer, 'ok': status == 'completed' and returncode == 0}

    # ------------------------------------------------------------ code checks
    def check_spec(self) -> tuple[dict, list[str]]:
        """checks.yaml written by the writer maps data ids; code checks it names the task's files."""
        path = self.work / 'checks.yaml'
        problems, spec = [], {}
        try:
            spec = yaml.safe_load(path.read_text()) or {}
        except (OSError, yaml.YAMLError):
            problems.append(f'{path} is missing or not YAML; it must map the given files to data ids')
        given = {str(Path(f['path']).resolve()) for f in as_list(self.task.get('parameter_files'))}
        mapped = {str(Path(p).resolve()) for p in (spec.get('parameter_files') or {}).values()}
        if given - mapped:
            problems.append(f'checks.yaml parameter_files must map every given file to its data id; missing {sorted(given - mapped)}')
        if mapped - given:
            problems.append(f'checks.yaml names files the task did not give: {sorted(mapped - given)}')
        outputs = self.task.get('outputs') or {}
        if outputs and list((spec.get('outputs') or {}).values()) != [outputs.get('instance')]:
            problems.append(f"checks.yaml outputs must name exactly one repeat, the one the earlier run's outputs are an "
                            f"instance of: {{<repeat id>: {outputs.get('instance')}}}; leave the other repeats out")
        return spec, problems

    def code_check(self) -> list[dict]:
        errors, notes, recs = structure(self.contract, self.source)
        gaps = [{'kind': 'contract', 'text': e} for e in errors]
        gaps += [{'kind': 'size', 'text': n} for n in notes if n.startswith('size: ')]
        for iid, issue in recs['issues'].items():
            about = [a for a in as_list(issue.get('about')) if str(a).startswith('params/')]
            if issue.get('severity') == 'blocking' and about and not issue.get('check'):
                gaps.append({'kind': 'check', 'text': f"issues/{iid} is blocking and about {', '.join(about[:3])} but has "
                             "no check; add one if parameter values show the problem before running and a short check "
                             "states it (a formula can relate several parameters), otherwise keep it in words"})
        spec, spec_problems = self.check_spec()
        gaps += [{'kind': 'contract', 'text': p} for p in spec_problems]
        if not errors and not spec_problems and spec.get('parameter_files'):
            c = {'pipeline': recs['pipeline'], 'folder': self.contract.name, **{k: recs[k] for k in KINDS}}
            files = {k: str(Path(v).resolve()) for k, v in spec['parameter_files'].items()}
            target = c['pipeline'].get('start')
            try:
                report = check_run(c, target, files, str(self.source), None, spec.get('values') or {})
                values = Values(c, files)
                for pid in spec.get('values') or {}:          # a value a readable file sets must come from it
                    places = [pl for pl in as_list(c['params'].get(pid, {}).get('set_in')) if isinstance(pl, dict)]
                    if pid in c['params'] and not any('given' in pl or 'computed_by' in pl for pl in places) \
                            and not values.unreadable_places(pid) and values.from_files(pid) is not None:
                        gaps.append({'kind': 'contract', 'text': f'checks.yaml values sets {pid}, which the given parameter '
                                     'files set; values are only for what is given at run time or set in files the tools '
                                     'do not read'})
                for p in report['problems']:
                    if p['level'] != 'block':
                        continue
                    if p['where'].startswith(('issues/', 'memory/')):
                        if self.task.get('known_good') and p['where'].startswith('issues/'):
                            gaps.append({'kind': 'reality', 'text': f"check_run {p['where']}: {p['problem']}; but the given "
                                         "files come from a run that completed, so this check refuses settings that work"})
                        continue                       # otherwise an issue check firing on real data is the contract working
                    reality = re.search(r'expected input location|does not exist|not in \[|no .* found', p['problem'])
                    gaps.append({'kind': 'reality' if reality else 'contract', 'text': f"check_run {p['where']}: {p['problem']}"})
                if spec.get('outputs'):
                    values = Values(c, files, spec.get('values') or {})
                    _, enabled, _ = plan(c, target, values)
                    for f in compare_outputs(c, values, spec['outputs'], enabled, self.source):
                        gaps.append({'kind': 'contract' if f.startswith('cannot place') else 'reality', 'text': f})
            except (ContractError, KeyError, ValueError, TypeError) as error:
                gaps.append({'kind': 'contract', 'text': f'the pre-run check cannot use this contract: {type(error).__name__}: {error}'})
        for g in gaps:
            g['id'] = hashlib.sha256(g['text'].encode()).hexdigest()[:10]
        return [g for g in gaps if not (g['kind'] in WAIVABLE and g['id'] in self.state['waived'])]

    # ------------------------------------------------------------ prompts
    def common(self) -> str:
        files = '\n'.join(f"  - {f['path']}: {f.get('describes', '')}" for f in as_list(self.task.get('parameter_files')))
        out = self.task.get('outputs') or {}
        outputs = (f"  - an earlier real run wrote {out.get('describes', 'one instance')} to {out['folder']}; "
                   f"compare against instance {out['instance']}") if out else '  - none'
        good = '  (these files come from a run that completed)\n' if self.task.get('known_good') else ''
        if self.state.get('reference'):
            good += (f"An audited contract of an earlier revision is at {self.state['reference']} (read-only): reuse what "
                     "still holds after checking it against this source.\n")
        return (f"Pipeline source (read-only): {self.source}\nContract folder: {self.contract}\n"
                f"Format and rules: {GUIDE} (read it first)\nScope: {self.task['scope']}\n"
                f"Real parameter files (read-only):\n{files or '  - none'}\n{good}Real outputs (read-only):\n{outputs}\n"
                f"Check command: {PYTHON} {VALIDATE} {self.contract} --source {self.source} "
                f"[--config <data id>=<path> ...] [--outputs <repeat id>=<instance>] [--values <param>=<value> ...]\n"
                f"Write {self.work}/checks.yaml mapping the real files to your ids: "
                f"{{parameter_files: {{<data id>: <path>}}, outputs: {{<repeat id>: <instance>}}, values: {{<param>: <value>}}}}.\n"
                f"You are inside a Slurm job: run the check directly, never through sbatch or srun. Do not run the pipeline.\n")

    def skeleton_prompt(self) -> str:
        return (self.common() + "\nThis round: write pipeline.yaml, one entries/ record per entry in scope with only "
                "file, kind, run and per, the workflows/ records, and checks.yaml. The entries are the steps of the "
                "workflow or command that does the work, one level deep (rule 2): every script or job the launcher "
                "starts, every process, rule or nested workflow the top workflow calls, every stage a command runs in "
                "turn. A wrapper that only sets up a run and calls one workflow is the launcher. A nested workflow is "
                "one entry and nothing inside it is an entry. In pipeline.yaml also write the configuration, "
                "restart and environment notes, with source lines: how one run is put together and chosen, what "
                "overrides what, what is off by default, what a rerun skips, what it needs to run. Do not write data, "
                "params, steps or issues yet. Finish with the list of entry ids in run order.")

    def regroup_prompt(self, shared: list[str]) -> str:
        lines = '\n'.join(f'- {n[len("size: "):][:400]}' for n in shared[:MAX_GAPS])
        return (self.common() + f"\nThe skeleton has entries that share a file:\n{lines}\nRule 2 of the format: the "
                "parts of one file are one entry described in its steps. Merge the entries each line names (delete the "
                "extra entries/ records and update workflows/), keeping separate only parts a user runs on their own; "
                "leave every other entry as it is. Do not write data, params, steps or issues yet. Finish with the "
                "list of entry ids in run order.")

    def group_prompt(self, group: list[str]) -> str:
        return (self.common() + f"\nThis round: complete these entries: {', '.join(group)}. For each, read its code and "
                "write its reads, writes, reads_when, params, steps, qc, log, resources and env, and the data/ and params/ "
                "records they name. Reuse records other entries already wrote; keep ids unique across kinds. Do not "
                "edit other entries. Run the check and fix its ERROR lines that concern these entries.")

    def issues_prompt(self) -> str:
        return (self.common() + "\nThis round: write issues/ for problems found while reading the source in scope that "
                "would make a run fail, silently give wrong or partial results, or mislead (choices that crash, silent "
                "failures, settings that must agree, unsafe defaults). Each cites the source lines. When the value "
                "that causes a problem can be checked before running, give the issue a `check`. Do not change other "
                "records except to fix ERROR lines.")

    def repair_prompt(self, gaps: list[dict], responses: Path) -> str:
        lines = '\n'.join(f"- {g['id']} [{g['kind']}] {g['text'][:300]}" for g in gaps[:MAX_GAPS])
        more = f'\n({len(gaps) - MAX_GAPS} more follow once these are fixed.)' if len(gaps) > MAX_GAPS else ''
        return (self.common() + f"\nThe code check found:\n{lines}{more}\nFix them and run the check to confirm. Do "
                "not add records the source does not support just to silence a problem. A [reality] problem that "
                "cannot be fixed honestly (outside the scope, a property of the data) may be declared not applicable; "
                "so may a [size] problem whose parameters are different settings, not one setting per stage, and a "
                "[check] problem whose cause cannot be seen in parameter values before running, or that only a long "
                "formula redoing the pipeline's own logic could state. "
                f"Write {responses} as a JSON array of {{\"id\": ..., \"action\": \"fixed|not_applicable\", \"reason\": ...}}.")

    def audit_prompt(self, records: list[str]) -> str:
        hints = sorted({str(yaml.safe_load((self.contract / r).read_text()).get('file', ''))
                        for r in records if r.startswith('entries/')} - {''})
        listing = '\n'.join(f'- {self.contract}/{r}' for r in records)
        return (f"You audit part of a pipeline contract against its source code. Format: {GUIDE}. Source: {self.source}. "
                f"Scope of the contract: {self.task['scope']}\nRecords to audit:\n{listing}\n"
                f"Start from these source files: {hints or 'whatever the records cite'} and the code they call.\n"
                f"You have about {AUDIT_CALLS} tool calls for these {len(records)} records, some "
                f"{AUDIT_CALLS // max(1, len(records))} per record: read the code a record cites once and check all "
                "its claims from that reading.\n"
                "Check every factual claim in the records: algorithm statements, run lines, data locations, formats and "
                "layouts, parameter meanings, types, defaults, choices and where they are set, known issues. A declared "
                "choice that crashes is not an error in a parameter record (it belongs in issues/). A check that misses "
                "some failing cases is not an error (short checks are preferred); report a check only when it refuses "
                "settings that work or tests another condition than the source does. Report only errors, "
                "unsupported claims, and missing facts an operator would need, within the scope. Reply with ONLY a JSON "
                "array; each item {\"record\": \"<kind>/<id>.yaml\", \"field\": \"...\", \"claim\": \"<quoted text, or "
                "missing>\", \"verdict\": \"wrong|unsupported|missing\", \"source\": \"<path relative to the source>:<line>"
                "[-<line>][, more ranges]\", \"correction\": \"...\"}. A known issue the contract "
                "lacks is reported against the record it concerns (its entry or parameter) with field \"issues\" and "
                "verdict missing; describe the problem in correction and leave naming to the writer. Cite lines you "
                "read. Reply [] if nothing.")

    def respond_prompt(self, findings: list[dict], responses: Path) -> str:
        path = self.work / 'open-findings.json'
        path.write_text(json.dumps(findings, indent=1))
        return (self.common() + f"\nIndependent auditors checked the contract. Their findings are in {path} (some carry "
                "`feedback` on your earlier answer). For each, read the cited source, then fix the contract (the record "
                "and field named, or an issues/ record about it), dispute it with your own source citation when the source "
                "shows the auditor is wrong (auditors make mistakes too), or decline it with a reason (outside the scope, "
                "or a detail an operator running the pipeline does not need). Run the check before finishing. Write "
                f"{responses} as a JSON array of {{\"id\": ..., \"action\": \"fixed|disputed|declined\", "
                "\"source\": \"<path:line, required when disputed>\", \"note\": \"<one line>\"}.")

    def verify_prompt(self, items: list[dict]) -> str:
        path = self.work / 'verify-input.json'
        path.write_text(json.dumps([{k: v for k, v in i.items() if k != 'records'} for i in items], indent=1))
        return (f"A writer changed a pipeline contract (format {GUIDE}) to answer audit findings. {path} lists, per finding, "
                f"the finding, the writer's note, the diff of the records it changed, and the cited source lines; the "
                f"source is {self.source}. For each finding decide whether the change resolves it correctly, and whether "
                "the changed lines state anything wrong. Reply with ONLY a JSON array of {\"id\": ..., \"resolved\": true|false, "
                "\"reason\": \"<one line>\", \"new_error\": \"<a wrong claim in the changed lines, or empty>\", "
                "\"source\": \"<path:line for the new error, or empty>\"}.")

    # ------------------------------------------------------------ findings
    def cited(self, text: str) -> list[tuple[Path, int, int]] | None:
        """The cited line ranges, or None unless every part is a range inside a source file."""
        out = []
        for name, first, last in citations(text):
            path = (self.source / name.removeprefix(str(self.source) + '/')).resolve()
            if first is None or self.source not in path.parents:
                return None
            try:
                n = path.read_text(errors='replace').count('\n') + 1
            except OSError:
                return None
            if not 1 <= first <= last <= n:
                return None
            out.append((path, first, last))
        return out or None

    def source_ok(self, text: str) -> bool:
        return self.cited(text) is not None

    def record_path(self, record: str) -> str | None:
        text = str(record).removeprefix(str(self.contract) + '/')
        if text in ('pipeline', 'pipeline/pipeline', 'pipeline/pipeline.yaml'):      # its kind is "pipeline"
            text = 'pipeline.yaml'
        for candidate in (text, f'{text}.yaml'):
            if candidate.split('/')[0] in KINDS + ('pipeline.yaml',) and (self.contract / candidate).is_file():
                return candidate
        return None

    def source_lines(self, text: str, pad: int = 2) -> str:
        out = []
        for path, a, b in self.cited(text) or []:
            lines = path.read_text(errors='replace').splitlines()
            out.append(f'{path.relative_to(self.source)}:{max(1, a - pad)}-{min(len(lines), b + pad)}\n' +
                       '\n'.join(lines[max(0, a - 1 - pad):b + pad])[:3000])
        return '\n'.join(out)

    def accept_findings(self, items, tag: str) -> list[dict]:
        new = []
        for item in items if isinstance(items, list) else []:
            reason = None
            if not isinstance(item, dict) or item.get('verdict') not in ('wrong', 'unsupported', 'missing'):
                reason = 'not a finding'
            elif not (record := self.record_path(item.get('record', ''))):
                reason = 'record does not exist'
            elif not self.source_ok(item.get('source', '')):
                reason = 'source citation outside the tree or the file'
            if reason:
                self.state['rejected'].append({'item': item, 'reason': reason, 'from': tag})
                continue
            item['record'] = record
            text = (self.contract / record).read_text()
            item['claim_found'] = item['verdict'] == 'missing' or norm(item.get('claim', ''))[:40] in norm(text)
            key = finding_key(item)                       # several points about one long field stay apart
            previous = [f for f in self.state['findings'] if finding_key(f) == key]
            if previous:
                previous[-1].setdefault('raised_again', 0)
                previous[-1]['raised_again'] += 1
                if previous[-1]['status'] in ('fixed',):
                    previous[-1]['status'] = 'open'          # an accepted fix was audited as still wrong
                continue
            item.update({'id': f'F{len(self.state["findings"]) + len(new) + 1}', 'status': 'open', 'attempts': 0, 'from': tag})
            new.append(item)
        self.state['findings'] += new
        return new

    def parse_array(self, text: str):
        start, end = text.find('['), text.rfind(']')
        try:
            return json.loads(text[start:end + 1]) if start >= 0 and end > start else None
        except ValueError:
            return None

    # ------------------------------------------------------------ audit
    def audit_groups(self) -> list[list[str]]:
        _, _, recs = structure(self.contract, None)
        limit = self.task.get('audit_records_per_session', 45)
        hashes = self.hashes()
        assigned = {r for r, h in hashes.items() if self.state['audited'].get(r) == h}     # audited as they are
        parts = []
        for eid, entry in recs['entries'].items():
            files = [f'entries/{eid}.yaml'] + [f'data/{d}.yaml' for d in as_list(entry.get('reads')) + as_list(entry.get('writes'))]
            files += [f'params/{p}.yaml' for p in as_list(entry.get('params'))]
            files = [f for f in dict.fromkeys(files) if f not in assigned and (self.contract / f).is_file()]
            assigned.update(files)
            parts.append(files)
        parts.append([r for r in self.records() if r not in assigned])
        groups, current = [], []                 # an entry's records stay together; small entries share a session
        for files in parts:
            if current and len(current) + len(files) > limit:
                groups.append(current)
                current = []
            while len(files) > limit:
                groups.append(files[:limit])
                files = files[limit:]
            current += files
        return groups + [current] if current else groups

    def full_audit(self) -> bool:
        groups = self.audit_groups()
        hashes = self.hashes()                 # a resumed run audits only groups not yet audited as they are
        pending = [g for g in groups if any(self.state['audited'].get(r) != hashes.get(r) for r in g)]
        for attempt in range(1, AUDIT_TRIES + 1):
            if not pending or self.halt_reason():
                break
            results = {}
            with futures.ThreadPoolExecutor(max_workers=self.task.get('auditors', 4)) as pool:
                block = time.time()
                jobs = {pool.submit(self.session, 'auditor', self.audit_prompt(group), f'audit-{n}-try{attempt}', 25, AUDIT_CALLS,
                                    False, AUDIT_WRAP_UP): n for n, group in enumerate(pending)}
                for job in futures.as_completed(jobs):
                    results[jobs[job]] = job.result()
            with self.lock:
                self.state['active_seconds'] += time.time() - block       # parallel sessions count once
            retry, hashes = [], self.hashes()
            for n, result in sorted(results.items()):
                group = pending[n]
                items = self.parse_array(result['answer'])
                if not result['ok'] or items is None:            # no answer: try again in halves
                    half = (len(group) + 1) // 2
                    retry += [part for part in (group[:half], group[half:]) if part]
                    continue
                named = {self.record_path(str(r)) for item in items if isinstance(item, dict)
                         for r in as_list(item.get('not_audited'))}
                left = [r for r in group if r in named]
                self.accept_findings([i for i in items if not (isinstance(i, dict) and 'not_audited' in i)], f'audit-{n}')
                for r in group:
                    if r not in left:
                        self.state['audited'][r] = hashes.get(r)
                if left:                                          # answered in part: the rest in a smaller group
                    retry.append(left)
            pending = retry
        self.state['never_audited'] = [r for group in pending for r in group]
        if not (pending and self.halt_reason()):     # stopped by the budget: a resumed run continues the audit
            self.state['phase'] = 'respond'
        self.save()
        return not pending

    # ------------------------------------------------------------ respond and verify
    def apply_responses(self, responses: Path, before: dict[str, str], batch: set[str]) -> list[dict]:
        answers = {}
        try:
            for item in json.loads(responses.read_text()):
                if isinstance(item, dict) and item.get('id'):
                    answers[str(item['id'])] = item
        except (OSError, ValueError, TypeError):
            pass
        after = self.records()
        to_verify = []
        for f in [f for f in self.state['findings'] if f['status'] == 'open' and f['id'] in batch]:
            f['attempts'] += 1
            a = answers.get(f['id'])
            if not a:
                f['feedback'] = 'no answer was given for this finding'
            elif a.get('action') == 'disputed':
                if self.source_ok(a.get('source', '')):
                    f['status'], f['dispute'] = 'disputed', {'source': a.get('source'), 'note': a.get('note')}
                else:
                    f['feedback'] = 'a dispute needs a valid source citation inside the source tree'
            elif a.get('action') == 'declined':
                f['status'], f['declined'] = 'declined', a.get('note')
            elif a.get('action') == 'fixed':
                changed = [r for r in set(before) | set(after) if before.get(r) != after.get(r)]
                ref = f['record'].rsplit('.', 1)[0]
                related = [r for r in changed if r == f['record'] or       # an issue deleted counts too
                           (r.startswith('issues/') and ref in about(after.get(r) or before.get(r, '')))]
                if not related:
                    f['feedback'] = f"marked fixed, but neither {f['record']} nor an issue about it changed"
                else:
                    diffs = {r: ''.join(difflib.unified_diff(before.get(r, '').splitlines(True), after.get(r, '').splitlines(True),
                                                             f'before/{r}', f'after/{r}')) for r in related}
                    seen, size = {}, 0                    # records the verifier sees whole, with their text now
                    for r, d in diffs.items():
                        size += len(d) + 1
                        if size <= VERIFY_DIFF:
                            seen[r] = hashlib.sha256(after[r].encode()).hexdigest()[:16] if r in after else None
                    f['status'] = 'claimed'
                    to_verify.append({'id': f['id'], 'finding': {k: f.get(k) for k in ('record', 'field', 'claim', 'verdict', 'correction')},
                                      'writer_note': a.get('note'), 'diff': '\n'.join(diffs.values())[:VERIFY_DIFF],
                                      'cited_source': self.source_lines(f['source']), 'records': seen})
            if f['status'] == 'open' and f['attempts'] >= self.task.get('max_attempts', 2):
                f['status'] = 'unresolved'
        self.save()
        return to_verify

    def verify(self, items: list[dict]):
        for i in range(0, len(items), VERIFY_BATCH):
            batch = items[i:i + VERIFY_BATCH]
            result = self.session('verifier', self.verify_prompt(batch), f'verify-{len(self.state["rounds"])}', 20, 80)
            verdicts = {str(v.get('id')): v for v in (self.parse_array(result['answer']) or []) if isinstance(v, dict)}
            for item in batch:
                f = next(x for x in self.state['findings'] if x['id'] == item['id'])
                v = verdicts.get(item['id'])
                if v is None:
                    f['status'] = 'fixed_unverified'
                elif v.get('resolved') is True:
                    f['status'] = 'fixed'
                    for r, h in item.get('records', {}).items():       # judged as they are now
                        if h:
                            self.state['audited'][r] = h
                        else:
                            self.state['audited'].pop(r, None)
                else:
                    f['status'] = 'open' if f['attempts'] < self.task.get('max_attempts', 2) else 'unresolved'
                    f['feedback'] = f"verifier: {v.get('reason')}"
                if v and v.get('new_error') and self.source_ok(v.get('source', '')):
                    self.accept_findings([{'record': f['record'], 'field': f.get('field'), 'claim': v['new_error'],
                                           'verdict': 'wrong', 'source': v['source'], 'correction': v.get('reason', '')}],
                                         'verify')
        self.save()

    def unaudited(self) -> list[str]:
        """Records whose text now no auditor or verifier has seen."""
        return [r for r, h in self.hashes().items() if self.state['audited'].get(r) != h]

    # ------------------------------------------------------------ main loop
    def guard_source(self) -> bool:
        if self.git_state() != self.source_head:
            self.state['stop'] = 'the source checkout changed during the run; results cannot be trusted'
            return False
        return True

    def write_once(self, prompt: str, name: str, minutes: int, calls: int):
        """A writing round that failed is tried once more."""
        for _ in range(2):
            tries = [r for r in self.state['rounds'] if r['name'] == name]
            if len(tries) >= 2 or any(r['status'] == 'completed' for r in tries) or self.halt_reason():
                return
            self.session('writer', prompt, name, minutes, calls)

    def write_phase(self):
        self.write_once(self.skeleton_prompt(), 'write-skeleton', 40, 300)
        _, notes, _ = structure(self.contract, None)
        shared = [n for n in notes if n.startswith('size: entries ')]
        if shared:                                    # settle the entries before paying for their details
            self.write_once(self.regroup_prompt(shared), 'write-skeleton-regroup', 30, 200)
        _, _, recs = structure(self.contract, None)
        order = [s.get('entry') for w in recs['workflows'].values() for s in as_list(w.get('steps'))]
        entries = list(dict.fromkeys([e for e in order if e in recs['entries']] + list(recs['entries'])))
        size = max(self.task.get('entries_per_write_group', 4), -(-len(entries) // MAX_WRITE_GROUPS))
        for i in range(0, len(entries), size):
            self.write_once(self.group_prompt(entries[i:i + size]), f'write-group-{i // size + 1}', 40, 300)
        self.write_once(self.issues_prompt(), 'write-issues', 30, 250)
        self.state['phase'] = 'check'
        self.save()

    def open_signature(self, gaps) -> str:
        items = sorted(g['id'] for g in gaps) + sorted(f['id'] for f in self.state['findings'] if f['status'] == 'open')
        return hashlib.sha256(json.dumps(items).encode()).hexdigest()[:12]

    def stalled(self, gaps) -> bool:
        signature = self.open_signature(gaps)
        stall = self.state['stall']
        stall['count'] = stall['count'] + 1 if signature == stall['signature'] else 0
        stall['signature'] = signature
        return stall['count'] >= 2

    def run(self):
        if self.state['phase'] == 'write':
            self.write_phase()
        elif self.state['phase'] == 'update':
            self.update_phase()
        elif self.state['phase'] == 'notes':
            self.notes_phase()
        elif self.state['phase'] == 'revise':
            self.revise_phase()
        round_no = 0
        while not self.state['stop']:
            round_no += 1
            if not self.guard_source():
                break
            if (reason := self.halt_reason()):
                self.state['stop'] = reason
                break
            gaps = self.code_check()
            self.state['last_gaps'] = gaps
            if gaps:
                if self.stalled(gaps):
                    self.state['stop'] = 'the open problems did not change for two writer rounds'
                    break
                responses = self.work / f'gap-responses-{len(self.state["rounds"])}.json'
                self.session('writer', self.repair_prompt(gaps, responses), f'repair-{len(self.state["rounds"])}', 40, 250)
                try:
                    for a in json.loads(responses.read_text()):
                        gap = next((g for g in gaps if g['id'] == str(a.get('id'))), None)
                        if gap and gap['kind'] in WAIVABLE and a.get('action') == 'not_applicable' and a.get('reason'):
                            self.state['waived'][gap['id']] = {'text': gap['text'], 'reason': str(a['reason'])[:300]}
                except (OSError, ValueError, TypeError, AttributeError):
                    pass
                self.save()
                continue
            if self.state['phase'] == 'check':
                if not self.full_audit() and not self.state['findings'] and not self.halt_reason():
                    self.state['stop'] = f"audit sessions failed for {len(self.state['never_audited'])} records"
                continue
            claimed = [f for f in self.state['findings'] if f['status'] == 'claimed']
            if claimed and not self.halt_reason():
                self.verify([x for x in self.state.get('pending_verify', []) if x['id'] in {f['id'] for f in claimed}])
                continue
            open_findings = [f for f in self.state['findings'] if f['status'] == 'open']
            if not open_findings:
                if self.unaudited() and self.state.get('final_audits', 0) < FINAL_AUDITS and not self.halt_reason():
                    self.state['final_audits'] = self.state.get('final_audits', 0) + 1
                    self.state['phase'] = 'check'          # what the writer added or changed since
                    continue
                self.state['stop'] = 'checks clean and no audit finding open'
                break
            if self.stalled(gaps):
                self.state['stop'] = 'the open findings did not change for two writer rounds'
                break
            before = self.records()
            responses = self.work / f'responses-{len(self.state["rounds"])}.json'
            batch = sorted(open_findings, key=lambda f: f['record'])[:RESPOND_BATCH]     # nearby records together
            result = self.session('writer', self.respond_prompt([{k: f.get(k) for k in ('id', 'record', 'field', 'claim',
                                                                                           'verdict', 'source', 'correction',
                                                                                           'feedback')}
                                                                  for f in batch], responses),
                                  f'respond-{len(self.state["rounds"])}', 40, 250)
            if not self.guard_source():
                break
            if not (result['usd'] or result['tool_calls']):      # the findings keep their attempts; resume later
                self.state['stop'] = self.halt_reason() or f"{result['name']} did not reach the model"
                break
            to_verify = self.apply_responses(responses, before, {f['id'] for f in batch})
            self.state['pending_verify'] = to_verify
            if to_verify and not self.halt_reason():
                self.verify(to_verify)
        self.report()

    def report(self):
        findings = self.state['findings']
        summary = {
            'stop': self.state['stop'], 'usd': round(self.state['usd'], 2), 'update': self.state.get('update'),
            'active_minutes': round(self.state['active_seconds'] / 60),
            'rounds': [f"{r['name']}: {r['status']}, ${r['usd']}, {r['tool_calls']} calls, {r['seconds']}s" for r in self.state['rounds']],
            'findings': {s: sum(f['status'] == s for f in findings) for s in
                         ('fixed', 'fixed_unverified', 'disputed', 'declined', 'unresolved', 'open', 'claimed')},
            'findings_rejected_by_code': len(self.state['rejected']),
            'remaining_problems': [g['text'][:200] for g in self.state.get('last_gaps', [])],
            'waived_by_writer': list(self.state['waived'].values()),
            'never_audited': self.state.get('never_audited', []),
            'changed_after_audit': self.unaudited(),
            'deleted_after_audit': sorted(set(self.state['audited']) - set(self.hashes())),
            'for_the_user': [{k: f.get(k) for k in ('id', 'status', 'record', 'field', 'claim', 'source', 'dispute', 'declined', 'feedback')}
                             for f in findings if f['status'] in ('disputed', 'declined', 'unresolved', 'fixed_unverified', 'open')],
        }
        (self.work / 'report.yaml').write_text(yaml.safe_dump(summary, sort_keys=False, allow_unicode=True, width=110))
        self.save()
        print(yaml.safe_dump({k: summary[k] for k in ('stop', 'usd', 'active_minutes', 'findings')}, sort_keys=False))


    def reconsider_rejected(self) -> int:
        """Run the findings code rejected through its current rules again (after a fix to how it reads
        records or citations); continue with respond when any is accepted, even after a stop."""
        again = [r for r in self.state['rejected'] if r.get('reason') != 'not a finding']
        self.state['rejected'] = [r for r in self.state['rejected'] if r not in again]
        accepted = self.accept_findings([r['item'] for r in again], 'reconsidered')
        if accepted:
            self.state['phase'], self.state['stop'] = 'respond', None
        self.save()
        return len(accepted)


if __name__ == '__main__':
    run = Run(Path(sys.argv[1]))
    if '--reconsider-rejected' in sys.argv[2:]:
        print(f'{run.reconsider_rejected()} rejected findings accepted again')
    run.run()
