"""Control flow of the contract-generation orchestrator, with a scripted fake host (no model)."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/iST/generation'))
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))

FAKE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    """Fake `ist generating PROMPT`: acts by the round named in the prompt."""
    import json, os, re, sys, time
    from pathlib import Path
    import yaml
    if os.environ.get('FAKE_DOWN'):
        sys.exit(1)                                # no session starts: the model cannot be reached
    prompt = sys.argv[2]
    if os.environ.get('FAKE_RESPOND_DOWN') and 'Independent auditors checked the contract' in prompt:
        sys.exit(1)                                # the writer's answer never reaches the model
    work = Path(os.environ['FAKE_WORK'])
    contract = work / 'contract'
    session = Path.cwd() / '.ist/sessions' / f'{sys.argv[1]}-{time.time_ns()}'
    session.mkdir(parents=True)
    def put(rel, rec):
        (contract / rel).parent.mkdir(parents=True, exist_ok=True)
        (contract / rel).write_text(yaml.safe_dump(rec, sort_keys=False))
    answer = 'done'
    if os.environ.get('FAKE_PROMPTS'):
        (Path(os.environ['FAKE_PROMPTS']) / f'{time.time_ns()}.txt').write_text(prompt)
    if 'This round: write pipeline.yaml' in prompt:
        put('pipeline.yaml', {'format': '2.0', 'id': 'toy', 'name': 'toy', 'purpose': 'count', 'source': {'repository': 'x'},
                              'start': 'all'})
        put('entries/count.yaml', {'id': 'count', 'file': 'count.sh', 'kind': 'script', 'run': 'bash count.sh {threshold}'})
        put('workflows/all.yaml', {'id': 'all', 'goal': 'count', 'launch': ['count'], 'steps': [{'entry': 'count'}]})
        spec = {'parameter_files': {'settings': os.environ['FAKE_SETTINGS']}}
        if os.environ.get('FAKE_VALUES'):
            spec['values'] = {'threshold': 7}            # hides what the parameter file says
        (work / 'checks.yaml').write_text(yaml.safe_dump(spec))
        if os.environ.get('FAKE_SHARED'):
            put('entries/count_part.yaml', {'id': 'count_part', 'file': 'count.sh', 'kind': 'command'})
    elif 'The skeleton has entries that share a file' in prompt:
        (contract / 'entries/count_part.yaml').unlink()
    elif 'This round: complete these entries' in prompt:
        rec = yaml.safe_load((contract / 'entries/count.yaml').read_text())
        rec.update({'reads': ['settings'], 'writes': ['counts'], 'params': ['threshold'],
                    'steps': [{'title': 'count', 'algorithm': 'Counts lines above the threshold of 10.'}]})
        put('entries/count.yaml', rec)
        put('data/settings.yaml', {'id': 'settings', 'meaning': 'settings', 'location': {'file': '{settings}'}})
        put('data/counts.yaml', {'id': 'counts', 'meaning': 'counts', 'location': {'file': 'counts.txt'}})
        put('params/threshold.yaml', {'id': 'threshold', 'meaning': 'minimum value counted', 'type': 'int',
                                      'set_in': {'file': 'settings', 'at': '$.threshold'}})
    elif 'This round: update entries' in prompt:
        rec = yaml.safe_load((contract / 'entries/count.yaml').read_text())
        rec['steps'][0]['algorithm'] = 'Counts lines at or above twice the threshold.'
        put('entries/count.yaml', rec)
    elif 'This round: (1) known issues whose cited lines changed' in prompt:
        pass
    elif 'This contract was converted mechanically' in prompt:
        rec = yaml.safe_load((contract / 'pipeline.yaml').read_text())
        rec['configuration'] = 'One run is the settings file; nothing else is read (count.sh:2).'
        put('pipeline.yaml', rec)
    elif 'You audit part of a pipeline contract' in prompt and os.environ.get('FAKE_PROMPTS'):
        answer = '[]'
    elif 'This round: write issues/' in prompt:
        if os.environ.get('FAKE_STRICT'):
            put('issues/strict.yaml', {'id': 'strict', 'about': ['params/threshold'], 'severity': 'blocking',
                                       'source': 'count.sh:2', 'what': 'assumed to fail below 5',
                                       'check': {'kind': 'at_least', 'param': 'threshold', 'min': 5}})
        if os.environ.get('FAKE_ISSUE'):
            put('issues/low_threshold.yaml', {'id': 'low_threshold', 'about': ['params/threshold'], 'severity': 'blocking',
                                              'source': 'count.sh:2', 'what': 'a threshold below 1 counts every line'})
    elif 'The code check found' in prompt and '[check] issues/low_threshold' in prompt:
        rec = yaml.safe_load((contract / 'issues/low_threshold.yaml').read_text())
        rec['check'] = {'kind': 'at_least', 'param': 'threshold', 'min': 1}
        put('issues/low_threshold.yaml', rec)
    elif 'You audit part of a pipeline contract' in prompt and os.environ.get('FAKE_AUDIT_PARTIAL'):
        records = re.findall(r'^- \S+/contract/(\S+)$', prompt, re.M)
        if 'not_audited' not in os.environ.get('IST_WRAP_UP_MESSAGE', ''):
            answer = 'no wrap-up message'                  # not an answer: the test fails
        elif len(records) > 1:                             # ran out of tool calls with the last record left
            answer = json.dumps([{'not_audited': [records[-1]]}])
        else:
            answer = '[]'
    elif 'You audit part of a pipeline contract' in prompt and os.environ.get('FAKE_AUDIT_CAP') \
            and len(re.findall(r'^- \S+/contract/', prompt, re.M)) > 2:
        (session / 'events.jsonl').write_text(json.dumps({'event': 'assistant_end', 'usage': {'cost': {'total': 0.01}}}))
        (session / 'receipt.json').write_text(json.dumps({'status': 'failed'})); sys.exit(1)   # hit the hard limit
    elif 'You audit part of a pipeline contract' in prompt and os.environ.get('FAKE_AUDIT_CAP'):
        answer = '[]'
    elif 'You audit part of a pipeline contract' in prompt and os.environ.get('FAKE_AUDIT_FAIL'):
        (session / 'events.jsonl').write_text(json.dumps({'event': 'assistant_end', 'usage': {'cost': {'total': 0.01}}}))
        (session / 'receipt.json').write_text(json.dumps({'status': 'failed'})); sys.exit(1)   # reached the model, then failed
    elif 'You audit part of a pipeline contract' in prompt:
        if 'entries/count.yaml' in prompt and os.environ.get('FAKE_NEW_ISSUE'):
            answer = json.dumps([{'record': 'params/threshold.yaml', 'field': 'issues', 'claim': 'missing',
                                  'verdict': 'missing', 'source': 'count.sh:2', 'correction': 'threshold 0 counts all'}])
        elif 'entries/count.yaml' in prompt:
            answer = json.dumps([{'record': 'entries/count.yaml', 'field': 'steps[0].algorithm',
                                  'claim': 'Counts lines above the threshold of 10.', 'verdict': 'wrong',
                                  'source': 'count.sh:1-1,2', 'correction': 'counts lines at or above the threshold'},
                                 {'record': 'entries/count.yaml', 'field': 'run', 'claim': 'x', 'verdict': 'wrong',
                                  'source': '../outside.txt:1', 'correction': 'bogus citation'}])
        else:
            answer = '[]'
    elif 'Independent auditors checked the contract' in prompt and os.environ.get('FAKE_FIX_NOCHANGE'):
        out = re.search(r'Write (\S+responses-\d+\.json)', prompt).group(1)
        findings = json.loads(Path(re.search(r'are in (\S+open-findings\.json)', prompt).group(1)).read_text())
        Path(out).write_text(json.dumps([{'id': f['id'], 'action': 'fixed', 'note': 'trust me'} for f in findings]))
    elif 'Independent auditors checked the contract' in prompt and os.environ.get('FAKE_NEW_ISSUE'):
        put('issues/zero_threshold_counts_all.yaml', {'id': 'zero_threshold_counts_all', 'about': ['params/threshold'],
                                                      'severity': 'minor', 'source': 'count.sh:2', 'what': 'threshold 0 counts every line'})
        out = re.search(r'Write (\S+responses-\d+\.json)', prompt).group(1)
        findings = json.loads(Path(re.search(r'are in (\S+open-findings\.json)', prompt).group(1)).read_text())
        Path(out).write_text(json.dumps([{'id': f['id'], 'action': 'fixed', 'note': 'added the issue'} for f in findings]))
    elif 'Independent auditors checked the contract' in prompt:
        rec = yaml.safe_load((contract / 'entries/count.yaml').read_text())
        rec['steps'][0]['algorithm'] = 'Counts lines at or above the threshold.'
        put('entries/count.yaml', rec)
        if os.environ.get('FAKE_EXTRA'):                   # a record no finding is about
            put('issues/extra.yaml', {'id': 'extra', 'about': ['data/counts'], 'severity': 'minor', 'source': 'count.sh:2',
                                      'what': 'counts.txt is overwritten by every run'})
        out = re.search(r'Write (\S+responses-\d+\.json)', prompt).group(1)
        findings = json.loads(Path(re.search(r'are in (\S+open-findings\.json)', prompt).group(1)).read_text())
        Path(out).write_text(json.dumps([{'id': f['id'], 'action': 'fixed', 'note': 'changed to >='} for f in findings]))
    elif 'A writer changed a pipeline contract' in prompt:
        items = json.loads(Path(re.search(r'(\S+verify-input\.json)', prompt).group(1)).read_text())
        answer = json.dumps([{'id': i['id'], 'resolved': '>=' in i['writer_note'] or 'issue' in i['writer_note'],
                              'reason': 'matches line 2'} for i in items])
    (session / 'answer.md').write_text(answer)
    (session / 'receipt.json').write_text(json.dumps({'status': 'completed'}))
    (session / 'events.jsonl').write_text(json.dumps({'event': 'assistant_end', 'usage': {'input': 10, 'output': 5,
                                                      'cost': {'total': 0.01}}}) + '\n')
''').lstrip()


class Orchestrator(unittest.TestCase):
    def test_full_path_write_check_audit_respond_verify(self):
        report = self.setup_run()
        work = Path(os.environ['FAKE_WORK'])
        state = json.loads((work / 'state.json').read_text())
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)
        self.assertEqual(report['findings']['fixed'], 1)
        self.assertEqual(report['findings_rejected_by_code'], 1)            # the citation outside the tree
        names = [r['name'] for r in state['rounds']]
        self.assertEqual(names[:3], ['write-skeleton', 'write-group-1', 'write-issues'])
        self.assertTrue(any(n.startswith('audit-') for n in names) and any(n.startswith('verify-') for n in names))
        last_verify = max(i for i, n in enumerate(names) if n.startswith('verify-'))
        self.assertFalse(any(n.startswith('audit-') for n in names[last_verify:]), names)   # the verifier saw the fix

    def test_records_written_while_answering_are_audited_before_stopping(self):
        report = self.setup_run(FAKE_EXTRA='1')
        names = [r['name'] for r in json.loads((Path(os.environ['FAKE_WORK']) / 'state.json').read_text())['rounds']]
        last_verify = max(i for i, n in enumerate(names) if n.startswith('verify-'))
        self.assertTrue(any(n.startswith('audit-') for n in names[last_verify:]), names)
        self.assertEqual(report['findings']['fixed'], 1, report)       # the verified record is not audited again
        self.assertEqual(report['changed_after_audit'], [], report)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)

    def setup_run(self, fields=None, **env):
        tmp = Path(tempfile.mkdtemp())
        source = tmp / 'native'
        source.mkdir()
        (source / 'count.sh').write_text('#!/bin/bash\nawk -v t="$1" \'$1 >= t\' data.txt | wc -l > counts.txt\n')
        subprocess.run(['git', 'init', '-q', str(source)], check=True)
        subprocess.run(['git', '-C', str(source), '-c', 'user.email=t@t', '-c', 'user.name=t', 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(source), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'x'], check=True)
        settings = tmp / 'settings.yaml'
        settings.write_text('threshold: 3\n')
        fake = tmp / 'fake-ist'
        fake.write_text(f'#!{sys.executable}\n' + FAKE)
        fake.chmod(0o755)
        work = tmp / 'work'
        task = tmp / 'task.yaml'
        task.write_text(yaml.safe_dump({'name': 'toy', 'source': str(source), 'workdir': str(work), 'scope': 'count.sh',
                                        'parameter_files': [{'path': str(settings), 'describes': 'settings'}],
                                        'budget_usd': 5, 'budget_minutes': 30, 'auditors': 2, **(fields or {})}))
        for key in ('FAKE_AUDIT_FAIL', 'FAKE_AUDIT_PARTIAL', 'FAKE_AUDIT_CAP', 'FAKE_FIX_NOCHANGE', 'FAKE_DOWN', 'FAKE_SHARED',
                    'FAKE_ISSUE', 'FAKE_STRICT', 'FAKE_NEW_ISSUE', 'FAKE_PROMPTS', 'FAKE_VALUES', 'FAKE_EXTRA',
                    'FAKE_RESPOND_DOWN'):
            os.environ.pop(key, None)
        os.environ.update({'IST_ORCH_IST': str(fake), 'FAKE_WORK': str(work), 'FAKE_SETTINGS': str(settings), **env})
        from orchestrate_contract import Run
        Run(task).run()
        return yaml.safe_load((work / 'report.yaml').read_text())

    def test_checks_may_not_give_values_the_parameter_files_set(self):
        report = self.setup_run(FAKE_VALUES='1')
        self.assertTrue(any('checks.yaml values sets threshold' in p for p in report['remaining_problems']), report)

    def test_a_converted_contract_gets_its_notes_and_only_they_are_audited(self):
        tmp = Path(tempfile.mkdtemp())
        source = tmp / 'native'
        source.mkdir()
        git = ['git', '-C', str(source), '-c', 'user.email=t@t', '-c', 'user.name=t']
        (source / 'count.sh').write_text('#!/bin/bash\nawk -v t="$1" \'$1 >= t\' data.txt | wc -l > counts.txt\n')
        subprocess.run(['git', 'init', '-q', str(source)], check=True)
        subprocess.run(git + ['add', '.'], check=True)
        subprocess.run(git + ['commit', '-qm', 'one'], check=True)
        revision = subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        contract, settings = tmp / 'converted', tmp / 'settings.yaml'
        settings.write_text('threshold: 3\n')
        records = {
            'pipeline.yaml': {'format': '2.0', 'id': 'toy', 'name': 'toy', 'purpose': 'count', 'start': 'all',
                              'source': {'repository': 'x', 'revision': revision}},
            'entries/count.yaml': {'id': 'count', 'file': 'count.sh', 'kind': 'script', 'run': 'bash count.sh {threshold}',
                                   'reads': ['settings'], 'writes': ['counts'], 'params': ['threshold'],
                                   'steps': [{'title': 'count', 'algorithm': 'Counts lines at or above the threshold.'}]},
            'workflows/all.yaml': {'id': 'all', 'goal': 'count', 'launch': ['count'], 'steps': [{'entry': 'count'}]},
            'data/settings.yaml': {'id': 'settings', 'meaning': 'settings', 'location': {'file': '{settings}'}},
            'data/counts.yaml': {'id': 'counts', 'meaning': 'counts', 'location': {'file': 'counts.txt'}},
            'params/threshold.yaml': {'id': 'threshold', 'meaning': 'minimum value counted', 'type': 'int',
                                      'set_in': {'file': 'settings', 'at': '$.threshold'}},
        }
        for name, record in records.items():
            (contract / name).parent.mkdir(parents=True, exist_ok=True)
            (contract / name).write_text(yaml.safe_dump(record, sort_keys=False))
        checks = tmp / 'checks.yaml'
        checks.write_text(yaml.safe_dump({'parameter_files': {'settings': str(settings)}}))
        fake = tmp / 'fake-ist'
        fake.write_text(f'#!{sys.executable}\n' + FAKE)
        fake.chmod(0o755)
        work, prompts = tmp / 'work', tmp / 'prompts'
        prompts.mkdir()
        task = tmp / 'task.yaml'
        task.write_text(yaml.safe_dump({'name': 'toy', 'source': str(source), 'workdir': str(work), 'scope': 'count.sh',
                                        'parameter_files': [{'path': str(settings), 'describes': 'settings'}],
                                        'convert_from': str(contract), 'update_checks': str(checks),
                                        'budget_usd': 5, 'budget_minutes': 30, 'auditors': 2}))
        for key in ('FAKE_AUDIT_FAIL', 'FAKE_FIX_NOCHANGE', 'FAKE_DOWN', 'FAKE_SHARED', 'FAKE_ISSUE', 'FAKE_STRICT',
                    'FAKE_NEW_ISSUE', 'FAKE_VALUES', 'FAKE_AUDIT_PARTIAL', 'FAKE_AUDIT_CAP'):
            os.environ.pop(key, None)
        os.environ.update({'IST_ORCH_IST': str(fake), 'FAKE_WORK': str(work), 'FAKE_SETTINGS': str(settings),
                           'FAKE_PROMPTS': str(prompts)})
        try:
            from orchestrate_contract import Run
            Run(task).run()
        finally:
            os.environ.pop('FAKE_PROMPTS')
        report = yaml.safe_load((work / 'report.yaml').read_text())
        self.assertEqual(report['rounds'][0].split(':')[0], 'write-notes', report)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)
        self.assertIn('configuration', yaml.safe_load((work / 'contract/pipeline.yaml').read_text()))
        audits = [p.read_text() for p in prompts.iterdir() if 'You audit part' in p.read_text()]
        self.assertTrue(audits and all('pipeline.yaml' in a for a in audits), audits)
        self.assertFalse(any('params/threshold.yaml' in a for a in audits))     # unchanged: stays audited

    def test_findings_about_pipeline_yaml_and_several_points_of_one_field_are_kept(self):
        from orchestrate_contract import Run
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'contract').mkdir()
        (tmp / 'contract/pipeline.yaml').write_text('id: toy\nconfiguration: one run is one file\n')
        (tmp / 'src').mkdir()
        (tmp / 'src/a.txt').write_text('a\nb\nc\n')
        run = Run.__new__(Run)
        run.contract, run.source, run.state = tmp / 'contract', tmp / 'src', {'findings': [], 'rejected': []}
        items = [{'record': 'pipeline/pipeline.yaml', 'field': 'configuration', 'claim': 'one run is one file',
                  'verdict': 'wrong', 'source': 'a.txt:1', 'correction': 'a run may also be given inline'},
                 {'record': 'pipeline', 'field': 'configuration', 'claim': 'missing', 'verdict': 'missing',
                  'source': 'a.txt:2', 'correction': 'say that file inputs cannot come from the JSON'},
                 {'record': 'pipeline.yaml', 'field': 'configuration', 'claim': 'missing', 'verdict': 'missing',
                  'source': 'a.txt:3', 'correction': 'say that a second input is required for sorting'}]
        self.assertEqual(len(run.accept_findings(items, 'audit')), 3, run.state['rejected'])
        self.assertTrue(all(f['record'] == 'pipeline.yaml' for f in run.state['findings']))

    def test_failed_audit_is_not_clean(self):
        report = self.setup_run(FAKE_AUDIT_FAIL='1')
        self.assertTrue(report['stop'].startswith('audit sessions failed'), report['stop'])
        self.assertTrue(report['never_audited'])

    def test_records_an_auditor_did_not_finish_are_audited_again(self):
        report = self.setup_run(FAKE_AUDIT_PARTIAL='1')
        self.assertEqual(report['never_audited'], [], report)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)
        self.assertTrue(any(r.startswith('audit-0-try2') for r in report['rounds']), report['rounds'])

    def test_a_group_without_answer_is_split(self):
        report = self.setup_run(FAKE_AUDIT_CAP='1')
        self.assertEqual(report['never_audited'], [], report)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)
        self.assertTrue(any(r.startswith('audit-') and 'try2' in r.split(':')[0] for r in report['rounds']), report['rounds'])

    def test_fix_without_change_ends_unresolved(self):
        report = self.setup_run(FAKE_FIX_NOCHANGE='1')
        self.assertEqual(report['findings']['unresolved'], 1, report)
        self.assertIn('neither', report['for_the_user'][0]['feedback'])


    def test_no_session_starts_after_the_budget(self):
        report = self.setup_run({'budget_usd': 0.015})                # each fake session costs $0.01
        work = Path(os.environ['FAKE_WORK'])
        names = [r['name'] for r in json.loads((work / 'state.json').read_text())['rounds']]
        self.assertEqual(names, ['write-skeleton', 'write-group-1'])
        self.assertTrue(report['stop'].startswith('budget'), report['stop'])

    def test_an_unreached_answer_leaves_the_findings_open(self):
        report = self.setup_run(FAKE_RESPOND_DOWN='1')
        self.assertIn('did not reach the model', report['stop'])
        self.assertEqual((report['findings']['open'], report['findings']['unresolved']), (1, 0), report)

    def test_unreachable_model_stops_the_run(self):
        report = self.setup_run(FAKE_DOWN='1')
        self.assertIn('did not reach the model', report['stop'])
        self.assertEqual(sum(r.startswith('write-skeleton') for r in report['rounds']), 2)   # tried once more

    def test_entries_sharing_a_file_are_merged_before_writing(self):
        report = self.setup_run(FAKE_SHARED='1')
        names = [r.split(':')[0] for r in report['rounds']]
        self.assertEqual(names[:3], ['write-skeleton', 'write-skeleton-regroup', 'write-group-1'])
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)

    def test_blocking_issue_without_check_is_sent_back(self):
        report = self.setup_run(FAKE_ISSUE='1')
        names = [r.split(':')[0] for r in report['rounds']]
        self.assertIn('repair-3', names)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)

    def test_check_refusing_a_completed_run_is_a_problem(self):
        report = self.setup_run({'known_good': True}, FAKE_STRICT='1')        # settings has threshold 3
        self.assertTrue(any('refuses settings that work' in t for t in report['remaining_problems']), report)
        report = self.setup_run(FAKE_STRICT='1')
        self.assertFalse(any('refuses settings that work' in t for t in report['remaining_problems']), report)

    def test_missing_issue_is_fixed_by_an_issue_about_the_record(self):
        report = self.setup_run(FAKE_NEW_ISSUE='1')
        self.assertEqual(report['findings']['fixed'], 1, report)

    def test_update_rewrites_and_audits_only_what_changed(self):
        tmp = Path(tempfile.mkdtemp())
        source = tmp / 'native'
        source.mkdir()
        git = ['git', '-C', str(source), '-c', 'user.email=t@t', '-c', 'user.name=t']
        (source / 'count.sh').write_text('#!/bin/bash\nawk -v t="$1" \'$1 >= t\' data.txt | wc -l > counts.txt\n')
        subprocess.run(['git', 'init', '-q', str(source)], check=True)
        subprocess.run(git + ['add', '.'], check=True)
        subprocess.run(git + ['commit', '-qm', 'old'], check=True)
        old = subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        contract = tmp / 'old-contract'
        settings = tmp / 'settings.yaml'
        settings.write_text('threshold: 3\n')
        records = {
            'pipeline.yaml': {'format': '2.0', 'id': 'toy', 'name': 'toy', 'purpose': 'count', 'start': 'all',
                              'source': {'repository': 'x', 'revision': old}},
            'entries/count.yaml': {'id': 'count', 'file': 'count.sh', 'kind': 'script', 'run': 'bash count.sh {threshold}',
                                   'reads': ['settings'], 'writes': ['counts'], 'params': ['threshold'],
                                   'steps': [{'title': 'count', 'algorithm': 'Counts lines at or above the threshold.'}]},
            'workflows/all.yaml': {'id': 'all', 'goal': 'count', 'launch': ['count'], 'steps': [{'entry': 'count'}]},
            'data/settings.yaml': {'id': 'settings', 'meaning': 'settings', 'location': {'file': '{settings}'}},
            'data/counts.yaml': {'id': 'counts', 'meaning': 'counts', 'location': {'file': 'counts.txt'}},
            'params/threshold.yaml': {'id': 'threshold', 'meaning': 'minimum value counted', 'type': 'int',
                                      'set_in': {'file': 'settings', 'at': '$.threshold'}},
        }
        for name, record in records.items():
            (contract / name).parent.mkdir(parents=True, exist_ok=True)
            (contract / name).write_text(yaml.safe_dump(record, sort_keys=False))
        (source / 'count.sh').write_text('#!/bin/bash\nawk -v t="$(( $1 * 2 ))" \'$1 >= t\' data.txt | wc -l > counts.txt\n')
        subprocess.run(git + ['commit', '-qam', 'new'], check=True)
        checks = tmp / 'checks.yaml'
        checks.write_text(yaml.safe_dump({'parameter_files': {'settings': str(settings)}}))
        fake = tmp / 'fake-ist'
        fake.write_text(f'#!{sys.executable}\n' + FAKE)
        fake.chmod(0o755)
        work, prompts = tmp / 'work', tmp / 'prompts'
        prompts.mkdir()
        task = tmp / 'task.yaml'
        task.write_text(yaml.safe_dump({'name': 'toy', 'source': str(source), 'workdir': str(work), 'scope': 'count.sh',
                                        'parameter_files': [{'path': str(settings), 'describes': 'settings'}],
                                        'update_from': str(contract), 'update_checks': str(checks),
                                        'budget_usd': 5, 'budget_minutes': 30, 'auditors': 2}))
        for key in ('FAKE_AUDIT_FAIL', 'FAKE_FIX_NOCHANGE', 'FAKE_DOWN', 'FAKE_SHARED', 'FAKE_ISSUE', 'FAKE_STRICT', 'FAKE_NEW_ISSUE'):
            os.environ.pop(key, None)
        os.environ.update({'IST_ORCH_IST': str(fake), 'FAKE_WORK': str(work), 'FAKE_SETTINGS': str(settings),
                           'FAKE_PROMPTS': str(prompts)})
        try:
            from orchestrate_contract import Run
            Run(task).run()
        finally:
            os.environ.pop('FAKE_PROMPTS')
        report = yaml.safe_load((work / 'report.yaml').read_text())
        names = [r.split(':')[0] for r in report['rounds']]
        self.assertEqual(names[:2], ['update-group-1', 'update-issues'], report)
        self.assertEqual(report['stop'], 'checks clean and no audit finding open', report)
        audits = [p.read_text() for p in prompts.iterdir() if 'You audit part' in p.read_text()]
        self.assertEqual(len(audits), 1)
        self.assertIn('entries/count.yaml', audits[0])
        self.assertNotIn('params/threshold.yaml', audits[0])                 # unchanged: stays audited
        new = subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        self.assertEqual(yaml.safe_load((work / 'contract/pipeline.yaml').read_text())['source']['revision'], new)

    def test_per_stage_settings_are_found(self):
        from validate import per_entry_families
        params = {f'{s}_{k}': {'set_in': {'file': 'cfg', 'at': f'$.{s}_{k}'}}
                  for s in ('gr', 'ls', 'gd', 'lr_fov', 'ash') for k in ('partition', 'cpus')}
        params.update({f'{p}_dir': {'set_in': {'file': 'cfg', 'at': f'$.{p}_dir'}} for p in ('fiji', 'out', 'atlas', 'tmp', 'log')})
        self.assertEqual([s for s, _ in per_entry_families(params)], ['cpus', 'partition'])


if __name__ == '__main__':
    unittest.main()
