"""Installing a generated contract: format check, refusal when not clean, commit, memory rechecks."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/iST/generation'))
from install_contract import install   # noqa: E402

GIT = ['-c', 'user.email=t@t', '-c', 'user.name=t']


def write(folder: Path, records: dict):
    for name, record in records.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(yaml.safe_dump(record, sort_keys=False))


class InstallContract(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.repo, self.work, self.source = tmp / 'repo', tmp / 'work', tmp / 'native'
        for d in (self.repo / 'contracts', self.repo / 'memory', self.source):
            d.mkdir(parents=True)
        (self.source / 'count.sh').write_text('echo count\n')
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.repo / 'memory/toy.yaml').write_text('# header\n' + yaml.safe_dump({'experience': [
            {'id': 'slow-count', 'when': [{'script': 'count.sh'}], 'what': 'w', 'cause': 'c', 'fix': 'f'},
            {'id': 'elsewhere', 'when': [{'key': 'x'}], 'what': 'w', 'cause': 'c', 'fix': 'f'}]}))
        subprocess.run(['git', '-C', str(self.repo), *GIT, 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), *GIT, 'commit', '-qm', 'start'], check=True)
        write(self.work / 'contract', {
            'pipeline.yaml': {'format': '2.0', 'id': 'toy', 'name': 'Toy', 'purpose': 'count lines',
                              'source': {'repository': 'x', 'revision': 'b' * 40}, 'start': 'all'},
            'entries/count.yaml': {'id': 'count', 'file': 'count.sh', 'kind': 'script', 'run': 'bash count.sh'},
            'workflows/all.yaml': {'id': 'all', 'goal': 'count', 'launch': ['count'], 'steps': [{'entry': 'count'}]}})
        (self.work / 'task.yaml').write_text(yaml.safe_dump({'source': str(self.source)}))
        (self.work / 'state.json').write_text(json.dumps({'update': {'old': 'a' * 40, 'new': 'b' * 40,
                                                                     'affected_records': 1, 'total_records': 3}}))
        (self.work / 'changes').mkdir()
        (self.work / 'changes/index.yaml').write_text(yaml.safe_dump([{'status': 'M', 'old': 'count.sh', 'new': 'count.sh'}]))
        os.environ.update({'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
                           'GIT_COMMITTER_EMAIL': 't@t'})

    def test_refuses_an_unclean_run_unless_accepted(self):
        (self.work / 'report.yaml').write_text(yaml.safe_dump({'stop': 'budget of $30 spent'}))
        with self.assertRaises(SystemExit):
            install(self.work, self.repo)
        result = install(self.work, self.repo, accept='reviewed by hand')
        self.assertIn('reviewed by hand', result['message'])

    def test_installs_commits_and_marks_memory(self):
        (self.work / 'report.yaml').write_text(yaml.safe_dump({'stop': 'checks clean and no audit finding open',
                                                               'usd': 12.5, 'findings': {'fixed': 3, 'unresolved': 1}}))
        result = install(self.work, self.repo)
        self.assertTrue((self.repo / 'contracts/toy/entries/count.yaml').is_file())
        self.assertEqual(result['memory_rechecks'], ['slow-count'])
        log = subprocess.run(['git', '-C', str(self.repo), 'log', '-1', '--format=%B'], capture_output=True, text=True).stdout
        self.assertTrue(log.startswith('contracts(toy): update aaaaaaa -> bbbbbbb'), log)
        self.assertIn('3 fixed, 1 unresolved', log)
        memory = (self.repo / 'memory/toy.yaml').read_text()
        self.assertTrue(memory.startswith('# header'))
        entries = {e['id']: e for e in yaml.safe_load(memory)['experience']}
        self.assertIn('recheck', entries['slow-count'])
        self.assertNotIn('recheck', entries['elsewhere'])
        status = subprocess.run(['git', '-C', str(self.repo), 'status', '--porcelain'], capture_output=True, text=True).stdout
        self.assertEqual(status, '')                                     # contract and memory both committed


if __name__ == '__main__':
    unittest.main()
