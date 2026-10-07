"""Generate a pipeline contract in code-controlled rounds (docs/DESIGN.md, "Generating a contract").

Every round is a fresh Magenta session that receives file paths and the current list of
problems, never an earlier conversation. Code decides what happens next:

  write -> check -> (repair -> check)* -> full audit -> (respond -> check -> audit changed)* -> stop

The writer may change only the contract; auditors get read-only tools and return JSON
findings that code verifies (the cited record and source line must exist). The writer
answers each finding: fixed (the record must change) or disputed (with a source citation).
Stop: no contract-caused check problems and every audit finding closed; or two writer rounds
without any change; or the token / time budget is spent. State lives in WORKDIR/state.json.

    python orchestrate_contract.py TASK.yaml

TASK.yaml: name, source, workdir, scope (text for the writer), real_files (optional: what the
writer may use to check against reality, as text), budget_tokens, budget_minutes,
auditors (parallel sessions), audit_entries_per_session.
"""
from __future__ import annotations

import concurrent.futures as futures
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[7]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
from checks import check_run                          # noqa: E402
from contract import Values, as_list                  # noqa: E402
from validate import compare_outputs, structure       # noqa: E402

GUIDE = ROOT / 'packages/iST/agents/processing/skills/process-dataset/references/write-contract.md'
IST = ROOT / 'scripts/ist'
WRITER_TOOLS = 'read,write,edit,bash,todo'
AUDITOR_TOOLS = 'read,grep,find,ls'
MAX_GAPS = 12
CONTRACT_DEFECT = re.compile(r'no value for|cannot evaluate|unresolved|not a declared|not declared|cannot resolve')


def now() -> float:
    return time.time()


