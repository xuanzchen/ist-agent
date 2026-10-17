"""Scripts of the memory experiment: run order, statistics and frozen memory (no cluster, no model)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/memory'))
import analyze    # noqa: E402
import schedule   # noqa: E402


class MemoryExperiment(unittest.TestCase):
    def test_conditions_run_back_to_back_in_shuffled_blocks(self):
        tmp = Path(tempfile.mkdtemp())
        for name in ('a', 'b', 'c'):
            (tmp / f'{name}.yaml').write_text(yaml.safe_dump({'id': name}))
        plan = {'name': 'test', 'tasks': ['a.yaml', 'b.yaml', 'c.yaml'], 'conditions': ['frozen', 'off'],
                'memory': 'mem', 'repeats': 3, 'seed': 7}
        runs = schedule.order(plan, tmp)
        self.assertEqual(len(runs), 18)
        for first, second in zip(runs[::2], runs[1::2]):              # each block: one task and repeat, both conditions
            self.assertEqual((first['task'], first['repeat']), (second['task'], second['repeat']))
            self.assertEqual({first['condition'], second['condition']}, {'frozen', 'off'})
        self.assertIsNone(next(r for r in runs if r['condition'] == 'off')['memory'])
        self.assertEqual(runs, schedule.order(plan, tmp))                # the seed fixes the order
        learn = schedule.order({**plan, 'conditions': ['learn'], 'repeats': 1, 'memory': 'per-run'}, tmp)
        self.assertEqual([Path(r['task']).stem for r in learn], ['a', 'b', 'c'])   # accumulation keeps its order
        self.assertNotEqual(learn[0]['memory'], learn[1]['memory'])

    def test_tests(self):
        self.assertAlmostEqual(analyze.sign_test([1, 1, 1, 1, 1, 1]), 2 / 64)
        self.assertAlmostEqual(analyze.permutation_test([1, 1, 1, 1, 1, 1]), 2 / 64)
        self.assertEqual(analyze.sign_test([1, -1]), 1.0)
        self.assertIsNone(analyze.permutation_test([0, 0]))

    def test_frozen_memory_is_read_only_with_a_manifest(self):
        tmp = Path(tempfile.mkdtemp())
        learned = tmp / 'learned'
        learned.mkdir()
        (learned / 'toy.yaml').write_text(yaml.safe_dump({'experience': [{'id': 'one'}, {'id': 'two'}]}))
        name = f'test-{os.getpid()}-{tmp.name}'
        target = ROOT / '.local/experiments/memory' / f'frozen-{name}'
        try:
            subprocess.run([sys.executable, str(ROOT / 'experiments/memory/freeze.py'), str(learned), name], check=True,
                           capture_output=True)
            manifest = yaml.safe_load((target / 'manifest.yaml').read_text())
            self.assertEqual(manifest['entries'], {'toy': ['one', 'two']})
            self.assertFalse(os.access(target / 'toy.yaml', os.W_OK))
        finally:
            subprocess.run(['chmod', '-R', 'u+w', str(target)])
            subprocess.run(['rm', '-rf', str(target)])

    def test_proxy_address_comes_from_the_site_settings(self):
        import run_task
        site = Path(tempfile.mkdtemp()) / 'site.json'
        site.write_text('{"agent": {"egress_host": "10.0.0.1", "egress_port": "4242"}}')
        saved = {k: os.environ.pop(k, None) for k in ('IST_AGENT_SITE_FILE', 'IST_EGRESS_HOST', 'IST_EGRESS_PORT')}
        try:
            os.environ['IST_AGENT_SITE_FILE'] = str(site)
            self.assertEqual(run_task.egress(), {'IST_EGRESS_HOST': '10.0.0.1', 'IST_EGRESS_PORT': '4242'})
            os.environ['IST_EGRESS_HOST'] = '10.0.0.2'                  # the environment overrides the file
            self.assertEqual(run_task.egress()['IST_EGRESS_HOST'], '10.0.0.2')
        finally:
            for key, value in saved.items():
                os.environ.pop(key, None)
                if value is not None:
                    os.environ[key] = value


if __name__ == '__main__':
    unittest.main()
