"""Workspace identity and delivery guarantees; numerical contracts are tested separately."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime'
sys.path.insert(0, str(RUNTIME))
from ist_runtime import control, delivery, sample, workspace


class WorkspaceFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home, self.data = self.root / 'experiment', self.root / 'data'
        self.home.mkdir()
        self.data.mkdir()
        (self.data / 'codebook.json').write_text('{}')
        self.site = {'version': 1, 'dataset_root': str(self.data), 'runs_root': str(self.root / 'legacy'),
                     'pipeline_root': str(self.root / 'provider'),
                     'numerical_python': sys.executable, 'pipeline_commit': 'test-pin', 'partition': 'test'}
        self.site_file = self.root / 'site.json'
        self.site_file.write_text(json.dumps(self.site))
        environment = patch.dict(os.environ, IST_WORKSPACE=str(self.home), IST_AGENT_SITE_FILE=str(self.site_file))
        environment.start()
        self.addCleanup(environment.stop)
        self.site = control.site_config()
        mock = patch.object(control, 'acquisition', return_value={'fovs': [0, 1, 2], 'files': []})
        mock.start()
        self.addCleanup(mock.stop)

    def prepare(self, **kwargs):
        return workspace.prepare(self.site, dataset_root=str(self.data), goal='Analyze the example <carefully>', **kwargs)


class WorkspaceTests(WorkspaceFixture):
    def test_binding_requires_intent_and_never_uses_legacy_outputs(self):
        self.assertEqual(workspace.inspect(self.site)['required'], ['dataset_root', 'goal'])
        with self.assertRaisesRegex(ValueError, 'Provide dataset_root'):
            workspace.prepare(self.site)
        legacy = self.root / 'legacy/existing'
        legacy.mkdir(parents=True)
        self.assertEqual(control.run_directory(self.site, 'existing'), self.home / '.ist/runs/existing')

    def test_repeated_create_reuses_attempt_and_restart_preserves_snapshot(self):
        _, first, _ = self.prepare()
        frozen = (self.home / '.ist/runs' / first / 'experiment.yaml').read_bytes()
        self.assertEqual(self.prepare()[1], first)
        second = self.prepare(restart=True)[1]
        self.assertEqual((first, second), ('u2os-sample-001', 'u2os-sample-002'))
        self.assertEqual((self.home / '.ist/runs' / first / 'experiment.yaml').read_bytes(), frozen)
        with self.assertRaisesRegex(ValueError, 'current sample'):
            workspace.active_run(first, writing=True)

    def test_changed_spec_blocks_advancing_then_gets_a_new_identity(self):
        _, first, _ = self.prepare()
        path = self.home / 'experiment.yaml'
        path.write_text(path.read_text().replace('carefully', 'conservatively'))
        with self.assertRaisesRegex(ValueError, 'changed'):
            workspace.active_run(writing=True)
        _, second, _ = workspace.prepare(self.site)
        self.assertNotEqual(first, second)
        self.assertEqual(workspace.active_run(writing=True), second)

    def test_input_mismatch_and_bad_budget_leave_no_experiment(self):
        different = self.root / 'different.json'
        different.write_text('{"different":true}')
        with self.assertRaisesRegex(ValueError, 'codebook'):
            self.prepare(codebook_path=str(different))
        for options in ({'unknown': 1}, {'max_parallel': True}, {'calibration_count': 2}):
            with self.assertRaises(ValueError):
                self.prepare(options=options)
        with patch.object(control, 'acquisition', side_effect=[{'fovs': [0, 1, 2], 'files': ['changed']}, {'fovs': [0, 1, 2], 'files': []}]):
            with self.assertRaisesRegex(ValueError, 'qualified'):
                self.prepare()
        self.assertFalse((self.home / 'experiment.yaml').exists())

    def test_storage_symlink_escape_is_rejected(self):
        (self.home / '.ist').mkdir()
        (self.home / '.ist/runs').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            workspace.root()


class DeliveryTests(WorkspaceFixture):
    def build(self, restart=False):
        site, rid, options = self.prepare(restart=restart)
        with patch.object(control, 'check_pipeline'), patch.object(sample, 'advance'):
            sample.create(site, rid, options)
        runs = {}
        for suffix in ('b-f0', 'b-f1', 'b-f2', 'export'):
            child = self.home / '.ist/runs' / (rid + '-' + suffix)
            (child / 'outputs').mkdir(parents=True)
            (child / 'code').mkdir()
            shutil.copyfile(RUNTIME / 'ist_runtime/worker.py', child / 'code/worker.py')
            request = {'intent': {'worker_sources': {'worker.py': control.sha256(child / 'code/worker.py')}}}
            (child / 'request.json').write_text(json.dumps(request))
            names = ('transcripts.csv', 'cells.csv', 'counts.h5ad', 'fov-qc.csv', 'qc.json', 'configuration.json') if suffix == 'export' else ('qc.json',)
            for name in names:
                (child / 'outputs' / name).write_text('{}' if name.endswith('json') else 'fixture')
            receipt = {'status': 'passed', 'request_sha256': control.sha256(child / 'request.json'), 'qc': {}, 'limitations': [],
                       'outputs': [{'path': 'outputs/' + name, 'sha256': control.sha256(child / 'outputs' / name)} for name in names]}
            (child / 'receipt.json').write_text(json.dumps(receipt))
            runs[child.name] = {'workflow_state': 'passed'}
        state = {'phase': 'complete', 'runs': runs, 'deliverables_run': rid + '-export', 'selection': {'id': 'b'},
                 'split': {'calibration': [1], 'validation': [0], 'production': [2]}, 'qc': {}, 'limitations': ['Fixture test']}
        return site, rid, state

    def publish(self, site, rid, state):
        with patch.object(sample, 'status', return_value=state), patch.object(sample, 'collect', return_value=state):
            return delivery.publish(site, rid)

    def test_export_is_idempotent_portable_and_hash_checked(self):
        site, rid, state = self.build()
        result = self.publish(site, rid, state)
        target = (self.home / 'results').resolve()
        self.assertTrue(result['published_current'])
        self.assertEqual(set(result['outputs']), {'transcripts.csv', 'cells.csv', 'counts.h5ad', 'fov-qc.csv', 'qc.json', 'configuration.json'})
        self.assertTrue(all(Path(path).is_file() for path in result['outputs'].values()))
        self.assertEqual(self.publish(site, rid, state)['revision'], str(target))
        copied = self.root / 'portable'
        shutil.copytree(self.home / 'results', copied)
        manifest = delivery.verify(copied)
        self.assertEqual(len(manifest['accepted_runs']), 3)
        self.assertEqual(manifest['excluded_fovs'], [])
        page = (copied / 'report.html').read_text()
        self.assertIn('&lt;carefully&gt;', page)
        for link in re.findall(r'(?:href|src)="([^"]+)"', page):
            self.assertTrue((copied / link).is_file(), link)
        (target / f'samples/{rid}/transcripts.csv').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'Published artifact'):
            self.publish(site, rid, state)

    def test_failed_new_attempt_preserves_last_complete_delivery(self):
        site, rid, state = self.build()
        self.publish(site, rid, state)
        previous = (self.home / 'results').resolve()
        site, rid, state = self.build(restart=True)
        state = {**state, 'phase': 'review_required', 'reason': 'Validation failed'}
        result = self.publish(site, rid, state)
        self.assertFalse(result['published_current'])
        self.assertEqual(result['outputs'], {})
        self.assertEqual((self.home / 'results').resolve(), previous)
        self.assertNotEqual(Path(result['report']).parent, previous)
        manifest = delivery.verify(Path(result['revision']))
        self.assertEqual(manifest['accepted_runs'], [])
        self.assertEqual(manifest['excluded_fovs'], [0, 1, 2])

    def test_initial_failure_produces_diagnostic_report_without_counts(self):
        site, rid, state = self.build()
        state['phase'] = 'review_required'
        result = self.publish(site, rid, state)
        self.assertTrue(result['published_current'])
        self.assertFalse((self.home / 'results' / f'samples/{rid}/counts.h5ad').exists())

    def test_corrupt_source_never_replaces_delivery(self):
        site, rid, state = self.build()
        self.publish(site, rid, state)
        before = (self.home / 'results').readlink()
        (self.home / '.ist/runs' / (rid + '-export') / 'outputs/counts.h5ad').write_text('corrupt')
        with self.assertRaisesRegex(ValueError, 'Output artifact'):
            self.publish(site, rid, state)
        self.assertEqual((self.home / 'results').readlink(), before)

    def test_user_owned_results_are_preserved(self):
        site, rid, state = self.build()
        (self.home / 'results').mkdir()
        sentinel = self.home / 'results/keep.txt'
        sentinel.write_text('original')
        with self.assertRaisesRegex(ValueError, 'user-owned'):
            self.publish(site, rid, state)
        self.assertEqual(sentinel.read_text(), 'original')


if __name__ == '__main__':
    unittest.main()
