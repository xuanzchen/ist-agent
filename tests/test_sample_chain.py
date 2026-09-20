"""Sample stage ordering, frozen decisions, bounded scheduling and aggregation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import anndata
import numpy as np
import pandas as pd
from scipy import sparse

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime'
sys.path[:0] = [str(RUNTIME), str(RUNTIME / 'ist_runtime')]
from ist_runtime import control, sample, diagnostics
from sample_worker import choose_fovs, export_sample


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.site = {'runs_root': str(self.root), 'dataset_root': str(self.root / 'data'),
                     'pipeline_root': str(self.root / 'provider'), 'pipeline_commit': 'pinned',
                     'numerical_python': sys.executable, 'partition': 'test'}
        for target, value in [('acquisition', {'fovs': [0, 1, 2], 'files': []}), ('check_pipeline', 'pinned')]:
            mock = patch.object(control, target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '12345\n', ''))
        self.scheduler = mock.start()
        self.addCleanup(mock.stop)

        # The coordinator test schedules lightweight diagnostic fixtures; the
        # renderer and source/metric contracts have separate numerical tests.
        def diagnostic_fixture(site, run_id, parent_run_id, parameters=None):
            self.assertEqual(parameters, {'decoder': True})
            return control.launch(site, {'run_id': run_id, 'stage': 'diagnostics',
                'parent_run_id': parent_run_id, 'inputs': {},
                'worker_sources': {'diagnostic_worker.py': 'fixture'}}, 'diagnostic_worker.py',
                parent={'run_id': parent_run_id, 'directory': str(self.root / parent_run_id)})
        mock = patch.object(diagnostics, 'submit', side_effect=diagnostic_fixture)
        mock.start()
        self.addCleanup(mock.stop)
        mock = patch.object(control, 'status', return_value={'workflow_state': 'submitted', 'scheduler_state': 'RUNNING'})
        mock.start()
        self.addCleanup(mock.stop)

    def finish(self, name, qc=None, survey=False):
        root = self.root / name
        output = root / 'outputs'
        output.mkdir()
        payload = {'split': {'calibration': [1], 'validation': [2], 'production': [0]}} if survey else {'done': True}
        artifact = output / ('survey.json' if survey else 'qc.json')
        artifact.write_text(json.dumps(payload))
        receipt = {'status': 'passed', 'job_id': '12345', 'run_id': name, 'environment': {},
                   'request_sha256': control.sha256(root / 'request.json'),
                   'qc': qc or {'gene_transcripts': 100, 'normalized_blank_ratio': .2}, 'limitations': [],
                   'outputs': [{'path': str(artifact.relative_to(root)), 'sha256': control.sha256(artifact)}]}
        (root / 'receipt.json').write_text(json.dumps(receipt))

    def ready(self, options=None):
        sample.create(self.site, 's', options)
        self.finish('s-survey', survey=True)
        sample.advance(self.site, 's')
        self.finish('s-b-f1')
        sample.advance(self.site, 's')
        self.finish('s-d-f1')
        root = self.root / 's-d-f1'
        path = root / 'outputs/diagnostics.json'
        path.write_text(json.dumps({'parent_run_id': 's-b-f1', 'metrics': {
            'global.normalized_blank_ratio': .2, 'global.gene_transcripts': 100,
            'decoder.upper_band_blank_pixel_fraction': .4}, 'panels': [],
            'decoder': {'equivalence_verified': True}}))
        receipt = sample.read(root / 'receipt.json')
        receipt['outputs'].append({'path': 'outputs/diagnostics.json', 'sha256': control.sha256(path)})
        (root / 'receipt.json').write_text(json.dumps(receipt))

    def assessment(self):
        return {'objective': 'normalized_blank_ratio', 'diagnostics': ['s-d-f1'],
                'evidence': [{'run_id': 's-d-f1', 'metric': 'global.normalized_blank_ratio', 'value': .2},
                             {'run_id': 's-d-f1', 'metric': 'decoder.upper_band_blank_pixel_fraction', 'value': .4}],
                'issue': 'Explore control burden; not established failure',
                'hypothesis': 'Weak calls may include noise', 'expected_change': 'Lower blank proxy',
                'tradeoff': 'Lose some gene calls', 'stop_condition': 'Reject below 90% retention'}

    def candidate(self):
        sample.advance(self.site, 's', action='candidate', magnitude_threshold=.0125,
                       reason='Test modest blank-proxy reduction', assessment=self.assessment())
        self.finish('s-c1-f1', {'gene_transcripts': 95, 'normalized_blank_ratio': .1})

    def test_full_workflow_seals_selection_before_validation_and_reuses_results(self):
        self.ready()
        self.assertEqual(sample.status(self.site, 's')['phase'], 'choose')
        self.assertFalse((self.root / 's-b-f2/request.json').exists())
        self.candidate()
        called = self.scheduler.call_count
        result = sample.advance(self.site, 's', action='candidate', magnitude_threshold=.0125, reason='Retry same proposal')
        self.assertEqual(result['reused_candidate'], 'c1')
        self.assertEqual(self.scheduler.call_count, called)
        sample.advance(self.site, 's', action='select', selection='c1', reason='Calibration gate passed')
        self.assertTrue((self.root / 's/selection.json').exists())
        self.assertTrue((self.root / 's-b-f2/request.json').exists())
        self.assertFalse((self.root / 's-c1-f0/request.json').exists())
        with self.assertRaisesRegex(ValueError, 'frozen'):
            sample.advance(self.site, 's', action='select', selection='b', reason='Cannot switch after seeing validation')
        self.finish('s-b-f2')
        sample.advance(self.site, 's')
        request = sample.read(self.root / 's-c1-f2/request.json')
        self.assertEqual(request['intent']['parent_run_id'], 's-b-f2')
        self.assertEqual(request['intent']['sample_context']['role'], 'validation')
        self.assertEqual(request['intent']['sample_context']['selection_sha256'], control.sha256(self.root / 's/selection.json'))
        self.finish('s-c1-f2', {'gene_transcripts': 96, 'normalized_blank_ratio': .1})
        sample.advance(self.site, 's')
        self.assertTrue((self.root / 's/release.json').exists())
        production = sample.read(self.root / 's-c1-f0/request.json')
        self.assertIsNone(production['intent']['parent_run_id'])
        self.assertEqual(production['intent']['magnitude_threshold'], .0125)
        self.assertFalse((self.root / 's-b-f0/request.json').exists())
        self.finish('s-c1-f0')
        sample.advance(self.site, 's')
        request = sample.read(self.root / 's-export/request.json')
        self.assertEqual({c['run_id'] for c in request['intent']['children']}, {'s-c1-f0', 's-c1-f1', 's-c1-f2'})
        self.finish('s-export')
        result = sample.collect(self.site, 's')
        self.assertEqual(result['phase'], 'complete')
        called = self.scheduler.call_count
        sample.advance(self.site, 's')
        self.assertEqual(self.scheduler.call_count, called)
        self.assertLessEqual(called, result['budget']['max_jobs'])

    def test_validation_failure_stops_production_and_retuning(self):
        self.ready()
        self.candidate()
        sample.advance(self.site, 's', action='select', selection='c1', reason='Calibration passed')
        self.finish('s-b-f2')
        sample.advance(self.site, 's')
        self.finish('s-c1-f2', {'gene_transcripts': 50, 'normalized_blank_ratio': .1})
        called = self.scheduler.call_count
        result = sample.advance(self.site, 's')
        self.assertEqual(result['phase'], 'review_required')
        self.assertFalse((self.root / 's/release.json').exists())
        self.assertFalse((self.root / 's-c1-f0/request.json').exists())
        with self.assertRaises(ValueError):
            sample.advance(self.site, 's', action='candidate', magnitude_threshold=.015, reason='Retune on validation')
        self.assertEqual(self.scheduler.call_count, called)

    def test_candidate_budget_and_calibration_gate_are_enforced(self):
        self.ready({'max_candidates': 1})
        sample.advance(self.site, 's', action='candidate', magnitude_threshold=.02,
                       reason='One candidate only', assessment=self.assessment())
        self.finish('s-c1-f1', {'gene_transcripts': 40, 'normalized_blank_ratio': .1})
        with self.assertRaisesRegex(ValueError, 'budget'):
            sample.advance(self.site, 's', action='candidate', magnitude_threshold=.015, reason='Over budget')
        with self.assertRaisesRegex(ValueError, 'calibration gate'):
            sample.advance(self.site, 's', action='select', selection='c1', reason='Should reject low retention')
        result = sample.advance(self.site, 's', action='select', selection='b', reason='Retain baseline after failed candidate')
        self.assertEqual(result['selection']['id'], 'b')

    def test_uncertain_submission_is_retained_without_replay(self):
        with patch.object(control.subprocess, 'run', side_effect=subprocess.TimeoutExpired('sbatch', 45)):
            with self.assertRaises(subprocess.TimeoutExpired):
                sample.create(self.site, 's')
        with patch.object(control, 'status', return_value={'workflow_state': 'submission_unknown'}):
            called = self.scheduler.call_count
            result = sample.advance(self.site, 's')
            self.assertEqual(result['phase'], 'review_required')
            self.assertEqual(self.scheduler.call_count, called)

    def test_creation_and_input_contract_fail_closed(self):
        for options in ({'max_parallel': True}, {'calibration_count': 2}, {'unknown': 1}, []):
            with self.assertRaises(ValueError):
                sample.create(self.site, 'invalid', options)
        self.scheduler.assert_not_called()
        sample.create(self.site, 's')
        with patch.object(control, 'acquisition', return_value={'fovs': [0, 1, 2], 'files': [{'changed': True}]}):
            with self.assertRaisesRegex(ValueError, 'acquisition changed'):
                sample.advance(self.site, 's')

    def test_parallel_budget_leaves_excess_jobs_unscheduled(self):
        with patch.object(control, 'acquisition', return_value={'fovs': [0, 1, 2, 3], 'files': []}):
            sample.create(self.site, 's', {'calibration_count': 2, 'max_parallel': 1})
            self.finish('s-survey', survey=True)
            root = self.root / 's-survey'
            artifact = root / 'outputs/survey.json'
            artifact.write_text(json.dumps({'split': {'calibration': [0, 1], 'validation': [2], 'production': [3]}}))
            receipt = sample.read(root / 'receipt.json')
            receipt['outputs'][0]['sha256'] = control.sha256(artifact)
            (root / 'receipt.json').write_text(json.dumps(receipt))
            sample.advance(self.site, 's')
            self.assertTrue((self.root / 's-b-f0/request.json').exists())
            self.assertFalse((self.root / 's-b-f1/request.json').exists())
            sample.advance(self.site, 's')
            self.assertFalse((self.root / 's-b-f1/request.json').exists())
            self.finish('s-b-f0')
            sample.advance(self.site, 's')
            self.assertTrue((self.root / 's-b-f1/request.json').exists())

    def test_retained_baseline_validation_artifacts_are_checked_before_release(self):
        self.ready()
        sample.advance(self.site, 's', action='select', selection='b', reason='Retain documented baseline')
        self.finish('s-b-f2')
        (self.root / 's-b-f2/outputs/qc.json').write_text('tampered')
        called = self.scheduler.call_count
        with self.assertRaisesRegex(ValueError, 'Output artifact'):
            sample.advance(self.site, 's')
        self.assertFalse((self.root / 's/release.json').exists())
        self.assertEqual(self.scheduler.call_count, called)

    def test_zero_candidates_and_missing_diagnosis_do_not_spend_candidate_budget(self):
        self.ready()
        called = self.scheduler.call_count
        with self.assertRaisesRegex(ValueError, 'assessment'):
            sample.advance(self.site, 's', action='candidate', magnitude_threshold=.02, reason='Try two values')
        self.assertEqual(self.scheduler.call_count, called)
        self.assertFalse((self.root / 's/candidate-c1.json').exists())
        result = sample.advance(self.site, 's', action='select', selection='b', reason='No supported tuning hypothesis')
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['selection']['id'], 'b')

    def test_candidate_needs_magnitude_evidence_and_preserves_native_units(self):
        self.ready()
        data = self.assessment()
        data['evidence'] = data['evidence'][:1]
        called = self.scheduler.call_count
        with self.assertRaisesRegex(ValueError, 'magnitude-band'):
            sample.advance(self.site, 's', action='candidate', magnitude_threshold=.011,
                           reason='Blank ratio alone', assessment=data)
        with self.assertRaisesRegex(ValueError, 'units at 1'):
            sample.advance(self.site, 's', action='candidate', magnitude_threshold=1,
                           reason='Wrong native units', assessment=self.assessment())
        self.assertEqual(self.scheduler.call_count, called)


class SurveyExportTests(unittest.TestCase):
    def test_image_only_split_is_disjoint_deterministic_and_covers_extreme(self):
        rows = [{'fov': i, 'background': x, 'contrast': x, 'bright_fraction': .2,
                 'nuclei_foreground_fraction': .3} for i, x in enumerate([0, 100, 101])]
        expected = {'calibration': [1], 'validation': [0], 'production': [2]}
        self.assertEqual(choose_fovs(rows, 1, 1), expected)
        self.assertEqual(choose_fovs(list(reversed(rows)), 1, 1), expected)
        with self.assertRaises(ValueError):
            choose_fovs(rows, 2, 1)

    def test_aggregation_preserves_fov_identity_and_recounts_molecules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            children = []
            for fov in (0, 1):
                directory = root / f'child{fov}'
                output = directory / 'outputs'
                output.mkdir(parents=True)
                table = pd.DataFrame({'cell_id': [5, 5, 0], 'target': ['A', 'B', 'Blank-1'],
                                       'source_fov': fov, 'z': 0, 'y': [1, 2, 3], 'x': [3, 2, 1]})
                table.to_csv(output / 'transcripts.csv', index=False)
                obs = pd.DataFrame({'mask_label': [5], 'source_fov': fov}, index=[f'fov{fov}_cell5'])
                anndata.AnnData(sparse.csr_matrix([[1, 1]], dtype=np.int64), obs=obs,
                                var=pd.DataFrame(index=['A', 'B'])).write_h5ad(output / 'counts.h5ad')
                (directory / 'request.json').write_text('{}')
                receipt = {'status': 'passed', 'request_sha256': control.sha256(directory / 'request.json'),
                           'qc': {'gene_transcripts': 2, 'blank_transcripts': 1, 'cells': 1,
                                  'count_sum': 2, 'assigned_gene_transcripts': 2,
                                  'gene_assignment_fraction': 1., 'normalized_blank_ratio': .5},
                           'outputs': [{'path': 'outputs/' + p.name, 'sha256': control.sha256(p)} for p in output.iterdir()]}
                (directory / 'receipt.json').write_text(json.dumps(receipt))
                children.append({'directory': str(directory), 'fov': fov, 'run_id': f'child{fov}',
                                 'receipt_sha256': control.sha256(directory / 'receipt.json')})
            final = root / 'final'
            final.mkdir()
            intent = {'children': children, 'sample_id': 'test', 'release_sha256': 'fixed',
                      'release': {'magnitude_threshold': .01}}
            qc = export_sample(final, intent)
            self.assertEqual(qc['count_sum'], 4)
            result = pd.read_csv(final / 'outputs/transcripts.csv')
            self.assertTrue(result.transcript_id.is_unique)
            self.assertEqual(result.groupby('source_fov').size().tolist(), [3, 3])
            counts = anndata.read_h5ad(final / 'outputs/counts.h5ad')
            np.testing.assert_array_equal(counts.X.toarray(), [[1, 1], [1, 1]])
            self.assertIn('no stitched', counts.uns['coordinate_frame'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