class Run:
    def __init__(self, task_file: Path):
        self.task = yaml.safe_load(task_file.read_text())
        self.work = Path(self.task['workdir']).resolve()
        self.contract = self.work / 'contract'
        self.source = Path(self.task['source']).resolve()
        self.state_file = self.work / 'state.json'
        self.work.mkdir(parents=True, exist_ok=True)
        self.contract.mkdir(exist_ok=True)
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {
            'started': now(), 'rounds': [], 'findings': [], 'audited_hashes': {}, 'tokens': 0, 'stop': None}

    # ---------- bookkeeping
    def save(self):
        self.state_file.write_text(json.dumps(self.state, indent=1))

    def hashes(self) -> dict:
        return {str(p.relative_to(self.contract)): hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                for p in sorted(self.contract.rglob('*.yaml'))}

    def over_budget(self) -> str | None:
        if self.state['tokens'] > self.task.get('budget_tokens', 15_000_000):
            return 'token budget spent'
        if now() - self.state['started'] > 60 * self.task.get('budget_minutes', 150):
            return 'time budget spent'
        return None

    # ---------- sessions
    def session(self, role: str, prompt: str, folder: Path, minutes: int) -> dict:
        """Run one fresh Magenta session in `folder`; return its answer and token use."""
        folder.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "IST_FRESH_SESSION": "1", "IST_SESSION_SECONDS": str(minutes * 60),
               "IST_EGRESS_WRAPPER": os.environ.get("IST_INNER_EGRESS_WRAPPER", os.environ.get("IST_EGRESS_WRAPPER", "")),
               'IST_MAX_TOOL_CALLS': '400' if role == 'writer' else '150',
               'IST_AGENT_TOOLS': WRITER_TOOLS if role == 'writer' else AUDITOR_TOOLS}
        started = now()
        result = subprocess.run([str(IST), 'processing', prompt], cwd=folder, env=env,
                                capture_output=True, text=True, timeout=minutes * 60 + 600)
        sessions = sorted((folder / '.ist/sessions').glob('processing-*'), key=lambda p: p.stat().st_mtime)
        last = sessions[-1] if sessions else None
        tokens = calls = 0
        if last and (last / 'events.jsonl').exists():
            for line in (last / 'events.jsonl').read_text().splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'assistant_end':
                    u = event.get('usage') or {}
                    tokens += (u.get('input') or 0) + (u.get('cacheRead') or 0) + (u.get('output') or 0)
                elif event.get('type') == 'tool_execution_start':
                    calls += 1
        answer = (last / 'answer.md').read_text() if last and (last / 'answer.md').exists() else ''
        self.state['tokens'] += tokens
        return {'role': role, 'returncode': result.returncode, 'tokens': tokens, 'tool_calls': calls,
                'seconds': round(now() - started), 'answer': answer, 'folder': str(folder),
                'error': result.stderr[-400:] if result.returncode else ''}

    # ---------- code checks
    def code_check(self) -> list[dict]:
        """Problems the contract causes, as short gaps with stable ids."""
        errors, _, recs = structure(self.contract, self.source)
        gaps = [{'kind': 'structure', 'text': e} for e in errors]
        checks_file = self.work / 'checks.yaml'
        if not errors and checks_file.exists():
            spec = yaml.safe_load(checks_file.read_text()) or {}
            c = {'pipeline': recs['pipeline'], **{k: v for k, v in recs.items() if k != 'pipeline'}}
            files = {k: str((self.work / v).resolve()) for k, v in (spec.get('parameter_files') or {}).items()}
            try:
                report = check_run(c, self.task['name'], c['pipeline'].get('start'), files, None, str(self.source), None)
                for p in report['problems']:
                    if p['level'] == 'block' and CONTRACT_DEFECT.search(p['problem']):
                        gaps.append({'kind': 'check_run', 'text': f"{p['where']}: {p['problem']}"})
                if spec.get('outputs'):
                    values = Values(c, files, Values.units(c, files)[0])
                    for finding in compare_outputs(c, values, spec['outputs']):
                        if finding.startswith(('present but not described', 'predicted but absent')):
                            gaps.append({'kind': 'reality', 'text': finding})
            except Exception as error:                    # the contract cannot be used at all
                gaps.append({'kind': 'check_run', 'text': f'check_run failed: {type(error).__name__}: {error}'})
        for g in gaps:
            g['id'] = hashlib.sha256(g['text'].encode()).hexdigest()[:10]
        return gaps

    # ---------- prompts
    def write_task(self):
        (self.work / 'TASK.md').write_text(f"""# Task: write the contract for the pipeline in {self.source}

Follow {GUIDE} exactly. Write the contract, including its issues/, into {self.contract}.

Scope: {self.task['scope']}

{self.task.get('real_files', '')}

Also write {self.work}/checks.yaml naming what the check should use:
  parameter_files: {{<your data id>: <path>}}   # real parameter files given above, if any
  outputs: {{<your repeat id>: <instance>}}      # an earlier real output instance, if given

Check command:
  {ROOT}/.local/envs/mcp/bin/python {ROOT}/packages/iST/mcp/validate.py {self.contract} --source {self.source} [--config ID=PATH ...] [--outputs REPEAT=NAME]

You are inside a Slurm job: run the check directly, never through sbatch or srun. Do not run the
pipeline. Write only inside {self.work}. Finish with one paragraph: what you could not resolve.
""")

    def repair_prompt(self, gaps: list[dict], responses: Path) -> str:
        lines = '\n'.join(f"- {g['id']} [{g['kind']}] {g['text'][:300]}" for g in gaps[:MAX_GAPS])
        more = f'\n({len(gaps) - MAX_GAPS} more problems will be listed after these are fixed.)' if len(gaps) > MAX_GAPS else ''
        return (f"The contract in {self.contract} for the pipeline in {self.source} follows {GUIDE}. "
                f"The code check found these problems:\n{lines}{more}\n"
                f"Fix them in the contract files and run the check command in {self.work}/TASK.md to confirm. "
                f"Do not add records the source does not support just to silence a problem. If a problem "
                f"cannot be fixed honestly (outside the scope, a property of the data, a limit of the check), "
                f"say so instead. Write {responses} as a JSON array: "
                f"{{\"id\": \"<problem id>\", \"action\": \"fixed|not_applicable\", \"reason\": \"<one line>\"}}.")

    def apply_gap_responses(self, responses: Path):
        try:
            answers = json.loads(responses.read_text())
        except (OSError, ValueError):
            return
        waived = self.state.setdefault('waived', {})
        for a in answers if isinstance(answers, list) else []:
            if isinstance(a, dict) and a.get('action') == 'not_applicable' and a.get('reason'):
                waived[str(a.get('id'))] = str(a['reason'])[:300]

    def audit_prompt(self, records: list[str]) -> str:
        listing = '\n'.join(f'- {self.contract}/{r}' for r in records)
        return (f"You audit part of a pipeline contract against its source code. Format: {GUIDE}. "
                f"Source: {self.source}. Records to audit:\n{listing}\n"
                f"Check every factual claim in these records against the source: algorithm statements, "
                f"run lines, data locations/formats/layouts, parameter meanings/types/defaults/choices/where set, "
                f"known issues. A declared choice that crashes is not an error in a parameter record. "
                f"Report only real errors, unsupported claims, and facts an operator needs that are missing. "
                f"Reply with ONLY a JSON array, each item: {{\"record\": \"<kind>/<file>.yaml\", \"field\": \"...\", "
                f"\"claim\": \"<quoted or 'missing'>\", \"verdict\": \"wrong|unsupported|missing\", "
                f"\"source\": \"<path relative to source>:<line or line-line>\", \"correction\": \"...\"}}. "
                f"Every item must cite a source line you read. Reply [] if there is nothing.")

    def respond_prompt(self, open_findings: list[dict], responses: Path) -> str:
        path = self.work / 'open-findings.json'
        path.write_text(json.dumps(open_findings, indent=1))
        return (f"Independent auditors checked the contract in {self.contract} (format {GUIDE}) against the source "
                f"in {self.source}. Their verified findings are in {path}. For each finding read the cited source, "
                f"then either fix the contract or dispute the finding with a source citation of your own. "
                f"Problems found by reading that would make a run fail or mislead belong in issues/. "
                f"Write {responses} as a JSON array: {{\"id\": ..., \"action\": \"fixed|disputed\", "
                f"\"source\": \"<path:line, required when disputed>\", \"note\": \"<one line>\"}}. "
                f"Run the check command in {self.work}/TASK.md before finishing.")

    # ---------- audit
    def audit_units(self, only: set[str] | None) -> list[list[str]]:
        """Groups of record files, one group per auditor session, grouped by entry."""
        _, _, recs = structure(self.contract, None)
        assigned, units = set(), []
        for eid, entry in recs['entries'].items():
            files = [f'entries/{eid}.yaml']
            files += [f'data/{d}.yaml' for d in as_list(entry.get('reads')) + as_list(entry.get('writes'))]
            files += [f'params/{p}.yaml' for p in as_list(entry.get('params'))]
            files = [f for f in dict.fromkeys(files) if f not in assigned and (self.contract / f).exists()]
            assigned.update(files)
            units.append(files)
        rest = ['pipeline.yaml'] + [str(p.relative_to(self.contract)) for k in ('workflows', 'rules', 'issues', 'data', 'params')
                                    for p in sorted((self.contract / k).glob('*.yaml'))]
        units.append([f for f in rest if f not in assigned])
        if only is not None:
            units = [[f for f in u if f in only] for u in units]
        units = [u for u in units if u]
        size = self.task.get('audit_entries_per_session', 3)
        groups = []
        for i in range(0, len(units), size):
            groups.append([f for u in units[i:i + size] for f in u])
        return groups

    def verify_finding(self, item: dict) -> bool:
        if not isinstance(item, dict) or item.get('verdict') not in ('wrong', 'unsupported', 'missing'):
            return False
        record = str(item.get('record', '')).removeprefix(str(self.contract) + '/')
        if not (self.contract / record).exists() and not (self.contract / f'{record}.yaml').exists():
            return False
        match = re.fullmatch(r'(.+?):(\d+)(?:-(\d+))?', str(item.get('source', '')).strip())
        if not match:
            return False
        path = self.source / match.group(1).removeprefix(str(self.source) + '/')
        try:
            lines = path.read_text(errors='replace').count('\n') + 1
        except OSError:
            return False
        return int(match.group(2)) <= lines

    def audit(self, round_no: int, only: set[str] | None) -> list[dict]:
        groups = self.audit_units(only)
        new = []
        with futures.ThreadPoolExecutor(max_workers=self.task.get('auditors', 4)) as pool:
            jobs = {pool.submit(self.session, 'auditor', self.audit_prompt(g),
                                self.work / f'sessions/audit-{round_no}-{i}', 30): i for i, g in enumerate(groups)}
            for job in futures.as_completed(jobs):
                result = job.result()
                text = result.pop('answer')
                start, end = text.find('['), text.rfind(']')
                try:
                    items = json.loads(text[start:end + 1]) if start >= 0 else []
                except ValueError:
                    items = []
                kept = [i for i in items if self.verify_finding(i)]
                result.update({'returned': len(items), 'verified': len(kept)})
                self.state['rounds'].append({'round': round_no, 'action': 'audit', **result})
                for item in kept:
                    item.update({'id': f'A{round_no}-{len(self.state["findings"]) + len(new) + 1}',
                                 'round': round_no, 'status': 'open'})
                    new.append(item)
        self.state['findings'] += new
        self.state['audited_hashes'] = self.hashes()
        return new

    def apply_responses(self, responses: Path, before: dict):
        try:
            answers = {a['id']: a for a in json.loads(responses.read_text())}
        except (OSError, ValueError, KeyError, TypeError):
            answers = {}
        after = self.hashes()
        for f in self.state['findings']:
            if f['status'] != 'open' or f['id'] not in answers:
                continue
            a = answers[f['id']]
            record = str(f['record']).removeprefix(str(self.contract) + '/')
            if a.get('action') == 'fixed' and before.get(record) != after.get(record):
                f['status'] = 'fixed'
            elif a.get('action') == 'disputed' and self.verify_finding({**f, 'source': a.get('source', '')}):
                f['status'], f['dispute'] = 'disputed', {'source': a.get('source'), 'note': a.get('note')}
            f.setdefault('attempts', 0)
            f['attempts'] += 1
            if f['status'] == 'open' and f['attempts'] >= 2:
                f['status'] = 'unresolved'          # left for the user

    # ---------- main loop
    def run(self):
        round_no = len(self.state['rounds'])
        if round_no == 0:
            self.write_task()
            r = self.session('writer', f'Read {self.work}/TASK.md and do it.', self.work / 'sessions/write-1', 75)
            self.state['rounds'].append({'round': 1, 'action': 'write', **r}); self.save()
        unchanged = 0
        while True:
            round_no = max(r['round'] for r in self.state['rounds']) + 1
            if (reason := self.over_budget()):
                self.state['stop'] = reason; break
            found_gaps = self.code_check()
            gaps = [g for g in found_gaps if g['id'] not in self.state.get('waived', {})]
            self.state['last_gaps'] = gaps
            before = self.hashes()
            if gaps:
                responses = self.work / f'gap-responses-{round_no}.json'
                r = self.session('writer', self.repair_prompt(gaps, responses), self.work / f'sessions/repair-{round_no}', 40)
                self.apply_gap_responses(responses)
                action = 'repair'
            elif not any(x['action'] == 'audit' for x in self.state['rounds']):
                found = self.audit(round_no, None); self.save()
                if not found:
                    self.state['stop'] = 'checks clean and the full audit found nothing'; break
                continue
            elif (open_f := [f for f in self.state['findings'] if f['status'] == 'open']):
                responses = self.work / f'responses-{round_no}.json'
                r = self.session('writer', self.respond_prompt(open_f, responses), self.work / f'sessions/respond-{round_no}', 40)
                action = 'respond'
                self.apply_responses(responses, before)
            else:
                changed = {k for k, v in self.hashes().items() if self.state['audited_hashes'].get(k) != v}
                audits = len({x['round'] for x in self.state['rounds'] if x['action'] == 'audit'})
                if changed and audits >= self.task.get('max_audits', 3):
                    self.state['stop'] = 'audit limit reached; changed records left unaudited'; break
                if not changed:
                    self.state['stop'] = 'checks clean and every audit finding closed'; break
                found = self.audit(round_no, changed); self.save()
                if not found:
                    self.state['stop'] = 'checks clean, every finding closed, changed records re-audited clean'; break
                continue
            self.state['rounds'].append({'round': round_no, 'action': action, 'gaps': len(gaps), **r})
            unchanged = unchanged + 1 if self.hashes() == before else 0
            self.save()
            if unchanged >= 2:
                self.state['stop'] = 'two writer rounds without any change'; break
        self.state['finished'] = now()
        self.save()
        summary = {'stop': self.state['stop'], 'tokens': self.state['tokens'],
                   'minutes': round((self.state['finished'] - self.state['started']) / 60),
                   'rounds': [(r['round'], r['action'], r.get('tokens')) for r in self.state['rounds']],
                   'findings': {s: sum(f['status'] == s for f in self.state['findings'])
                                for s in ('fixed', 'disputed', 'unresolved', 'open')},
                   'remaining_gaps': [g['text'][:200] for g in self.state.get('last_gaps', [])],
                   'waived_by_writer': self.state.get('waived', {}),
                   'unresolved_findings': [{k: f.get(k) for k in ('id', 'record', 'claim', 'verdict', 'source')}
                                           for f in self.state['findings'] if f['status'] in ('unresolved', 'open')],
                   'disputed_findings': [{k: f.get(k) for k in ('id', 'record', 'claim', 'source', 'dispute')}
                                         for f in self.state['findings'] if f['status'] == 'disputed']}
        (self.work / 'report.yaml').write_text(yaml.safe_dump(summary, sort_keys=False, allow_unicode=True, width=110))
        print(yaml.safe_dump(summary, sort_keys=False, allow_unicode=True, width=110))


if __name__ == '__main__':
    Run(Path(sys.argv[1])).run()
