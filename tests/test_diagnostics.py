"""Diagnostic lineage, numerical evidence and stage-specific tuning contracts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import tifffile

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime'
sys.path[:0] = [str(RUNTIME), str(RUNTIME / 'ist_runtime')]
from ist_runtime import control, diagnostics
from diagnostic_worker import measure, render


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.site = {'runs_root': str(self.root / 'runs'), 'partition': 'test'}
        self.parent = Path(self.site['runs_root']) / 'b'
        self.output = self.parent / 'outputs'
        self.output.mkdir(parents=True)
        raw = self.root / 'data/raw_images'
        raw.mkdir(parents=True)
        mask = np.zeros((48, 48), dtype=np.uint16)
        mask[8:24, 8:24] = 7
        tifffile.imwrite(self.output / 'cells.tif', mask)
        self.table = pd.DataFrame({'target': ['A', 'A', 'Blank-1'], 'cell_id': [7, 0, 0],
            'x': [12, 35, 3], 'y': [14, 36, 4], 'z': 0, 'is_blank': [False, False, True], 'source_fov': 1})
        self.table.to_csv(self.output / 'transcripts.csv', index=False)
        files = []
        for name in ['nuclei-fov_001-Z0-H0-C0.tiff', 'primary_images-fov_001-Z0-H0-C0.tiff',
                     'primary_images-fov_001-Z0-H0-C1.tiff']:
            path = raw / name
            tifffile.imwrite(path, (mask * 100).astype(np.uint16))
            files.append({'path': 'raw_images/' + name, 'sha256': control.sha256(path)})
        self.qc = {'gene_transcripts': 2, 'blank_transcripts': 1, 'assigned_gene_transcripts': 1,
                   'gene_assignment_fraction': .5, 'normalized_blank_ratio': .5, 'cells': 1}
        request = {'site': {'dataset_root': str(self.root / 'data'), 'numerical_python': sys.executable},
                   'intent': {'source_fov': 1, 'magnitude_threshold': .01, 'inputs': {'files': files}}}
        (self.parent / 'request.json').write_text(json.dumps(request))
        self.receipt(self.parent, self.qc)

    def receipt(self, root, qc):
        (root / 'receipt.json').write_text(json.dumps({'status': 'passed', 'qc': qc, 'limitations': [],
            'request_sha256': control.sha256(root / 'request.json'),
            'outputs': [{'path': 'outputs/' + p.name, 'sha256': control.sha256(p)} for p in (root / 'outputs').iterdir()]}))

    def diagnostic(self):
        with patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '123\n', '')):
            result = diagnostics.submit(self.site, 'd', 'b')
        root = Path(result['run_directory'])
        request = json.loads((root / 'request.json').read_text())
        qc = render(root, request['intent'])
        self.receipt(root, qc)
        return root

    def assessment(self):
        return {'objective': 'normalized_blank_ratio', 'diagnostics': ['d'],
            'evidence': [{'run_id': 'd', 'metric': 'global.normalized_blank_ratio', 'value': .5}],
            'issue': 'Explore noise burden', 'hypothesis': 'Weak calls may include noise',
            'expected_change': 'Reduce blank proxy', 'tradeoff': 'Gene loss', 'stop_condition': 'Reject retention below 90%'}

    def test_render_preserves_sources_coordinates_and_counts_without_visual_claim(self):
        root = self.diagnostic()
        result = diagnostics.collect(self.site, 'd')
        report = result['diagnostics']
        self.assertFalse(result['qc']['visual_review_performed'])
        self.assertEqual(report['metrics']['global.gene_transcripts'], 2)
        self.assertEqual(report['metrics']['roi0.unassigned_gene_transcripts'], 1)
        self.assertEqual(report['panels'][1]['bounds_xyxy'], [0, 0, 48, 48])
        self.assertTrue(all(Path(p['path']).is_file() for p in result['images']))
        self.assertIn('not missed detection', report['interpretation']['gene_assignment_fraction'])
        self.assertEqual(diagnostics.assess_candidate(self.site, self.assessment(), ['b'])['diagnostic_receipts'],
                         {'d': control.sha256(root / 'receipt.json')})

    def test_wrong_stage_fabricated_values_and_validation_evidence_are_rejected(self):
        self.diagnostic()
        with self.assertRaisesRegex(ValueError, 'never validation'):
            diagnostics.assess_candidate(self.site, self.assessment(), ['validation-b'])
        data = self.assessment()
        data['objective'] = 'gene_assignment_fraction'
        with self.assertRaisesRegex(ValueError, 'not detection sensitivity'):
            diagnostics.assess_candidate(self.site, data, ['b'])
        for value in (.2, float('nan'), True):
            data = self.assessment()
            data['evidence'][0]['value'] = value
            with self.assertRaisesRegex(ValueError, 'computed value'):
                diagnostics.assess_candidate(self.site, data, ['b'])

    def test_tampered_image_or_parent_cannot_be_used_as_evidence(self):
        root = self.diagnostic()
        panel = root / 'outputs/overview.png'
        original = panel.read_bytes()
        panel.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Output artifact'):
            diagnostics.collect(self.site, 'd')
        panel.write_bytes(original)
        (self.output / 'transcripts.csv').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'input changed'):
            diagnostics.collect(self.site, 'd')

    def test_mismatched_counts_and_out_of_bounds_coordinates_fail(self):
        mask = tifffile.imread(self.output / 'cells.tif')
        with self.assertRaisesRegex(ValueError, 'parent QC'):
            measure(self.table, mask, {**self.qc, 'gene_transcripts': 20})
        self.table.loc[0, 'x'] = 48
        with self.assertRaisesRegex(ValueError, 'outside'):
            measure(self.table, mask, self.qc)


if __name__ == '__main__':
    unittest.main(verbosity=2)
