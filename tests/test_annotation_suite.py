"""Batch checkpoints must retain individual failures and resume exact tasks."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from test_annotation_v3 import Fixture, REPO, engine

spec = importlib.util.spec_from_file_location('annotation_suite', REPO / 'scripts/test-annotation-v3.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


class SuiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ist-suite-')
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.fixtures = {}
        for name in ('first', 'second'):
            base = self.workspace / name; base.mkdir()
            self.fixtures[name] = Fixture(base, count=1, max_rounds=1 if name == 'first' else 48)
        (self.workspace / '.ist/tasks').mkdir(parents=True)
        self.manifest = {'version': 1, 'pipelines': [{'id': name, 'path': name + '/native'} for name in self.fixtures]}

    def test_failed_case_does_not_hide_later_success_and_resume_skips_completed(self):
        calls = []
        def invoke(command, **kwargs):
            name = Path(command[3]).parent.name
            f = self.fixtures[name]; calls.append(name)
            if '--resume' not in command:
                task = self.workspace / '.ist/tasks' / name
                f.work.rename(task); f.work = task
            else:
                self.assertEqual(command[-1], str(f.work))
                nxt = engine.advance(f.root, f.work, max_rounds=48); f.respond(nxt)
            result, _ = f.run()
            return SimpleNamespace(returncode=0 if result['status'] == 'completed' else 1)
        directory = self.workspace / '.ist/annotation-tests/test'
        with patch.object(suite.subprocess, 'run', side_effect=invoke):
            result = suite.run(self.workspace, self.manifest, directory)
            self.assertEqual(result['status'], 'incomplete')
            self.assertEqual([p['status'] for p in result['pipelines']], ['exhausted', 'completed'])
            result = suite.run(self.workspace, self.manifest, directory, resume=True)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(calls, ['first', 'second', 'first'])
        self.assertEqual(json.loads((directory / 'summary.json').read_text()), result)
        for case in result['pipelines']:
            self.assertEqual(len(case['documents']), 3)
            self.assertTrue(Path(case['task']).is_dir())
        (self.fixtures['first'].root / 'new_operation.py').write_text('# Source added after publication\n')
        with patch.object(suite.subprocess, 'run', side_effect=AssertionError('Completed cases must not launch a model')):
            changed = suite.run(self.workspace, self.manifest, directory, resume=True)
        self.assertEqual([c['status'] for c in changed['pipelines']], ['failed', 'completed'])
        self.assertIn('source changed', changed['pipelines'][0]['error'])

    def test_overlap_duplicate_ids_escaping_and_foreign_tasks_rejected_before_work(self):
        for entries in (
            [{'id': 'x', 'path': 'first'}, {'id': 'y', 'path': 'first/native'}],
            [{'id': 'x', 'path': 'first/native'}, {'id': 'x', 'path': 'second/native'}],
            [{'id': 'x', 'path': '..'}],
            [{'id': 'x', 'path': 'first/native', 'resume': 'first/task'}],
        ):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                suite.validate(self.workspace, {'version': 1, 'pipelines': entries})

    def test_usage_combines_resumed_host_outputs_and_ignores_partial_record(self):
        task = self.workspace / '.ist/tasks/usage'; task.mkdir()
        outputs = [self.workspace / '.ist/one', self.workspace / '.ist/two']
        for folder in outputs:
            folder.mkdir()
            (folder / 'events.jsonl').write_text(json.dumps({'event': 'assistant_end', 'provider': 'test', 'model': 'fixture',
                'usage': {'input': 10, 'output': 4, 'cacheRead': 20}}) + '\n{"partial":')
        (task / 'host.json').write_text(json.dumps({'outputs': list(map(str, outputs))}))
        usage = suite.model_usage(task)
        self.assertEqual(usage['assistant_turns'], 2)
        self.assertEqual(usage['tokens'], {'input': 20, 'output': 8, 'cacheRead': 40, 'cacheWrite': 0})
        self.assertEqual(usage['peak_input_tokens'], 30)

    def test_crashed_host_is_not_reported_as_an_active_pipeline(self):
        def invoke(command, **kwargs):
            name = Path(command[3]).parent.name; f = self.fixtures[name]
            task = self.workspace / '.ist/tasks' / name
            f.work.rename(task); f.work = task
            output = self.workspace / '.ist/sessions' / name; output.mkdir(parents=True)
            (output / 'receipt.json').write_text(json.dumps({'status': 'failed', 'error': 'Annotation policy changed'}))
            (task / 'host.json').write_text(json.dumps({'outputs': [str(output)]}))
            return SimpleNamespace(returncode=2)
        with patch.object(suite.subprocess, 'run', side_effect=invoke):
            result = suite.run(self.workspace, self.manifest, self.workspace / '.ist/annotation-tests/crashed')
        self.assertEqual([c['status'] for c in result['pipelines']], ['failed', 'failed'])
        self.assertTrue(all(c['task'] for c in result['pipelines']))
        self.assertTrue(all(c['error'] == 'Annotation policy changed' for c in result['pipelines']))


if __name__ == '__main__':
    unittest.main()
