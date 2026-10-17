"""Processor MCP tools on small synthetic pipelines (no scheduler needed)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages/iST/mcp'))
from checks import check_run          # noqa: E402
from contract import ContractError, Values, load  # noqa: E402
from runs import run_progress, start_run   # noqa: E402
from validate import structure        # noqa: E402

TOY = {
    'pipeline.yaml': {'format': '1.1', 'id': 'toy', 'name': 'toy', 'purpose': 'test', 'source': {'repository': 'local'},
                      'start': 'all', 'repeats': {'item': {'meaning': 'one item', 'listed_by': {'range': [1, 3]}}}},
    'entries/make.yaml': {'id': 'make', 'file': 'make.sh', 'kind': 'script',
                          'run': 'bash make.sh {out_dir} {mode} {tag}', 'per': ['item'], 'log': '{out_dir}/make.log',
                          'reads': ['settings', 'seed'], 'writes': ['parts', 'extra'], 'params': ['out_dir', 'mode', 'tag', 'with_extra']},
    'entries/use.yaml': {'id': 'use', 'file': 'make.sh', 'kind': 'script', 'reads': ['extra'], 'writes': ['final']},
    'data/settings.yaml': {'id': 'settings', 'meaning': 'parameter file', 'location': {'file': '{settings}'}, 'format': 'YAML'},
    'data/seed.yaml': {'id': 'seed', 'meaning': 'input', 'location': {'file': '{out_dir}/seed.txt'}, 'format': 'text'},
    'data/parts.yaml': {'id': 'parts', 'meaning': 'output per item', 'per': ['item'],
                        'location': {'file': '{out_dir}/part_{item}.txt'}, 'format': 'text'},
    'data/extra.yaml': {'id': 'extra', 'meaning': 'optional output', 'location': {'file': '{out_dir}/extra.txt'},
                        'written_when': 'with_extra'},
    'data/final.yaml': {'id': 'final', 'meaning': 'final output', 'location': {'file': '{out_dir}/final.txt'}},
    'params/out_dir.yaml': {'id': 'out_dir', 'meaning': 'output folder', 'type': 'dir',
                            'set_in': {'file': 'settings', 'key': 'out_dir'}},
    'params/mode.yaml': {'id': 'mode', 'meaning': 'mode', 'type': 'str', 'default': 'fast',
                         'choices': ['fast', 'slow', 'bad'], 'set_in': {'file': 'settings', 'key': 'mode'}},
    'params/tag.yaml': {'id': 'tag', 'meaning': 'label given when running', 'type': 'str',
                        'set_in': {'given': 'argument', 'name': 'tag'}},
    'params/with_extra.yaml': {'id': 'with_extra', 'meaning': 'also write extra.txt', 'type': 'bool', 'default': True,
                               'set_in': {'file': 'settings', 'key': 'with_extra'}},
    'workflows/all.yaml': {'id': 'all', 'goal': 'make parts', 'launch': ['make'],
                           'steps': [{'entry': 'make'}, {'entry': 'use'}]},
    'issues/no_bad_mode.yaml': {'id': 'no_bad_mode', 'about': ['params/mode'], 'severity': 'blocking',
                                'source': 'make.sh:1', 'what': 'mode bad crashes',
                                'check': {'kind': 'allowed_values', 'param': 'mode', 'allowed': ['fast', 'slow']}},
}
SCRIPT = 'for i in 1 2 3; do echo "$2 $3" > "$1/part_$i.txt"; done\necho x > "$1/extra.txt"\n'


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.contracts = self.tmp / 'contracts'
        for name, record in TOY.items():
            path = self.contracts / 'toy' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(yaml.safe_dump(record))
        self.native = self.tmp / 'native'
        self.native.mkdir()
        (self.native / 'make.sh').write_text(SCRIPT)
        self.out = self.tmp / 'out'
        self.out.mkdir()
        (self.out / 'seed.txt').write_text('x')
        self.memory = self.tmp / 'memory'
        self.memory.mkdir()
        (self.memory / 'toy.yaml').write_text(yaml.safe_dump({'experience': [
            {'id': 'slow-breaks', 'when': [{'key': 'mode', 'equals': 'slow'}], 'what': 'slow failed', 'fix': 'use fast',
             'prevent': {'kind': 'allowed_values', 'key': 'mode', 'allowed': ['fast']}}]}))
        os.environ['IST_WORKSPACE'] = str(self.tmp / 'workspace')
        self.c = load(self.contracts, 'toy')

    def settings(self, **values):
        path = self.tmp / f'settings-{time.time_ns()}.yaml'
        path.write_text(yaml.safe_dump({'out_dir': str(self.out), **values}))
        return {'settings': str(path)}

    def wheres(self, report, level='block'):
        return [p['where'] for p in report['problems'] if p['level'] == level]

    def test_contract_is_valid(self):
        errors, _, _ = structure(self.contracts / 'toy', self.native)
        self.assertEqual(errors, [])

    def test_contract_issue_and_memory(self):
        ok = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
        self.assertEqual(ok['verdict'], 'ok', ok['problems'])
        self.assertIn('issues/no_bad_mode', self.wheres(check_run(self.c, 'all', self.settings(mode='bad'), given={'tag': 't'})))
        slow = self.settings(mode='slow')
        self.assertEqual(check_run(self.c, 'all', slow, given={'tag': 't'})['verdict'], 'ok')
        self.assertIn('memory/slow-breaks', self.wheres(check_run(self.c, 'all', slow, memory=self.memory, given={'tag': 't'})))

    def test_given_value_required_and_used(self):
        self.assertIn('params/tag', self.wheres(check_run(self.c, 'all', self.settings())))
        dry = start_run(self.c, 'all', self.settings(), str(self.native), values={'tag': 'my tag'})
        self.assertIn("'my tag'", dry['commands'][0]['command'])

    def test_missing_or_unmatched_parameter_file_blocks(self):
        report = check_run(self.c, 'all', {'settings': str(self.tmp / 'nope.yaml')}, given={'tag': 't'})
        self.assertEqual(report['verdict'], 'blocked')
        ini = self.tmp / 'run.ini'
        ini.write_text('[other]\nout_dir = x\n')
        self.c['data']['settings']['sections'] = 'JOB_*'
        with self.assertRaises(ContractError):
            Values.units(self.c, {'settings': str(ini)})
        ini.write_text('[job_1]\nout_dir = x\n')
        self.assertEqual(Values.units(self.c, {'settings': str(ini)}), ['job_1'])

    def test_values_are_quoted_not_executed(self):
        evil = self.settings(mode='fast"; touch PWNED; "')
        dry = start_run(self.c, 'all', evil, str(self.native), values={'tag': '$(touch PWNED2)'})
        self.assertIn("'$(touch PWNED2)'", dry['commands'][0]['command'])
        run = start_run(self.c, 'all', evil, str(self.native), submit=True, allow_blocked=True, reason='test',
                        values={'tag': '$(touch PWNED2)'})
        time.sleep(1)
        self.assertFalse((self.native / 'PWNED').exists() or (self.native / 'PWNED2').exists())
        self.assertTrue(run['submitted'])

    def test_conditional_output_counts_for_later_inputs(self):
        report = check_run(self.c, 'all', self.settings(with_extra=False), given={'tag': 't'})
        self.assertIn('data/extra', self.wheres(report))     # use reads extra, which make no longer writes
        report = check_run(self.c, 'all', self.settings(with_extra=True), given={'tag': 't'})
        self.assertNotIn('data/extra', self.wheres(report))

    def test_dry_run_then_detached_run_then_progress(self):
        files = self.settings()
        dry = start_run(self.c, 'all', files, str(self.native), values={'tag': 't'})
        self.assertFalse(dry['submitted'])
        self.assertFalse(list(self.out.glob('part_*')))
        before = run_progress(self.c, dry['run_id'])['by_run']['None']['make']
        self.assertEqual((before['expected'], before['state']), (4, 'not started'))
        (self.out / 'part_1.txt').write_text('old')
        old = time.time() - 3600
        os.utime(self.out / 'part_1.txt', (old, old))
        done = start_run(self.c, 'all', files, str(self.native), submit=True, values={'tag': 't'})
        self.assertTrue(done['submitted'])
        for _ in range(300):                     # a login shell can start slowly on a busy node
            if len(list(self.out.glob('part_*'))) == 3 and (self.out / 'extra.txt').exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        after = run_progress(self.c, done['run_id'])['by_run']['None']['make']
        self.assertEqual((after['written_by_this_run'], after['state']), (4, 'done'))
        record = json.loads((self.tmp / 'workspace/.ist/runs' / done['run_id'] / 'run.json').read_text())
        self.assertEqual(len(record['parameter_files']['settings']['sha256']), 64)

    def test_blocked_check_refuses_without_reason(self):
        result = start_run(self.c, 'all', self.settings(mode='bad'), str(self.native), submit=True,
                           allow_blocked=True, values={'tag': 't'})
        self.assertEqual(result['status'], 'refused')

    def test_existing_outputs_warn(self):
        (self.out / 'part_2.txt').write_text('x')
        report = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
        self.assertIn('entries/make', self.wheres(report, 'warn'))

    def test_workflow_input_checked_from_job_file(self):
        self.c['data']['seed']['location'] = {'workflow_input': 'seed_dir'}
        files = self.settings(seed_dir={'class': 'Directory', 'path': str(self.tmp / 'nowhere')})
        self.assertIn('data/seed', self.wheres(check_run(self.c, 'all', files, given={'tag': 't'})))
        files = self.settings(seed_dir={'class': 'Directory', 'path': str(self.out)})
        self.assertNotIn('data/seed', self.wheres(check_run(self.c, 'all', files, given={'tag': 't'})))

    def test_list_types(self):
        self.c['params']['mode']['type'] = 'int[]'
        self.c['params']['mode'].pop('choices')
        self.c['issues'] = {}
        ok = check_run(self.c, 'all', self.settings(mode=[0, 1]), given={'tag': 't'})
        self.assertNotIn('params/mode', self.wheres(ok))
        bad = check_run(self.c, 'all', self.settings(mode=[0, 'x']), given={'tag': 't'})
        self.assertIn('params/mode', self.wheres(bad))

    def test_list_choices_are_checked_per_item(self):
        self.c['params']['mode']['type'] = 'str[]'
        self.c['issues'] = {}
        ok = check_run(self.c, 'all', self.settings(mode=['fast', 'slow']), given={'tag': 't'})
        self.assertNotIn('params/mode', self.wheres(ok))
        bad = check_run(self.c, 'all', self.settings(mode=['fast', 'odd']), given={'tag': 't'})
        self.assertIn('params/mode', self.wheres(bad))

    def test_record_experience_needs_a_run_and_native_keys(self):
        from memory import record_experience
        run = start_run(self.c, 'all', self.settings(), str(self.native), submit=True, values={'tag': 't'})
        item = {'id': 'extra-is-slow', 'when': [{'key': 'with_extra', 'equals': True}], 'what': 'the extra step took hours',
                'cause': 'extra.txt is rewritten for every item', 'source': 'make.sh:2', 'fix': 'set with_extra: false',
                'run_id': run['run_id'], 'severity': 'operational',
                'prevent': {'kind': 'allowed_values', 'key': 'with_extra', 'allowed': ['false'], 'when': 'mode == fast'}}
        self.assertTrue(record_experience(self.c, self.memory, item, str(self.native))['recorded'])
        self.assertTrue(record_experience(self.c, self.memory, item, str(self.native))['updated'])
        entry = next(e for e in yaml.safe_load((self.memory / 'toy.yaml').read_text())['experience'] if e['id'] == 'extra-is-slow')
        self.assertEqual(entry['seen']['count'], 2)
        report = check_run(self.c, 'all', self.settings(), memory=self.memory, given={'tag': 't'})
        self.assertIn('memory/extra-is-slow', self.wheres(report, 'warn'))       # operational: a warning
        bad = record_experience(self.c, self.memory, {**item, 'run_id': 'nope', 'when': [{'key': 'no_such_key'}]})
        self.assertEqual(len(bad['problems']), 3, bad)                         # key, run, source unchecked
        dry = start_run(self.c, 'all', self.settings(), str(self.native), values={'tag': 't'})
        self.assertFalse(record_experience(self.c, self.memory, {**item, 'run_id': dry['run_id']})['recorded'])
        self.assertFalse(record_experience(self.c, None, item)['recorded'])
        self.memory.chmod(0o555)                                                  # frozen memory
        try:
            frozen = record_experience(self.c, self.memory, item, str(self.native))
            self.assertIn('read-only', frozen['problems'][0])
        finally:
            self.memory.chmod(0o755)

    def test_writing_outside_the_allowed_folders_is_refused(self):
        os.environ['IST_WRITE_ROOTS'] = str(self.tmp / 'elsewhere')
        try:
            report = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
            self.assertIn('entries/make', self.wheres(report))
            forced = start_run(self.c, 'all', self.settings(), str(self.native), submit=True, allow_blocked=True,
                               reason='try anyway', values={'tag': 't'})
            self.assertEqual(forced['status'], 'refused')
            os.environ['IST_WRITE_ROOTS'] = str(self.out)
            self.assertNotIn('entries/make', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 't'})))
        finally:
            os.environ.pop('IST_WRITE_ROOTS')

    def test_launch_waits_for_a_command_the_next_one_needs(self):
        self.c['entries']['prep'] = {'id': 'prep', 'file': 'make.sh', 'kind': 'script', 'writes': ['ready'],
                                     'run': 'sleep 2; echo ok > {out_dir}/ready.txt', 'params': ['out_dir']}
        self.c['data']['ready'] = {'id': 'ready', 'meaning': 'marker', 'location': {'file': '{out_dir}/ready.txt'}}
        self.c['entries']['make']['reads'] = ['settings', 'seed', 'ready']
        self.c['entries']['make']['run'] = 'test -f {out_dir}/ready.txt && ' + self.c['entries']['make']['run']
        self.c['workflows']['all']['launch'] = ['prep', 'make']
        done = start_run(self.c, 'all', self.settings(), str(self.native), submit=True, values={'tag': 't'})
        self.assertEqual(done['commands'][0]['returncode'], 0, done)
        for _ in range(300):
            if len(list(self.out.glob('part_*'))) == 3:
                break
            time.sleep(0.1)
        self.assertEqual(len(list(self.out.glob('part_*'))), 3)

    def test_empty_value_alone_is_no_argument(self):
        values = Values(self.c, self.settings(), None, {'tag': ''})
        self.assertEqual(values.text('run --mode {mode} {tag} --x', 'make', shell=True)[0], 'run --mode fast  --x')
        self.assertEqual(values.text("run --tag='{tag}'", 'make', shell=True)[0], "run --tag=''")

    def test_dotted_key_reads_a_nested_value(self):
        self.c['params']['mode']['set_in'] = {'file': 'settings', 'key': 'opts.mode'}
        bad = check_run(self.c, 'all', self.settings(opts={'mode': 'bad'}), given={'tag': 't'})
        self.assertIn('issues/no_bad_mode', self.wheres(bad))
        ok = check_run(self.c, 'all', self.settings(opts={'mode': 'slow'}), given={'tag': 't'})
        self.assertNotIn('issues/no_bad_mode', self.wheres(ok))

    def test_outputs_of_a_run_still_in_the_queue_warn(self):
        first = start_run(self.c, 'all', self.settings(), str(self.native), submit=True, values={'tag': 't'})
        squeue = self.tmp / 'squeue'
        workspace = os.environ['IST_WORKSPACE']
        squeue.write_text(f'#!/bin/sh\necho "999_[1-3]|stage|{workspace}/native|2099-01-01T00:00:00"\n')
        squeue.chmod(0o755)
        quiet = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
        self.assertFalse([p for p in quiet['problems'] if 'still queued' in p['problem']])
        os.environ['IST_SQUEUE'] = str(squeue)                 # a controller's stage job, submitted from the workspace
        try:
            report = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
            dry = start_run(self.c, 'all', self.settings(), str(self.native), values={'tag': 't'})
        finally:
            os.environ.pop('IST_SQUEUE')
        busy = [p for p in report['problems'] if 'still queued' in p['problem']]
        self.assertIn('entries/make', [p['where'] for p in busy])
        self.assertIn(first['run_id'], busy[0]['problem'])
        self.assertIn('999_[1-3] stage', busy[0]['problem'])
        self.assertIn('still queued', dry['problems'][0]['problem'])

    def test_citations_with_several_ranges(self):
        from contract import citations
        self.assertEqual(citations('a.py:10-12,40, b/c.sh:7, notes.txt'),
                         [('a.py', 10, 12), ('a.py', 40, 40), ('b/c.sh', 7, 7), ('notes.txt', None, None)])


if __name__ == '__main__':
    unittest.main()
