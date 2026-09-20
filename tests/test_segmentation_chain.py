"""Segmentation identity, native coordinates, count semantics and durable jobs."""
from dataclasses import asdict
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

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime'
sys.path[:0] = [str(RUNTIME), str(RUNTIME / 'ist_runtime')]
from ist_runtime import control
from ist_runtime.contracts import SegmentationInput
from ist_runtime.segmentation import method_contract, resolve_parameters
from clustermap import native_inputs
from segmentation_worker import export


class SegmentationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = np.arange(3 * 5 * 7, dtype=np.uint16).reshape(3, 5, 7)
        self.table = pd.DataFrame({'z': [0., 1., 2., .5], 'y': [1., 2., 3., 4.],
                                   'x': [2., 3., 4., 6.], 'target': ['A', 'background', 'B', 'A'],
                                   'cell_id': [5, 0, 9, 0]})
        files = {name: {} for name in ('transcripts', 'stain', 'codebook', 'parent_request', 'parent_receipt')}
        self.inputs = SegmentationInput('baseline', [3, 5, 7], [.3, .1, .1], 'ROI-local ZYX', files)

    def test_native_axes_origin_rounding_and_row_identity(self):
        spots, stain = native_inputs(self.table, self.image, ['A', 'B'])
        np.testing.assert_array_equal(spots.transcript_id, [0, 2, 3])
        np.testing.assert_array_equal(spots.gene, [1, 2, 1])
        np.testing.assert_array_equal(spots.iloc[:, :3], [[3, 2, 1], [5, 4, 3], [7, 5, 2]])
        self.assertEqual(stain.shape, (5, 7, 3))
        self.assertEqual(stain[3, 4, 2], self.image[2, 3, 4])
        for value in (-.01, 6.01, float('nan')):
            bad = self.table.copy()
            bad.loc[0, 'x'] = value
            with self.assertRaises(ValueError):
                native_inputs(bad, self.image, ['A', 'B'])

    def test_contract_rejects_mismatched_image_targets_and_labels(self):
        self.inputs.validate_arrays(self.table, self.image, ['A', 'B'])
        with self.assertRaises(ValueError):
            self.inputs.validate_arrays(self.table, self.image.transpose(0, 2, 1), ['A', 'B'])
        with self.assertRaises(ValueError):
            self.inputs.validate_arrays(self.table, self.image, ['A'])
        for value in (-1, .5, float('nan')):
            bad = self.table.copy()
            bad.loc[0, 'cell_id'] = value
            with self.assertRaises(ValueError):
                self.inputs.validate_arrays(bad, self.image, ['A', 'B'])
        for changes in ({'axes': 'XYZ'}, {'origin': 1}, {'spacing_um_zyx': [1, 1, 0]}):
            with self.assertRaises(ValueError):
                SegmentationInput(**(asdict(self.inputs) | changes))

    def test_native_zero_noise_and_gapped_labels_count_once(self):
        native, _ = native_inputs(self.table, self.image, ['A', 'B'])
        native['clustermap'] = [0, 7, -1]
        qc = export(self.root, self.table, native, self.image, ['A', 'B'], self.inputs,
                    {'assigned_gene_transcripts': 2})
        result = pd.read_csv(self.root / 'outputs/transcripts.csv')
        np.testing.assert_array_equal(result.cell_id, [1, 0, 8, 0])
        np.testing.assert_array_equal(result.baseline_cell_id, self.table.cell_id)
        np.testing.assert_array_equal(result[['z', 'y', 'x']], self.table[['z', 'y', 'x']])
        counts = anndata.read_h5ad(self.root / 'outputs/counts.h5ad')
        np.testing.assert_array_equal(counts.X.toarray(), [[1, 0], [0, 1]])
        self.assertEqual(qc['count_sum'], 2)
        comparison = json.loads((self.root / 'outputs/comparison.json').read_text())
        self.assertEqual(comparison['decision'], 'review_required')
        self.assertFalse(comparison['candidate_selected'])
        self.assertFalse((self.root / 'outputs/cells.tif').exists())

    def test_parameters_reject_unknown_nonfinite_and_wrong_types(self):
        spec = method_contract()['parameters']
        self.assertEqual(resolve_parameters(spec, {})['xy_radius'], 50)
        for bad in ({'rotation': 90}, {'xy_radius': True}, {'xy_radius': 50.5},
                    {'pct_filter': float('nan')}, {'z_radius': 0}, []):
            with self.assertRaises(ValueError):
                resolve_parameters(spec, bad)

    def parent_fixture(self):
        parent = self.root / 'baseline'
        (parent / 'outputs').mkdir(parents=True)
        data = self.root / 'data'
        stain = data / 'images/round1/tile_1/image_ch4.tif'
        stain.parent.mkdir(parents=True)
        stain.write_bytes(b'fixture; numerical validation is tested separately')
        self.table.to_csv(parent / 'outputs/transcripts.csv', index=False)
        (parent / 'codebook-verification.json').write_text('{}')
        (parent / 'input-verification.json').write_text(json.dumps({'spacing_nm_zyx': [300, 100, 100]}))
        intent = {'route': 'starmap-pystar', 'source_fov': 1,
                  'inputs': {'shape_zyx': [3, 5, 7], 'coordinate_frame': 'ROI-local ZYX',
                             'files': [{'path': str(stain.relative_to(data)), 'sha256': control.sha256(stain)}]}}
        (parent / 'request.json').write_text(json.dumps({'intent': intent, 'site': {'dataset_root': str(data)}}))
        receipt = {'status': 'passed', 'request_sha256': control.sha256(parent / 'request.json'),
                   'qc': {}, 'limitations': [], 'outputs': [
                       {'path': name, 'sha256': control.sha256(parent / name)} for name in
                       ('outputs/transcripts.csv', 'codebook-verification.json', 'input-verification.json')]}
        (parent / 'receipt.json').write_text(json.dumps(receipt))
        provider = self.root / 'provider'
        (provider / 'ClusterMap').mkdir(parents=True)
        (provider / 'ClusterMap/clustermap.py').write_text('# fixture\n')
        return {'route': 'starmap-pystar', 'runs_root': str(self.root), 'partition': 'test',
                'methods': {'clustermap': {'pipeline_root': str(provider), 'numerical_python': sys.executable,
                                           'pipeline_commit': method_contract()['commit']}}}

    def test_candidate_reuses_verified_parent_and_submits_once(self):
        site = self.parent_fixture()
        kwargs = dict(stage='segmentation', method='clustermap', parent_run_id='baseline')
        with patch.object(control, 'check_pipeline'), patch.object(control.subprocess, 'run',
                return_value=subprocess.CompletedProcess([], 0, '12345\n', '')) as scheduler:
            first = control.submit(site, 'candidate', **kwargs)
            with patch.object(control, 'status', return_value={'job_id': '12345'}):
                second = control.submit(site, 'candidate', **kwargs)
            self.assertEqual(first['job_id'], second['job_id'])
            self.assertTrue(second['reused_existing_run'])
            with self.assertRaisesRegex(ValueError, 'different request'):
                control.submit(site, 'candidate', **kwargs, parameters={'xy_radius': 40})
            scheduler.assert_called_once()
        request = json.loads((self.root / 'candidate/request.json').read_text())
        self.assertEqual(request['intent']['inputs']['parent_run_id'], 'baseline')
        self.assertEqual(set(request['intent']['worker_sources']),
                         {p.name for p in (self.root / 'candidate/code').iterdir()})
        self.assertIn('/code/segmentation_worker.py', (self.root / 'candidate/job.sh').read_text())
        self.assertNotIn('starmap_worker.py', request['intent']['worker_sources'])

    def test_changed_parent_and_wrong_stage_fail_before_launch(self):
        site = self.parent_fixture()
        kwargs = dict(stage='segmentation', method='clustermap', parent_run_id='baseline')
        with patch.object(control, 'launch') as launch, patch.object(control, 'check_pipeline'):
            with self.assertRaises(ValueError):
                control.submit(site, 'candidate', **kwargs, spot_threshold=.1)
            (self.root / 'baseline/outputs/transcripts.csv').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'Output artifact'):
                control.submit(site, 'candidate', **kwargs)
            launch.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
