"""Processor MCP tools on a small synthetic pipeline (no scheduler needed)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages/iST/mcp'))
from checks import check_run          # noqa: E402
from contract import load             # noqa: E402
from runs import run_progress, start_run   # noqa: E402

RECORDS = {
    'pipeline.yaml': {'id': 'toy', 'name': 'toy', 'purpose': 'test', 'assay': 'none',
                      'source': {'repository': 'local'}, 'start': 'all',
                      'repeats': {'item': {'meaning': 'one item', 'listed_by': {'range': [1, 3]}}}},
    'entries/make.yaml': {'id': 'make', 'file': 'make.sh', 'kind': 'script',
                          'run': 'bash make.sh {out_dir} {mode}', 'per': ['item'],
                          'reads': ['settings', 'seed'], 'writes': ['parts'], 'params': ['out_dir', 'mode', 'job_tag']},
    'data/settings.yaml': {'id': 'settings', 'meaning': 'parameter file', 'location': {'file': '{settings}'},
                           'format': 'YAML'},
    'data/seed.yaml': {'id': 'seed', 'meaning': 'input', 'location': {'file': '{out_dir}/seed.txt'}, 'format': 'text'},
    'data/parts.yaml': {'id': 'parts', 'meaning': 'output per item', 'per': ['item'],
                        'location': {'file': '{out_dir}/part_{item}.txt'}, 'format': 'text'},
    'params/out_dir.yaml': {'id': 'out_dir', 'meaning': 'output folder', 'type': 'dir',
                            'set_in': {'file': 'settings', 'key': 'out_dir'}},
    'params/mode.yaml': {'id': 'mode', 'meaning': 'mode', 'type': 'str', 'default': 'fast',
                         'choices': ['fast', 'slow', 'bad'], 'set_in': {'file': 'settings', 'key': 'mode'}},
    'params/job_tag.yaml': {'id': 'job_tag', 'meaning': 'tag the launcher computes', 'type': 'str',
                            'set_in': {'computed_by': 'entries/make'}},
    'issues/no_bad_mode.yaml': {'id': 'no_bad_mode', 'about': ['params/mode'], 'severity': 'blocking',
                                'what': 'mode bad crashes', 'check': {'kind': 'allowed_values', 'param': 'mode',
                                                                     'allowed': ['fast', 'slow']}},
    'workflows/all.yaml': {'id': 'all', 'goal': 'make parts', 'launch': ['make'], 'steps': [{'entry': 'make'}]},
}
SCRIPT = 'for i in 1 2 3; do echo "$2" > "$1/part_$i.txt"; done\n'


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.contracts = self.tmp / 'contracts'
        for name, record in RECORDS.items():
            path = self.contracts / 'toy' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(yaml.safe_dump(record))
        self.native = self.tmp / 'native'
        self.native.mkdir()
        (self.native / 'make.sh').write_text(SCRIPT)
        self.out = self.tmp / 'out'
        self.out.mkdir()
        self.memory = self.tmp / 'memory'
        self.memory.mkdir()
        (self.memory / 'toy.yaml').write_text(yaml.safe_dump({'experience': [
            {'id': 'slow-breaks', 'when': [{'key': 'mode', 'equals': 'slow'}], 'severity': 'blocking',
             'prevent': {'kind': 'allowed_values', 'key': 'mode', 'allowed': ['fast']}}]}))
        os.environ['IST_WORKSPACE'] = str(self.tmp / 'workspace')
        self.c = load(self.contracts, 'toy')

    def settings(self, **values):
        path = self.tmp / f'settings-{len(values)}-{values.get("mode", "")}.yaml'
        path.write_text(yaml.safe_dump({'out_dir': str(self.out), **values}))
        return {'settings': str(path)}

    def test_check_reports_contract_and_memory_problems(self):
        (self.out / 'seed.txt').write_text('x')
        self.assertEqual(check_run(self.c, 'toy', 'all', self.settings())['verdict'], 'ok')
        typo = check_run(self.c, 'toy', 'all', self.settings(mode='fsat'))
        self.assertEqual(typo['verdict'], 'blocked')
        self.assertIn('params/mode', [p['where'] for p in typo['problems']])
        slow = self.settings(mode='slow')
        self.assertEqual(check_run(self.c, 'toy', 'all', slow)['verdict'], 'ok')
        with_memory = check_run(self.c, 'toy', 'all', slow, memory=self.memory)
        self.assertEqual(with_memory['verdict'], 'blocked')
        self.assertIn('memory/slow-breaks', [p['where'] for p in with_memory['problems']])


    def test_known_issue_blocks_without_memory(self):
        (self.out / 'seed.txt').write_text('x')
        report = check_run(self.c, 'toy', 'all', self.settings(mode='bad'))
        self.assertEqual(report['verdict'], 'blocked')
        self.assertIn('issues/no_bad_mode', [p['where'] for p in report['problems']])

    def test_missing_input_blocks(self):
        report = check_run(self.c, 'toy', 'all', self.settings())
        self.assertEqual(report['verdict'], 'blocked')
        self.assertIn('data/seed', [p['where'] for p in report['problems']])

    def test_dry_run_then_submit_then_progress(self):
        (self.out / 'seed.txt').write_text('x')
        files = self.settings()
        dry = start_run(self.c, 'toy', 'all', files, str(self.native), run_id='dry')
        self.assertFalse(dry['submitted'])
        self.assertFalse(list(self.out.glob('part_*')))
        self.assertIn(str(self.native / 'make.sh'), dry['commands'][0]['command'])
        before = run_progress(self.c, 'dry')['by_run']['None']['make']
        self.assertEqual((before['expected'], before['present'], before['state']), (3, 0, 'not started'))
        done = start_run(self.c, 'toy', 'all', files, str(self.native), submit=True, run_id='real')
        self.assertTrue(done['submitted'])
        self.assertEqual(done['commands'][0]['returncode'], 0)
        after = run_progress(self.c, 'real')['by_run']['None']['make']
        self.assertEqual((after['present'], after['state']), (3, 'done'))
        record = json.loads((self.tmp / 'workspace/.ist/runs/real/run.json').read_text())
        self.assertEqual(len(record['parameter_files']['settings']['sha256']), 64)

    def test_blocked_check_refuses_submission(self):
        result = start_run(self.c, 'toy', 'all', self.settings(), str(self.native), submit=True, run_id='x')
        self.assertEqual(result['status'], 'refused')


if __name__ == '__main__':
    unittest.main()
