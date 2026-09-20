"""Contracts describe native code; reading one must not import or execute it."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages/iST/runtime'))
from ist_runtime import control, pipeline


class PipelineContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'native').mkdir()
        (self.root / 'native/process.py').write_text('raise RuntimeError("Never execute during inspection")\n')
        self.contract = {
            'version': 1, 'name': 'native-example', 'assays': ['STARmap'],
            'source': {'repository': None, 'revision': None},
            'authorship': {'kind': 'human', 'authors': ['Lab']}, 'publications': ['doi:example'],
            'inputs': {'images': {'format': 'TIFF', 'description': 'ZYX stacks, pixel coordinates'}},
            'outputs': {'molecules': {'format': 'CSV', 'description': 'Gene and XYZ in pixels'}},
            'environment': {'requirements': ['Python']},
            'steps': [{'id': 'registration', 'algorithms': ['phase correlation'],
                       'code': ['native/process.py'], 'parameters': {'reference_round': 0}}],
            'entrypoints': [{'id': 'process', 'path': 'native/process.py',
                             'invocation': 'python native/process.py', 'execution': 'synchronous'}],
            'history': [{'date': '2026-09-17', 'actor': 'optimizer', 'action': 'optimized',
                         'description': 'Changed reference round, retaining original human authorship',
                         'code_revision': None, 'evidence': ['runs/comparison.json']}],
            'validation': {'status': 'unvalidated', 'scope': 'Contract test only', 'evidence': []}}

    def write(self, contract=None):
        (self.root / 'pipeline.yaml').write_text(yaml.safe_dump(contract or self.contract))

    def test_native_layout_authorship_publication_and_optimizer_history_coexist(self):
        self.write()
        result = pipeline.inspect(self.root)
        self.assertEqual(result['contract'], self.contract)
        self.assertFalse(result['execution_supported'])
        self.assertEqual(result['code']['referenced_files_sha256']['native/process.py'],
                         control.sha256(self.root / 'native/process.py'))
        self.assertEqual(pipeline.inspect(self.root / 'pipeline.yaml'), result)

    def test_missing_contract_and_missing_code_fail(self):
        with self.assertRaises(FileNotFoundError):
            pipeline.inspect(self.root)
        self.contract['steps'][0]['code'] = ['missing.py']
        self.write()
        with self.assertRaisesRegex(ValueError, 'existing file'):
            pipeline.inspect(self.root)

    def test_staged_contract_resolves_code_against_native_root(self):
        with tempfile.TemporaryDirectory() as staging:
            draft = Path(staging) / 'pipeline.yaml'
            draft.write_text(yaml.safe_dump(self.contract))
            result = pipeline.inspect(draft, source_root=self.root)
            self.assertEqual(result['pipeline_directory'], str(self.root))
            self.assertEqual(result['contract_path'], str(draft))
    def test_integration_routes_to_a_real_entry_and_describes_concrete_gaps(self):
        self.contract['integration'] = {'tier': 'connect', 'entrypoint': 'process', 'gaps': ['Missing channel mapping']}
        self.write()
        result = pipeline.inspect(self.root)
        self.assertTrue(any('building' in warning for warning in result['warnings']))
        for integration in ({'tier': 'ready', 'entrypoint': 'process', 'gaps': []},
                            {'tier': 'native', 'entrypoint': 'typo', 'gaps': []},
                            {'tier': 'launch', 'entrypoint': 'process', 'gaps': ['']}):
            self.contract['integration'] = integration
            self.write()
            with self.subTest(integration=integration), self.assertRaises(ValueError):
                pipeline.inspect(self.root)

    def test_code_paths_cannot_escape_through_parent_absolute_or_symlink(self):
        with tempfile.TemporaryDirectory() as outside:
            file = Path(outside) / 'outside.py'
            file.write_text('pass\n')
            (self.root / 'native/escape.py').symlink_to(file)
            for reference in [str(file), '../' + file.parent.name + '/outside.py', 'native/escape.py']:
                with self.subTest(reference=reference):
                    self.contract['steps'][0]['code'] = [reference]
                    self.write()
                    with self.assertRaisesRegex(ValueError, 'inside the native repository'):
                        pipeline.inspect(self.root)

    def test_contract_requires_history_and_validation_scope(self):
        for field in ['history', 'authorship', 'validation', 'inputs', 'outputs', 'entrypoints']:
            with self.subTest(field=field):
                changed = copy.deepcopy(self.contract)
                del changed[field]
                self.write(changed)
                with self.assertRaises(ValueError):
                    pipeline.inspect(self.root)
        self.contract['validation']['status'] = 'validated'
        self.write()
        with self.assertRaisesRegex(ValueError, 'evidence'):
            pipeline.inspect(self.root)

    def test_duplicate_step_ids_fail(self):
        self.contract['steps'].append(copy.deepcopy(self.contract['steps'][0]))
        self.write()
        with self.assertRaisesRegex(ValueError, 'Duplicate steps'):
            pipeline.inspect(self.root)

    def test_new_builder_repository_without_commits_is_inspectable(self):
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True)
        self.write()
        result = pipeline.inspect(self.root)
        self.assertIsNone(result['code']['git_head'])
        self.assertTrue(any('no readable HEAD' in warning for warning in result['warnings']))

    def test_cli_inspection_needs_no_demo_site_or_dataset(self):
        self.write()
        with patch.dict(os.environ, {'IST_AGENT_SITE_FILE': str(self.root / 'absent-site.json'),
                                     'IST_WORKSPACE': str(self.root),
                                     'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'packages/iST/runtime')}):
            result = subprocess.run([sys.executable, '-m', 'ist_runtime', 'inspect', '--pipeline-path', str(self.root)],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['contract']['name'], 'native-example')


class AgentBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.site = {'runs_root': self.temp.name}
        self.root = Path(self.temp.name) / 'sample'
        self.root.mkdir()

    def test_processing_rejects_new_samples_candidates_and_parameter_changes(self):
        (self.root / 'release.json').write_text('{}')
        with patch.dict(os.environ, {'IST_AGENT_ROLE': 'processing'}):
            cases = [{'stage': 'sample', 'sample_action': action} for action in ('create', 'restart', 'candidate', 'select')]
            cases += [{'stage': 'analysis'}, {'stage': 'segmentation'}, {'stage': 'diagnostics'},
                      {'stage': 'sample', 'sample_action': 'advance', 'parameters': {}},
                      {'stage': 'sample', 'sample_action': 'advance', 'magnitude_threshold': .02},
                      {'stage': 'delivery', 'method': 'clustermap'}]
            for args in cases:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    control.enforce_agent_role('submit', {'run_id': 'sample', **args}, self.site)

    def test_processing_advances_only_after_release_and_can_publish(self):
        args = {'run_id': 'sample', 'stage': 'sample', 'sample_action': 'advance'}
        with patch.dict(os.environ, {'IST_AGENT_ROLE': 'processing'}):
            with self.assertRaisesRegex(ValueError, 'frozen sample release'):
                control.enforce_agent_role('submit', args, self.site)
            (self.root / 'release.json').write_text('{}')
            control.enforce_agent_role('submit', args, self.site)
            control.enforce_agent_role('submit', {'stage': 'delivery', 'run_id': 'sample'}, self.site)
            control.enforce_agent_role('inspect', {}, self.site)

    def test_development_roles_keep_existing_tools_and_unknown_roles_fail(self):
        for role in ('building', 'optimizing'):
            with patch.dict(os.environ, {'IST_AGENT_ROLE': role}):
                control.enforce_agent_role('submit', {'stage': 'sample', 'sample_action': 'candidate'}, self.site)
        with patch.dict(os.environ, {'IST_AGENT_ROLE': 'typo'}), self.assertRaisesRegex(ValueError, 'Unknown'):
            control.enforce_agent_role('inspect', {}, self.site)


if __name__ == '__main__':
    unittest.main()
