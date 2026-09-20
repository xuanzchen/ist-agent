"""Single-ROI orchestration, assay binding and honest multi-method delivery."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import unittest

from test_workspace import WorkspaceFixture
from ist_runtime import control, delivery, sample, workspace
from ist_runtime.segmentation import method_contract


class RoiWorkspaceTests(WorkspaceFixture):
    def setUp(self):
        super().setUp()
        self.data = self.root / 'star'
        (self.data / 'source').mkdir(parents=True)
        (self.data / 'source/genes.csv').write_text('G,CCCCC\n')
        stain = self.data / 'images/round1/tile_1/image_ch4.tif'
        stain.parent.mkdir(parents=True)
        stain.write_text('fixture')
        provider = self.root / 'provider'
        provider.mkdir()
        machine = json.loads(self.site_file.read_text())
        machine['routes'] = {'starmap-pystar': {'dataset_root': str(self.data), 'pipeline_root': str(provider),
                             'numerical_python': sys.executable, 'pipeline_commit': 'pinned'}}
        machine['methods'] = {'clustermap': {'pipeline_root': str(provider), 'numerical_python': sys.executable,
                                            'pipeline_commit': method_contract()['commit']}}
        self.site_file.write_text(json.dumps(machine))
        self.site = control.site_config('starmap-pystar')
        self.inputs = {'fovs': [1], 'assay': 'STARmap PLUS', 'shape_zyx': [30, 512, 512],
                       'crop': {'z': [0, 30], 'y': [1280, 1792], 'x': [1280, 1792]},
                       'coordinate_frame': 'ROI-local ZYX', 'limits': ['No reference cells'],
                       'processing_history': 'Author deconvolved',
                       'files': [{'path': str(stain.relative_to(self.data)), 'sha256': control.sha256(stain)}]}
        for target, value in [('acquisition', self.inputs), ('check_pipeline', 'pinned'),
                              ('status', {'workflow_state': 'submitted', 'scheduler_state': 'RUNNING'})]:
            mock = patch.object(control, target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '12345\n', ''))
        self.scheduler = mock.start()
        self.addCleanup(mock.stop)

    def create(self):
        site, rid, options = self.prepare()
        self.site = site
        sample.create(site, rid, options)
        return rid

    def finish(self, rid, candidate=False):
        child = control.run_directory(self.site, rid)
        (child / 'outputs').mkdir()
        qc = {'gene_transcripts': 10, 'background_transcripts': 0, 'cells': 2 if candidate else 3,
              'count_sum': 6 if candidate else 4, 'assigned_gene_transcripts': 6 if candidate else 4,
              'gene_assignment_fraction': .6 if candidate else .4, 'count_conservation': True}
        for name in ('transcripts.csv', 'cells.csv', 'counts.h5ad', 'overlay.png'):
            (child / 'outputs' / name).write_text('fixture')
        (child / 'outputs/qc.json').write_text(json.dumps(qc))
        if candidate:
            comparison = {'candidate_selected': False, 'decision': 'review_required',
                          'baseline_assigned': 4, 'candidate_assigned': 6,
                          'criterion': 'Descriptive comparison only', 'limitation': 'Groups are not cell boundaries'}
            (child / 'outputs/comparison.json').write_text(json.dumps(comparison))
        else:
            for name in ('nuclei.tif', 'cells.tif'):
                (child / 'outputs' / name).write_text('fixture')
            (child / 'input-verification.json').write_text(json.dumps({'spacing_nm_zyx': [346.2, 94.6, 94.6], 'scale_status': 'TIFF metadata'}))
            (child / 'codebook-verification.json').write_text(json.dumps({'gene_to_zero_based_colors': {'G': '0000'}}))
            (child / 'pystar-config.json').write_text('{}')
            (child / 'registration.json').write_text('{}')
        artifacts = list((child / 'outputs').iterdir()) + [p for p in child.glob('*.json') if p.name not in ('request.json', 'job.json')]
        receipt = {'status': 'passed', 'job_id': '12345', 'request_sha256': control.sha256(child / 'request.json'),
                   'qc': qc, 'limitations': ['No reference cells'],
                   'outputs': [{'path': str(p.relative_to(child)), 'sha256': control.sha256(p)} for p in artifacts]}
        (child / 'receipt.json').write_text(json.dumps(receipt))

    def test_assay_inheritance_and_changed_attempt_preserve_geometry(self):
        _, rid, _ = self.prepare()
        spec = workspace.specification()
        self.assertEqual(spec['assay'], 'STARmap PLUS')
        self.assertTrue(spec['codebook_path'].endswith('source/genes.csv'))
        self.assertEqual(spec['coordinates']['crop']['y'], [1280, 1792])
        self.assertEqual(control.site_config()['route'], 'starmap-pystar')
        with self.assertRaisesRegex(ValueError, 'differs'):
            control.site_config('merfish-pipefish')
        self.assertEqual(self.prepare()[1], rid)
        self.assertNotEqual(self.prepare(restart=True)[1], rid)
        self.assertTrue((self.home / '.ist/runs' / rid / 'experiment.yaml').is_file())

    def test_no_fabricated_holdout_or_geometry_override(self):
        with self.assertRaisesRegex(ValueError, 'options'):
            self.prepare(options={'validation_count': 1})
        self.prepare()
        path = self.home / 'experiment.yaml'
        path.write_text(path.read_text().replace('axes: ZYX', 'axes: XYZ'))
        with self.assertRaisesRegex(ValueError, 'Coordinate overrides'):
            self.prepare()

    def test_single_roi_baseline_recovers_and_cannot_tune_or_promote(self):
        rid = self.create()
        self.assertEqual(sample.status(self.site, rid)['phase'], 'analysis')
        sample.advance(self.site, rid)
        self.scheduler.assert_called_once()
        self.finish(rid + '-b-f1')
        status = sample.collect(self.site, rid)
        self.assertEqual(status['scope'], 'single_roi')
        self.assertEqual(status['split'], {'analysis': [1]})
        self.assertIsNone(status['validation']['eligible'])
        for kwargs in ({'action': 'select', 'selection': 'b'},
                       {'action': 'candidate', 'magnitude_threshold': .02},
                       {'action': 'candidate', 'reason': 'No specified method'}):
            with self.assertRaises(ValueError):
                sample.advance(self.site, rid, **kwargs)
        self.assertFalse((self.home / '.ist/runs' / rid / 'release.json').exists())

    def test_bounded_clustermap_reuses_parent_and_keeps_primary_territories(self):
        rid = self.create()
        with self.assertRaisesRegex(ValueError, 'completed baseline'):
            sample.advance(self.site, rid, action='candidate', method='clustermap', reason='Compare assignments')
        self.finish(rid + '-b-f1')
        baseline = delivery.publish(self.site, rid)
        result = sample.advance(self.site, rid, action='candidate', method='clustermap', reason='Compare the observed 40% assignment coverage')
        self.assertEqual(result['phase'], 'segmentation')
        self.assertEqual(self.scheduler.call_count, 2)
        request = sample.read(self.home / '.ist/runs' / (rid + '-clustermap-f1') / 'request.json')
        self.assertEqual(request['intent']['parent_run_id'], rid + '-b-f1')
        sample.advance(self.site, rid, action='candidate', method='clustermap', reason='Resume same comparison')
        self.assertEqual(self.scheduler.call_count, 2)
        with self.assertRaisesRegex(ValueError, 'budget'):
            sample.advance(self.site, rid, action='candidate', method='clustermap', reason='Changed settings', assessment={'xy_radius': 60})
        partial = delivery.publish(self.site, rid)
        self.assertFalse(partial['published_current'])
        self.assertEqual(Path(baseline['revision']), (self.home / 'results').resolve())
        self.finish(rid + '-clustermap-f1', candidate=True)
        comparison = sample.compare(self.site, rid)['comparisons']['clustermap']
        self.assertFalse(comparison['candidate_selected'])
        delivered = delivery.publish(self.site, rid)
        manifest = delivery.verify(Path(delivered['revision']))
        self.assertEqual(manifest['selection']['id'], 'b')
        self.assertEqual(manifest['coordinates']['spacing_nm_zyx'], [346.2, 94.6, 94.6])
        self.assertIn('methods/clustermap/counts.h5ad', delivered['outputs'])
        self.assertIn('nuclei.tif', delivered['outputs'])
        self.assertFalse(any('clustermap/cells.tif' in path for path in delivered['outputs']))
        page = Path(delivered['report']).read_text()
        self.assertIn('ClusterMap molecule groups', page)
        self.assertNotIn('Normalized blank ratio', page)
        self.assertEqual(self.scheduler.call_count, 2)

    def test_uncertain_submission_is_retained_and_not_replayed(self):
        with patch.object(control.subprocess, 'run', side_effect=subprocess.TimeoutExpired('sbatch', 45)):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.create()
        with patch.object(control, 'status', return_value={'workflow_state': 'submission_unknown'}):
            result = sample.advance(self.site, workspace.active_run())
        self.assertEqual(result['phase'], 'review_required')
        self.scheduler.assert_not_called()


if __name__ == '__main__':
    unittest.main()
