"""Extended task limits must reach both host guards and the Slurm allocation."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
KEYS = ('ROUNDS', 'ATTEMPTS', 'TOOLS', 'SECONDS')


class AnnotationBudgetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ist-budget-')
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.node = Path(sys.executable).parent / 'node'
        self.assertTrue(self.node.is_file(), 'Run with the Magenta host environment')
        mock_bin = self.workspace / 'bin'; mock_bin.mkdir()
        capture = "process.stdout.write(JSON.stringify({args:process.argv.slice(1),limits:Object.fromEntries(['ROUNDS','ATTEMPTS','TOOLS','SECONDS'].map(k=>[k,process.env['IST_ANNOTATION_MAX_'+k]]))}));"
        launcher = mock_bin / 'srun'
        launcher.write_text('#!/usr/bin/env bash\nexec ' + shlex.quote(str(self.node)) +
                            ' --input-type=module -e ' + shlex.quote(capture) + ' -- "$@"\n')
        launcher.chmod(0o755)
        site = self.workspace / 'site.json'
        site.write_text(json.dumps({'partition': 'fixture', 'agent': {}}))
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith('IST_ANNOTATION_') and key != 'SLURM_JOB_ID'}
        self.env.update(PATH=str(mock_bin) + os.pathsep + str(self.node.parent) + os.pathsep + os.environ['PATH'],
                        IST_AGENT_SITE_FILE=str(site), IST_MAGENTA_ENV=str(self.node.parent.parent))

    def launch(self, *args, env=None):
        return subprocess.run([str(REPO / 'scripts/ist'), 'processing', 'annotate', './native', *args],
                              cwd=self.workspace, env=env or self.env, capture_output=True, text=True, timeout=30)

    def saved_task(self):
        task = self.workspace / '.ist/tasks/task'; task.mkdir(parents=True)
        state = {'version': 3, 'max_rounds': 256, 'max_attempts': 20, 'max_tools': 8000, 'max_seconds': 43200,
                 'rounds': 9, 'usage': {'tools': 253, 'seconds': 2321.156}}
        path = task / 'state.json'; path.write_text(json.dumps(state))
        return task, path.read_bytes()

    def test_cli_extension_reaches_allocation_environment_and_host_deadline(self):
        args = ['--max-rounds', '256', '--max-attempts', '20', '--max-tools', '8000', '--max-seconds', '43200']
        result = self.launch(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        capture = json.loads(result.stdout)
        self.assertEqual(capture['limits'], dict(zip(KEYS, ('256', '20', '8000', '43200'))))
        self.assertEqual(capture['args'][capture['args'].index('-t') + 1], '735')
        resolved = subprocess.run([str(self.node), str(REPO / 'scripts/annotation-budget.mjs'), *args],
                                  cwd=self.workspace, env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(list(map(int, resolved.stdout.splitlines())), [256, 20, 8000, 43200, 43800, 735])

    def test_resume_inherits_extended_limits_without_mutating_checkpoint(self):
        task, original = self.saved_task()
        result = self.launch('--resume', str(task), '--keep-trace')
        self.assertEqual(result.returncode, 0, result.stderr)
        capture = json.loads(result.stdout)
        self.assertEqual(capture['limits'], dict(zip(KEYS, ('256', '20', '8000', '43200'))))
        self.assertEqual(capture['args'][capture['args'].index('-t') + 1], '735')
        self.assertEqual((task / 'state.json').read_bytes(), original)

    def test_explicit_flags_override_environment_then_saved_limits(self):
        task, _ = self.saved_task()
        env = {**self.env, 'IST_ANNOTATION_MAX_ROUNDS': '300', 'IST_ANNOTATION_MAX_TOOLS': '9000'}
        result = self.launch('--resume', str(task), '--max-rounds', '320', env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['limits'], dict(zip(KEYS, ('320', '20', '9000', '43200'))))

    def test_invalid_limits_fail_before_slurm_or_model_invocation(self):
        for args in (('--max-seconds', '0'), ('--max-tools', 'NaN'), ('--max-rounds', '1.5'),
                     ('--max-seconds', '2147484'), ('--max-attempts',)):
            with self.subTest(args=args):
                result = self.launch(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
