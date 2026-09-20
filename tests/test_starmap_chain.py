"""STARmap chemistry, native decoder and 3D assignment regression checks (Slurm)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime'
sys.path[:0] = [str(RUNTIME), str(RUNTIME / 'ist_runtime')]
from ist_runtime import control
from ist_runtime.starmap import build_config, compile_genes
from starmap_qc import assign_zyx
from pystar.infrastructure import load_config
from pystar.decoding import Decoder, compatible_base_calling


class STARmapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'source').mkdir()
        self.csv = self.root / 'source/genes.csv'
        self.csv.write_text('Aldoc,CAAAC\nAp2b1,CCAAC\nCst3,CCCCC\n')

    def test_native_decoder_matches_author_orientation_and_channel_origin(self):
        expected = {'Aldoc': '1001', 'Ap2b1': '1010', 'Cst3': '0000'}
        self.assertEqual(compile_genes(self.csv), expected)
        config = build_config(self.root, self.root / 'out', .1, [346.255, 94.644, 94.644])
        path = self.root / 'config.json'
        path.write_text(json.dumps(config))
        decoder = Decoder(load_config(path))
        self.assertEqual(decoder.gene_map, {c: g for g, c in expected.items()})
        for code in expected.values():
            self.assertTrue(decoder._validate_end_bases(code))
        self.assertFalse(decoder._validate_end_bases('1000'))
        tensor = np.zeros((3, 4, 4), dtype=np.float32)
        for n, code in enumerate(expected.values()):
            for r, ch in enumerate(code):
                tensor[n, r, int(ch)] = 1
        calls, scores, valid = compatible_base_calling(tensor)
        self.assertTrue(valid.all())
        self.assertEqual([''.join(map(str, row)) for row in calls], list(expected.values()))
        tensor[0, 0] = [1, 1, 0, 0]
        self.assertFalse(compatible_base_calling(tensor)[2][0])

    def test_invalid_or_ambiguous_gene_sequences_fail(self):
        for text in ('G,CAANC\n', 'G,CAAAC\nH,CAAAC\n', 'G,CAAAC\nG,CCAAC\n', 'G,AAAAA\n', ''):
            self.csv.write_text(text)
            with self.assertRaises(ValueError):
                compile_genes(self.csv)

    def test_3d_assignment_preserves_axes_labels_and_boundary_rules(self):
        mask = np.zeros((3, 4, 5), dtype=np.uint32)
        mask[1, 2, 3] = 19
        mask[2, 1, 3] = 5
        np.testing.assert_array_equal(assign_zyx(mask, [[1, 2, 3], [2, 1, 3], [.5, 2, 3], [0, 0, 0]]), [19, 5, 19, 0])
        for bad in ([[float('nan'), 0, 0]], [[-.1, 0, 0]], [[3, 0, 0]], [[0, 0, 4.1]]):
            with self.assertRaises(ValueError):
                assign_zyx(mask, bad)

    def test_route_parameters_fail_before_scheduler_or_input_access(self):
        site = {'route': 'starmap-pystar', 'runs_root': str(self.root)}
        with patch.object(control.subprocess, 'run') as scheduler, patch.object(control, 'acquisition') as acquisition:
            for kwargs in ({'fov': 0}, {'fov': 1, 'magnitude_threshold': .1},
                           {'fov': 1, 'spot_threshold': float('nan')}, {'fov': 1, 'spot_threshold': 0},
                           {'fov': 1, 'parent_run_id': 'other'}):
                with self.assertRaises(ValueError):
                    control.submit(site, 'valid-run', **kwargs)
            scheduler.assert_not_called()
            acquisition.assert_not_called()

    def test_starmap_submission_is_idempotent_and_runs_native_worker(self):
        site = {'route': 'starmap-pystar', 'runs_root': str(self.root),
                'numerical_python': sys.executable, 'partition': 'test'}
        with patch.object(control, 'acquisition', return_value={'files': []}), \
             patch.object(control, 'check_pipeline', return_value='pinned'), \
             patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '12345\n', '')) as scheduler:
            first = control.submit(site, 'run-a', 1)
            with patch.object(control, 'status', return_value={'job_id': '12345'}):
                second = control.submit(site, 'run-a', 1)
            self.assertEqual(first['job_id'], second['job_id'])
            self.assertTrue(second['reused_existing_run'])
            with self.assertRaisesRegex(ValueError, 'different request'):
                control.submit(site, 'run-a', 1, spot_threshold=.15)
            scheduler.assert_called_once()
            self.assertIn('/code/starmap_worker.py', (self.root / 'run-a/job.sh').read_text())

    def test_comparison_rejects_cross_assay_and_never_invents_starmap_fdr(self):
        site = {'runs_root': str(self.root)}
        intent = {'route': 'starmap-pystar', 'source_fov': 1, 'inputs': {}, 'pipeline_commit': 'pinned',
                  'worker_sources': {}, 'numerical_python': sys.executable}
        for name in ('baseline', 'candidate'):
            folder = self.root / name
            folder.mkdir()
            (folder / 'request.json').write_text(json.dumps({'intent': intent}))
            (folder / 'receipt.json').write_text(json.dumps({'environment': {}}))
        with patch.object(control, 'collect', return_value={'qc': {'gene_transcripts': 100}}):
            comparison = control.compare(site, 'baseline', 'candidate')
            self.assertFalse(comparison['candidate_selected'])
            self.assertEqual(comparison['decision'], 'review_required')
            changed = dict(intent, route='merfish-pipefish')
            (self.root / 'candidate/request.json').write_text(json.dumps({'intent': changed}))
            with self.assertRaisesRegex(ValueError, 'analysis route'):
                control.compare(site, 'baseline', 'candidate')


if __name__ == '__main__':
    unittest.main(verbosity=2)
