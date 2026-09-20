"""Native task checks must detect wrong coverage without executing pipeline code."""
import configparser
import json
from pathlib import Path
import runpy
import shlex
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'packages/iST/agents/processing/skills/process-dataset/scripts/inspect_autostarfinder.py'
helper = runpy.run_path(str(SCRIPT))


class NativePreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ist-prepare-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        native = self.root / '01_upstream_pipeline'
        native.mkdir()
        # An import or generated-shell execution would fail these inspections.
        (native / 'generator_upstream_pipeline.py').write_text('''
raise RuntimeError('inspection must not import native code')
COMMON_ARGS = (("project_name", "--project_name"),)
STEP_ORDER = ("gr",)
STEP_SPECS = {"gr": StepSpec("run_global_reg", "script_global_reg", "GR", "array", "gr", "logs",
    COMMON_ARGS + (("threshold", "--threshold"), ("gr_offset", "--offset")))}
''')
        self.wrapper = native / 'native wrapper.sh'
        self.wrapper.write_text('#!/bin/bash\nexit 77\n')
        self.config = self.root / 'batch.ini'
        self.ini = configparser.ConfigParser()
        self.ini.read_dict({'DEFAULT': {
            'samples': '{"sample_a": 2, "sample_b": 5}', 'script_global_reg': str(self.wrapper),
            'run_global_reg': 'true', 'gr_partition': 'cpu', 'gr_cpus': '1',
            'gr_submit_initial_wait_seconds': '5', 'gr_submit_poll_seconds': '1',
            'gr_array_tasks': '1', 'gr_chunk_tasks': '100', 'gr_parallel_tasks': '2',
            'gr_offset': '0', 'threshold': '0.1'},
            'JOB_001': {'project_name': 'sample_a'}, 'JOB_002': {'project_name': 'sample_b'}})
        self.save_config()
        self.shell = self.root / 'jobs.sh'
        self.save_shell([2, 5])

    def save_config(self):
        with self.config.open('w') as stream:
            self.ini.write(stream)

    def save_shell(self, counts, threshold='0.1'):
        lines = ['#!/bin/bash', 'exit 88']
        for index, count in enumerate(counts, 1):
            sample = 'sample_a' if index == 1 else 'sample_b'
            lines += [f'SUBMISSION_CONTEXT=JOB_{index:03d}:{sample}',
                      f"GR_OUTPUT=$(submit_when_ready {count} GR 5 1 '' sbatch --parsable -J GR -p cpu -c 1 "
                      f'--array=1-{count}%2 {shlex.quote(str(self.wrapper))} --project_name {sample} '
                      f'--threshold {threshold} --offset 0)']
        self.shell.write_text('\n'.join(lines) + '\n')

    def inspect(self):
        return helper['inspect'](self.root, self.config, self.shell)

    def test_valid_counts_and_space_in_wrapper_path(self):
        result = self.inspect()
        self.assertEqual(result['status'], 'task_contract_valid')
        self.assertEqual(result['issues'], [])
        self.assertTrue(result['remaining_checks'])
        self.assertEqual([s['tasks'] for s in result['observed_submissions']], [2, 5])

    def test_last_sample_coverage_bug_is_blocked(self):
        self.save_shell([5, 5])
        result = self.inspect()
        self.assertEqual(result['status'], 'blocked')
        issue = next(x for x in result['issues'] if x.get('field') == 'tasks')
        self.assertEqual((issue['context'], issue['expected'], issue['observed']), ('JOB_001:sample_a', 2, 5))

    def test_stale_parameters_and_missing_stage_cannot_pass(self):
        self.save_shell([2], threshold='0.2')
        result = self.inspect()
        self.assertTrue(any(x['code'] == 'submission_count' for x in result['issues']))
        self.assertTrue(any(x.get('field') == 'argv' for x in result['issues']))

    def test_duplicate_registry_and_missing_wrapper(self):
        self.ini['DEFAULT']['samples'] = '{"sample_a": 2, "sample_a": 5}'
        self.save_config()
        with self.assertRaisesRegex(ValueError, 'Duplicate sample'):
            self.inspect()
        self.ini['DEFAULT']['samples'] = '{"sample_a": 2, "sample_b": 5}'
        self.save_config()
        self.wrapper.unlink()
        self.assertTrue(any(x['code'] == 'missing_wrapper' for x in self.inspect()['issues']))

    def test_chunked_tasks_retain_native_offsets_and_reject_stale_config(self):
        self.ini.remove_section('JOB_001')
        self.ini['DEFAULT']['gr_chunk_tasks'] = '3'
        self.ini['DEFAULT']['gr_offset'] = '7'
        self.save_config()
        base = f"sbatch --parsable -J GR -p cpu -c 1 {{array}} {shlex.quote(str(self.wrapper))} --project_name sample_b --threshold 0.1 --offset {{offset}}"
        self.shell.write_text('SUBMISSION_CONTEXT=JOB_002:sample_b\n' + '\n'.join(
            f"GR_OUTPUT=$(submit_when_ready {n} GR 5 1 '' {base.format(array=f'--array=1-{n}%2', offset=offset)})"
            for n, offset in ((3, 7), (2, 10))) + '\n')
        result = self.inspect()
        self.assertEqual(result['issues'], [])
        self.ini['DEFAULT']['gr_offset'] = '6'
        self.save_config()
        changed = self.inspect()
        self.assertEqual(changed['status'], 'blocked')
        self.assertNotEqual(changed['identity']['config']['sha256'], result['identity']['config']['sha256'])

    def test_unknown_native_registry_is_not_executed_or_guessed(self):
        generator = self.root / '01_upstream_pipeline/generator_upstream_pipeline.py'
        generator.write_text('STEP_ORDER = discover_steps()\nSTEP_SPECS = load_registry()\n')
        with self.assertRaisesRegex(ValueError, 'Unsupported native'):
            self.inspect()


if __name__ == '__main__':
    unittest.main()
