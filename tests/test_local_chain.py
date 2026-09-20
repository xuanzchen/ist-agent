"""Regression checks for scheduler replay, artifact integrity and cell counts.

Run with the numerical environment inside Slurm; no scheduler jobs are submitted.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages/iST/runtime'))
from ist_runtime import control
from ist_runtime.qc import count_assigned, map_native_assignments
import numpy as np
import pandas as pd


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.site = {'runs_root': self.temp.name, 'numerical_python': sys.executable, 'partition': 'test'}
        for name, value in [('acquisition', {'files': []}), ('check_pipeline', 'pinned')]:
            patched = patch.object(control, name, return_value=value)
            patched.start()
            self.addCleanup(patched.stop)

    def test_duplicate_submit_does_not_create_another_job(self):
        with patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '12345\n', '')) as run:
            first = control.submit(self.site, 'run-a', 0)
            with patch.object(control, 'status', return_value={'job_id': '12345'}):
                second = control.submit(self.site, 'run-a', 0)
            self.assertEqual(first['job_id'], second['job_id'])
            self.assertTrue(second['reused_existing_run'])
            self.assertEqual(run.call_count, 1)
            with self.assertRaisesRegex(ValueError, 'different request'):
                control.submit(self.site, 'run-a', 0, 0.02)
            self.assertEqual(run.call_count, 1)

    def test_ambiguous_submission_is_never_automatically_replayed(self):
        with patch.object(control.subprocess, 'run', side_effect=subprocess.TimeoutExpired('sbatch', 45)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                control.submit(self.site, 'run-a', 0)
            result = control.submit(self.site, 'run-a', 0)
            self.assertEqual(result['workflow_state'], 'submission_unknown')
            self.assertEqual(run.call_count, 1)

    def test_invalid_ids_and_parameters_are_rejected_before_submission(self):
        with patch.object(control.subprocess, 'run') as run:
            for run_id, fov, threshold in [('../escape', 0, .01), ('valid', 3, .01), ('valid', 0, float('nan')), ('valid', 0, 1)]:
                with self.assertRaises(ValueError):
                    control.submit(self.site, run_id, fov, threshold)
            run.assert_not_called()

    def test_collect_detects_modified_output(self):
        root = Path(self.temp.name) / 'run-a'
        root.mkdir()
        output = root / 'counts.h5ad'
        output.write_bytes(b'original')
        request = root / 'request.json'
        request.write_text('{}')
        receipt = {'status': 'passed', 'outputs': [{'path': output.name, 'sha256': control.sha256(output)}],
                   'qc': {}, 'limitations': [], 'request_sha256': control.sha256(request)}
        (root / 'receipt.json').write_text(json.dumps(receipt))
        self.assertEqual(control.collect(self.site, 'run-a')['status'], 'passed')
        output.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'differs'):
            control.collect(self.site, 'run-a')
        output.write_bytes(b'original')
        request.write_text('{"changed":true}')
        with self.assertRaisesRegex(ValueError, 'request differs'):
            control.collect(self.site, 'run-a')

    def test_status_wait_observes_receipt_without_resubmitting(self):
        root = Path(self.temp.name) / 'run-a'
        root.mkdir()
        (root / 'request.json').write_text('{}')
        (root / 'job.json').write_text('{"job_id":"12345"}')
        def complete(_seconds):
            (root / 'receipt.json').write_text('{"status":"passed"}')
        with patch.object(control.time, 'sleep', side_effect=complete) as sleep, \
                patch.object(control.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'COMPLETED\n', '')) as run:
            self.assertEqual(control.status(self.site, 'run-a')['workflow_state'], 'passed')
            sleep.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], 'squeue')
            sleep.reset_mock()
            self.assertEqual(control.status(self.site, 'run-a')['workflow_state'], 'passed')
            sleep.assert_not_called()
        for invalid in (-1, 21, float('nan'), True):
            with self.assertRaisesRegex(ValueError, 'wait_seconds'):
                control.status(self.site, 'run-a', invalid)


class StorageTests(unittest.TestCase):
    def test_runs_stay_in_the_configured_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs = root / 'runs'
            site = {'runs_root': str(runs)}
            self.assertEqual(control.run_directory(site, 'new-run'), runs / 'new-run')
            self.assertFalse(runs.exists())
            runs.mkdir()
            (root / 'outside').mkdir()
            (runs / 'escape').symlink_to(root / 'outside')
            with self.assertRaisesRegex(ValueError, 'escapes'):
                control.run_directory(site, 'escape')

    def test_venv_interpreter_and_decoder_source_use_the_selected_environment(self):
        import venv
        from ist_runtime.diagnostics import installed_decoder_core
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            environment = root / 'venv'
            venv.EnvBuilder(with_pip=False, symlinks=True).create(environment)
            python = environment / 'bin/python'
            self.assertTrue(python.is_symlink())
            site = {'version': 1, 'runs_root': str(root / 'runs'),
                    'dataset_root': str(root / 'data'), 'pipeline_root': str(root / 'provider'),
                    'numerical_python': str(python), 'partition': 'test'}
            config = root / 'site.json'
            config.write_text(json.dumps(site))
            with patch.dict(os.environ, {'IST_AGENT_SITE_FILE': str(config)}, clear=True):
                bound = control.site_config()
                self.assertEqual(bound['numerical_python'], str(python))
                prefix, packages = json.loads(subprocess.check_output(
                    [bound['numerical_python'], '-c',
                     "import json,sys,sysconfig; print(json.dumps([sys.prefix,sysconfig.get_path('purelib')]))"],
                    text=True))
                self.assertEqual(Path(prefix), environment)
                with self.assertRaisesRegex(ValueError, 'configured numerical Python'):
                    installed_decoder_core(bound['numerical_python'])
                core = Path(packages) / 'starfish/core'
                core.mkdir(parents=True)
                (core.parent / '__init__.py').write_text('')
                self.assertEqual(installed_decoder_core(bound['numerical_python']), core)
                site['numerical_python'] = 'relative/bin/python'
                config.write_text(json.dumps(site))
                with self.assertRaisesRegex(ValueError, 'absolute path'):
                    control.site_config()


class CountTests(unittest.TestCase):
    def test_native_labels_are_preserved_and_blanks_counted_separately(self):
        mask = np.array([[0, 5, 5], [19, 19, 0]], dtype=np.uint16)
        native = pd.Series([5, 5, 19, np.nan, 19])
        x, y = np.array([1, 2, 0, 0, 1]), np.array([0, 0, 1, 0, 1])
        mapped = map_native_assignments(native, mask, x, y)
        np.testing.assert_array_equal(mapped, [5, 5, 19, 0, 19])
        table = pd.DataFrame({'cell_id': mapped, 'target': ['A', 'A', 'Blank-1', 'A', 'B']})
        matrix, valid = count_assigned(table, [5, 19], ['A', 'B'])
        np.testing.assert_array_equal(matrix.toarray(), [[2, 0], [0, 1]])
        self.assertEqual(int(valid.sum()), 3)
        self.assertEqual(matrix.dtype, np.int64)
        self.assertEqual(len(table), 5)

    def test_assignment_disagreement_and_bad_native_ids_fail(self):
        mask = np.array([[5, 19]])
        for value in (19, 2, -1, 0, 5.5, 'bad'):
            with self.assertRaises((ValueError, TypeError)):
                map_native_assignments(pd.Series([value]), mask, np.array([0]), np.array([0]))

    def test_zero_transcripts_keeps_all_cells_and_gene_dimensions(self):
        matrix, _ = count_assigned(pd.DataFrame({'cell_id': [], 'target': []}), [5, 19], ['A', 'B'])
        self.assertEqual(matrix.shape, (2, 2))
        self.assertEqual(matrix.nnz, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
