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
    'pipeline.yaml': {'format': '2.0', 'id': 'toy', 'name': 'toy', 'purpose': 'test', 'source': {'repository': 'local'},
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
                            'set_in': {'file': 'settings', 'at': '$.out_dir'}},
    'params/mode.yaml': {'id': 'mode', 'meaning': 'mode', 'type': 'str', 'default': 'fast',
                         'choices': ['fast', 'slow', 'bad'], 'set_in': {'file': 'settings', 'at': '$.mode'}},
    'params/tag.yaml': {'id': 'tag', 'meaning': 'label given when running', 'type': 'str',
                        'set_in': {'given': 'argument', 'name': 'tag'}},
    'params/with_extra.yaml': {'id': 'with_extra', 'meaning': 'also write extra.txt', 'type': 'bool', 'default': True,
                               'set_in': {'file': 'settings', 'at': '$.with_extra'}},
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

    def test_missing_parameter_file_blocks(self):
        report = check_run(self.c, 'all', {'settings': str(self.tmp / 'nope.yaml')}, given={'tag': 't'})
        self.assertEqual(report['verdict'], 'blocked')

    def ini_contract(self):
        """The toy read from an INI file whose sections are runs; a given value names this run's."""
        ini = self.tmp / 'run.ini'
        ini.write_text(f'[DEFAULT]\nroot = {self.tmp}\nmode = slow\n[job_1]\nout_dir = %(root)s/out\n[job_2]\nout_dir = /x\n')
        self.c['data']['settings']['format'] = 'INI'
        self.c['params']['job'] = {'id': 'job', 'meaning': 'section of this run', 'type': 'str',
                                   'set_in': {'given': 'argument', 'name': 'job'}}
        for pid in ('out_dir', 'mode', 'with_extra'):
            self.c['params'][pid]['set_in'] = {'file': 'settings', 'at': f"$['{{job}}'].{pid}"}
        return {'settings': str(ini)}

    def test_ini_sections_chosen_by_a_given_value(self):
        files = self.ini_contract()
        values = Values(self.c, files, {'job': 'job_1'})
        self.assertEqual(values.get('out_dir', 'make'), (f'{self.tmp}/out', 'settings:$[\'job_1\'].out_dir'))
        self.assertEqual(values.get('mode', 'make')[0], 'slow')                  # DEFAULT holds it for every section
        self.assertEqual(Values(self.c, files, {'job': 'job_2'}).get('out_dir', 'make')[0], '/x')
        report = check_run(self.c, 'all', files, given={'tag': 't'})              # which section: not given
        self.assertIn('params/out_dir', self.wheres(report))

    def test_places_in_other_readable_formats(self):
        from contract import find, read_tree
        sheet = self.tmp / 'sheet.csv'
        sheet.write_text('id,filename\nt1,a.czi\nt1,b.czi\nt2,c.czi\n')
        self.assertEqual(find(read_tree(sheet), '$[*].id'), ['t1', 't1', 't2'])
        env = self.tmp / 'home.env'
        env.write_text('# paths\nexport DATA_HOME="/data"\nANALYSIS_HOME=/analysis\n')
        self.assertEqual(read_tree(env, 'dotenv'), {'DATA_HOME': '/data', 'ANALYSIS_HOME': '/analysis'})
        toml = self.tmp / 'baysor.toml'
        toml.write_text('[segmentation]\nscale = 50\n')
        self.assertEqual(find(read_tree(toml), '$.segmentation.scale'), [50])
        tasks = self.tmp / 'analysis.json'
        tasks.write_text(json.dumps({'analysis_tasks': [{'task': 'Warp', 'parameters': {'x': 1}},
                                                        {'task': 'Decode', 'parameters': {'x': 2}}]}))
        self.assertEqual(find(read_tree(tasks), "$.analysis_tasks[?@.task == 'Decode'].parameters.x"), [2])
        self.c['pipeline']['repeats']['item'] = {'meaning': 'a round', 'listed_by': {'file': 'sheet', 'at': '$[*].id'}}
        self.c['data']['sheet'] = {'id': 'sheet', 'meaning': 'samplesheet', 'location': {'file': '{sheet}'}, 'format': 'CSV'}
        from contract import list_repeat
        self.assertEqual(list_repeat(self.c, 'item', Values(self.c, {**self.settings(), 'sheet': str(sheet)})), ['t1', 't2'])

    def test_values_in_files_the_tools_do_not_read_are_given(self):
        config = self.tmp / 'site.config'
        config.write_text("params { mode = 'fast' }\n")
        self.c['data']['site'] = {'id': 'site', 'meaning': 'engine config', 'location': {'file': '{site}'},
                                  'format': 'Nextflow config'}
        self.c['params']['mode']['set_in'] = [{'file': 'site', 'at': '$.params.mode'}]
        self.c['params']['mode'].pop('default')
        files = {**self.settings(), 'site': str(config)}
        report = check_run(self.c, 'all', files, given={'tag': 't'})
        missing = next(p for p in report['problems'] if p['where'] == 'data/site')
        self.assertIn('do not read', missing['problem'])
        self.assertIn('mode (at $.params.mode)', missing['fix'])
        self.assertNotIn('params/mode', self.wheres(report, 'block'))
        self.assertTrue(report['not_read'])
        self.assertEqual(check_run(self.c, 'all', files, given={'tag': 't', 'mode': 'fast'})['verdict'], 'ok')

    def test_a_launcher_is_checked_when_no_step_is_enabled(self):
        self.c['workflows']['all']['steps'] = [{'entry': 'use', 'when': 'with_extra'}]
        report = check_run(self.c, 'all', self.settings(with_extra=False, mode='bad'), given={'tag': 't'})
        self.assertIn('workflows/all', self.wheres(report, 'warn'))
        self.assertEqual(report['verdict'], 'blocked')

    def test_a_given_value_that_differs_from_the_file_is_reported(self):
        report = check_run(self.c, 'all', self.settings(mode='slow'), given={'tag': 't', 'mode': 'fast'})
        self.assertIn('params/mode', self.wheres(report, 'warn'))

    def test_manual_steps_and_ad_hoc_commands(self):
        from runs import run_command
        self.c['entries']['use']['kind'] = 'manual'
        report = check_run(self.c, 'all', self.settings(), given={'tag': 't'})
        self.assertIn('entries/use', self.wheres(report, 'warn'))
        self.assertEqual(start_run(self.c, 'use', self.settings(), str(self.native))['status'], 'refused')
        with self.assertRaises(ContractError):
            run_command('echo x', [], 'no writes named', str(self.native), 'toy')
        os.environ['IST_WRITE_ROOTS'] = str(self.out)
        try:
            refused = run_command(f'echo x > {self.tmp}/away.txt', [str(self.tmp / 'away.txt')], 'test', str(self.native), 'toy')
            self.assertEqual(refused['status'], 'refused')
            done = run_command(f'echo x > {self.out}/note.txt', [str(self.out / 'note.txt')], 'a helper the contract lacks',
                               str(self.native), 'toy', submit=True)
        finally:
            os.environ.pop('IST_WRITE_ROOTS')
        for _ in range(100):
            if (self.out / 'note.txt').exists():
                break
            time.sleep(0.1)
        progress = run_progress(self.c, done['run_id'])
        self.assertEqual(progress['entries']['adhoc'].get('written_by_this_run'), 1, progress)

    def test_pattern_and_at_most_checks(self):
        self.c['issues']['tag_shape'] = {'id': 'tag_shape', 'about': ['params/tag'], 'severity': 'blocking',
                                         'source': 'make.sh:1', 'what': 'tags must be lowercase words',
                                         'check': {'kind': 'pattern', 'param': 'tag', 'pattern': '[a-z]+'}}
        self.assertIn('issues/tag_shape', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 'T1'})))
        self.assertNotIn('issues/tag_shape', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 'ok'})))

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
        before = run_progress(self.c, dry['run_id'])['entries']['make']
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
        after = run_progress(self.c, done['run_id'])['entries']['make']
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

    def test_double_star_matches_any_depth(self):
        self.c['data']['seed']['location'] = {'file': '{out_dir}/**/seed.txt'}
        self.assertNotIn('data/seed', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 't'})))
        (self.out / 'a/b').mkdir(parents=True)
        (self.out / 'seed.txt').rename(self.out / 'a/b/seed.txt')
        self.assertNotIn('data/seed', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 't'})))
        (self.out / 'a/b/seed.txt').unlink()
        self.assertIn('data/seed', self.wheres(check_run(self.c, 'all', self.settings(), given={'tag': 't'})))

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

    def test_a_slurm_job_of_the_workspace_is_evidence_too(self):
        from memory import record_experience
        from runs import runs_root
        record = runs_root().parent / 'jobs.tsv'                  # written by scripts/sbatch-record
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f'1793520027\t4936191\t0\t-\t{record.parent.parent}\n1793520028\t-\t1\t-\t{record.parent.parent}\n')
        item = {'id': 'extra-is-slow', 'when': [{'key': 'with_extra', 'equals': True}], 'what': 'the extra step took hours',
                'cause': 'extra.txt is rewritten for every item', 'source': 'make.sh:2', 'fix': 'set with_extra: false',
                'run_id': '4936191', 'severity': 'operational'}
        self.assertTrue(record_experience(self.c, self.memory, item, str(self.native))['recorded'])
        self.assertTrue(record_experience(self.c, self.memory, {**item, 'run_id': '4936191_2'}, str(self.native))['updated'])
        other = record_experience(self.c, self.memory, {**item, 'run_id': '4936192'}, str(self.native))
        self.assertIn('no run or Slurm job of this workspace', other['problems'][0])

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
        values = Values(self.c, self.settings(), {'tag': ''})
        self.assertEqual(values.text('run --mode {mode} {tag} --x', 'make', shell=True)[0], 'run --mode fast  --x')
        self.assertEqual(values.text("run --tag='{tag}'", 'make', shell=True)[0], "run --tag=''")

    def test_dotted_key_reads_a_nested_value(self):
        self.c['params']['mode']['set_in'] = {'file': 'settings', 'at': '$.opts.mode'}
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

    def test_a_switch_nothing_sets_is_unknown_not_off(self):
        self.c['params']['with_extra'].pop('default')
        self.c['params']['with_extra']['set_in'] = {'file': 'site', 'at': '$.with_extra'}
        self.c['data']['site'] = {'id': 'site', 'meaning': 'a script', 'location': {'file': '{site}'}, 'format': 'MATLAB script'}
        self.c['workflows']['all']['steps'][1]['when'] = 'with_extra'
        script = self.tmp / 'run.m'
        script.write_text('with_extra = 1;\n')
        report = check_run(self.c, 'all', {**self.settings(), 'site': str(script)}, given={'tag': 't'})
        self.assertIn('use', report['run']['entries'])                   # assumed enabled, with a warning
        self.assertIn('workflows/all', self.wheres(report, 'warn'))

    def test_citations_with_several_ranges(self):
        from contract import citations
        self.assertEqual(citations('a.py:10-12,40; b/c.sh:7, notes.txt'),
                         [('a.py', 10, 12), ('a.py', 40, 40), ('b/c.sh', 7, 7), ('notes.txt', None, None)])

    def range_contract(self, holds, about=('entries/make',)):
        for pid in ('low', 'high'):
            self.c['params'][pid] = {'id': pid, 'meaning': pid, 'type': 'int', 'set_in': {'file': 'settings', 'at': f'$.limits.{pid}'}}
        self.c['entries']['make']['params'] += ['low', 'high']
        self.c['issues']['empty_range'] = {'id': 'empty_range', 'about': list(about), 'severity': 'blocking',
                                           'source': 'make.sh:1', 'what': 'an empty range fails',
                                           'check': {'kind': 'formula', 'holds': holds}}

    def test_formula_relates_parameters(self):
        self.range_contract('high >= low and len(tag) <= 5')
        given = {'tag': 't'}
        ok = check_run(self.c, 'all', self.settings(limits={'low': 1, 'high': 3}), given=given)
        self.assertNotIn('issues/empty_range', self.wheres(ok))
        bad = check_run(self.c, 'all', self.settings(limits={'low': '4', 'high': 3}), given=given)
        self.assertIn('high=3, low=4, tag=t', next(p['problem'] for p in bad['problems'] if p['where'] == 'issues/empty_range'))
        long_tag = check_run(self.c, 'all', self.settings(limits={'low': 1, 'high': 3}), given={'tag': 'too long'})
        self.assertIn('issues/empty_range', self.wheres(long_tag))
        unknown = check_run(self.c, 'all', self.settings(limits={'low': 4}), given=given)    # nothing sets high
        self.assertNotIn('issues/empty_range', [p['where'] for p in unknown['problems']])

    def test_formula_applies_only_when_its_entries_run(self):
        self.range_contract('high >= low', about=('entries/use',))
        bad = self.settings(limits={'low': 4, 'high': 3})
        self.assertIn('issues/empty_range', self.wheres(check_run(self.c, 'all', bad, given={'tag': 't'})))
        self.assertNotIn('issues/empty_range', self.wheres(check_run(self.c, 'make', bad, given={'tag': 't'})))

    def test_formula_values_and_names(self):
        from checks import translate_memory_check
        from contract import formula_holds, formula_names
        values = {'a': None, 'b': 2, 'flag': False, 'chans': [1, 2], 'cols': [8, 9, 0]}
        holds = lambda f: formula_holds(f, values.get)                       # noqa: E731
        self.assertIs(holds('a != None'), False)                             # null is a value a formula can test
        self.assertIsNone(holds('a >= 1'))                                   # but not order: unknown
        self.assertIs(holds('not flag or a >= 1'), True)
        self.assertIs(holds('b in chans and cols[1] == cols[0] + 1'), True)
        self.assertIs(holds('3 in chans'), False)
        values.update(mode='Boundary')
        self.assertIs(holds('lower(mode) != "boundary" or b > 5'), False)
        self.assertIsNone(holds('lower(a) == "none"'))                       # no value: does not apply
        for bad in ('open(b)', 'b if a else 1', '[x for x in chans]', 'chans[0:1]', 'b >=', 'len(x=b)'):
            with self.assertRaises(ContractError, msg=bad):
                formula_names(bad)
        self.range_contract('high >= low')
        check, error = translate_memory_check(self.c, {'kind': 'formula', 'holds': 'limits.high >= limits.low'})
        self.assertEqual((check['holds'], error), ('high >= low', None))
        self.assertIn('nope', translate_memory_check(self.c, {'kind': 'formula', 'holds': 'nope > 1'})[1])

    def test_formula_is_validated(self):
        self.range_contract('high >= lo')
        for name, record in (('params/low.yaml', self.c['params']['low']), ('params/high.yaml', self.c['params']['high']),
                             ('entries/make.yaml', self.c['entries']['make']),
                             ('issues/empty_range.yaml', self.c['issues']['empty_range'])):
            (self.contracts / 'toy' / name).write_text(yaml.safe_dump(record))
        errors, _, _ = structure(self.contracts / 'toy', self.native)
        self.assertEqual([e for e in errors if 'empty_range' in e],
                         ["issues/empty_range: check names parameter 'lo', which is not declared"])
        self.c['issues']['empty_range']['check']['holds'] = ' and '.join(['high >= low'] * 25)
        (self.contracts / 'toy/issues/empty_range.yaml').write_text(yaml.safe_dump(self.c['issues']['empty_range']))
        errors, _, _ = structure(self.contracts / 'toy', self.native)
        self.assertTrue(any(e.startswith('issues/empty_range') and 'holds has 297 characters besides spaces; limit 200' in e for e in errors), errors)
        for unset in ('high != ""', 'lower(high) == "none"'):
            self.c['issues']['empty_range']['check']['holds'] = unset
            (self.contracts / 'toy/issues/empty_range.yaml').write_text(yaml.safe_dump(self.c['issues']['empty_range']))
            errors, _, _ = structure(self.contracts / 'toy', self.native)
            self.assertTrue(any('compares with an empty string or the text none' in e for e in errors), (unset, errors))


if __name__ == '__main__':
    unittest.main()
