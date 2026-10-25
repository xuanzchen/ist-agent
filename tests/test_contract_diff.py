"""Contract updates: line moves through a diff, and the records a change touches (a small git repo)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/iST/generation'))
from contract_diff import LineMap, apply_moves, impact   # noqa: E402


def commit(repo: Path, files: dict, message: str) -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', message], check=True)
    return subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()


class ContractDiff(unittest.TestCase):
    def test_line_map(self):
        diff = '@@ -2,0 +3,2 @@\n@@ -5 +7 @@\n'     # two lines inserted after line 2; line 5 changed
        m = LineMap(diff)
        self.assertEqual([m(1), m(2), m(3), m(4), m(5), m(6)], [1, 2, 5, 6, None, 8])

    def test_impact_and_moves(self):
        repo = Path(tempfile.mkdtemp())
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        lines = [f'echo line{i}' for i in range(1, 11)]
        old = commit(repo, {'run.sh': 'core_helper\n' + '\n'.join(lines) + '\n', 'core_helper.m': 'x = 1;\n',
                            'other.sh': 'echo other\n', 'cfg.ini': '[DEFAULT]\nalpha = 1\nbeta = 2\n'}, 'old')
        new_lines = ['# header', '# header'] + lines
        new_lines[7] = 'echo CHANGED'                 # old line 6 of run.sh content (file line 7)
        new = commit(repo, {'run.sh': 'core_helper\n' + '\n'.join(new_lines) + '\n', 'core_helper.m': 'x = 2;\n',
                            'cfg.ini': '[DEFAULT]\nalpha = 1\nbeta = 3\ngamma = 4\n', 'added.py': 'print(1)\n'}, 'new')
        contract = repo / 'contract'
        records = {
            'pipeline.yaml': {'format': '2.0', 'id': 't', 'name': 't', 'purpose': 'p', 'source': {'repository': 'r', 'revision': old},
                              'start': 'w'},
            'entries/run.yaml': {'id': 'run', 'file': 'run.sh', 'kind': 'script'},
            'entries/other.yaml': {'id': 'other', 'file': 'other.sh', 'kind': 'script'},
            'entries/helper.yaml': {'id': 'helper', 'file': 'other.sh', 'kind': 'script'},
            'params/beta.yaml': {'id': 'beta', 'meaning': 'b', 'type': 'int', 'set_in': {'file': 'cfg', 'at': '$.beta'}},
            'issues/early.yaml': {'id': 'early', 'about': ['entries/run'], 'severity': 'minor', 'source': 'run.sh:2-3', 'what': 'w'},
            'issues/hit.yaml': {'id': 'hit', 'about': ['entries/run'], 'severity': 'minor', 'source': 'run.sh:7', 'what': 'w'},
            'issues/far.yaml': {'id': 'far', 'about': ['entries/run'], 'severity': 'minor', 'source': 'run.sh:10', 'what': 'w'},
            'workflows/w.yaml': {'id': 'w', 'goal': 'g', 'steps': [{'entry': 'run'}]},
        }
        for name, record in records.items():
            (contract / name).parent.mkdir(parents=True, exist_ok=True)
            (contract / name).write_text(yaml.safe_dump(record))
        plan = impact(contract, repo, new)
        self.assertEqual(plan['entries']['changed'], ['run'])                 # its own file changed
        self.assertEqual(plan['issues']['touched'], ['hit'])
        self.assertEqual(plan['issues']['moved'], {'early': 'run.sh:4-5', 'far': 'run.sh:12'})
        self.assertEqual(plan['config']['added'], ['DEFAULT.gamma'])
        self.assertEqual(plan['config']['changed'], ['DEFAULT.beta'])
        self.assertEqual(plan['params_affected'], ['beta'])
        self.assertEqual(plan['new_files'], ['added.py'])
        apply_moves(contract, plan)
        self.assertEqual(yaml.safe_load((contract / 'issues/far.yaml').read_text())['source'], 'run.sh:12')
        self.assertEqual(yaml.safe_load((contract / 'pipeline.yaml').read_text())['source']['revision'], new)


if __name__ == '__main__':
    unittest.main()
