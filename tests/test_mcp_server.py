"""The MCP server's per-call session: workspace, write roots, memory off and the contract search path."""
import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
sys.path.insert(0, str(ROOT / 'tests'))
from server import build                    # noqa: E402
from test_mcp_tools import SCRIPT, TOY      # noqa: E402


def text(result) -> str:
    blocks = result[0] if isinstance(result, tuple) else result
    return ''.join(getattr(b, 'text', '') for b in blocks)


class Server(unittest.TestCase):
    def setUp(self):
        for key in ('IST_WORKSPACE', 'IST_WRITE_ROOTS'):
            os.environ.pop(key, None)
        self.tmp = Path(tempfile.mkdtemp())
        self.first, self.second = self.tmp / 'first', self.tmp / 'second'
        for folder, pipeline in ((self.first, 'toy'), (self.second, 'toy'), (self.second, 'other')):
            for name, record in TOY.items():
                record = {**record, 'name': folder.name} if name == 'pipeline.yaml' else record
                (folder / pipeline / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / pipeline / name).write_text(yaml.safe_dump(record))
        self.native = self.tmp / 'native'
        self.native.mkdir()
        (self.native / 'make.sh').write_text(SCRIPT)
        self.memory = self.tmp / 'memory'
        self.memory.mkdir()
        (self.memory / 'toy.yaml').write_text(yaml.safe_dump({'experience': [
            {'id': 'slow-breaks', 'when': [{'key': 'mode', 'equals': 'slow'}], 'what': 'w', 'fix': 'f'}]}))
        self.workspace = self.tmp / 'workspace'
        (self.workspace / 'out').mkdir(parents=True)
        (self.workspace / 'out/seed.txt').write_text('x')

    def tearDown(self):
        for key in ('IST_WORKSPACE', 'IST_WRITE_ROOTS'):                # the server sets them per call
            os.environ.pop(key, None)

    def call(self, tools, name, **arguments):
        server = build([self.first, self.second], self.memory, tools)
        return text(asyncio.run(server.call_tool(name, arguments)))

    def settings(self, out: Path) -> dict:
        path = self.tmp / 'settings.yaml'
        path.write_text(yaml.safe_dump({'out_dir': str(out)}))
        return {'settings': str(path)}

    def test_search_path_first_match_wins(self):
        self.assertIn('first', self.call('read', 'read_contract', pipeline='toy'))
        self.assertIn('second', self.call('read', 'read_contract', pipeline='other'))
        with self.assertRaises(Exception) as caught:
            self.call('read', 'read_contract', pipeline='nope')
        self.assertIn("known: ['other', 'toy']", str(caught.exception))

    def test_the_overview_lists_run_experience_only_with_memory_on(self):
        ask = dict(pipeline='toy', workspace=str(self.workspace))
        self.assertIn('slow-breaks', yaml.safe_load(self.call('read', 'read_contract', **ask))['run_experience'])
        (self.workspace / '.ist').mkdir()
        (self.workspace / '.ist/memory-off').touch()
        self.assertNotIn('run_experience', yaml.safe_load(self.call('read', 'read_contract', **ask)))

    def test_a_contract_is_found_by_name_in_any_case_or_by_its_checkout(self):
        self.assertIn('second', self.call('read', 'read_contract', pipeline='Other'))
        subprocess.run(['git', 'init', '-q', str(self.native)], check=True)
        subprocess.run(['git', '-C', str(self.native), '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q',
                        '--allow-empty', '-m', 'x'], check=True)
        head = subprocess.run(['git', '-C', str(self.native), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout
        with self.assertRaises(Exception):                              # no contract at this revision yet
            self.call('read', 'read_contract', pipeline=str(self.native))
        pipeline = self.second / 'other/pipeline.yaml'
        pipeline.write_text(yaml.safe_dump({**yaml.safe_load(pipeline.read_text()), 'source': {'revision': head.strip()}}))
        self.assertIn('second', self.call('read', 'read_contract', pipeline=str(self.native / 'make.sh')))

    def test_runs_need_a_workspace_and_stay_inside_it(self):
        start = dict(pipeline='toy', target='all', pipeline_dir=str(self.native), values={'tag': 't'})
        with self.assertRaises(Exception) as caught:
            self.call('run', 'start_run', parameter_files=self.settings(self.workspace / 'out'), **start)
        self.assertIn('pass workspace', str(caught.exception))
        dry = yaml.safe_load(self.call('run', 'start_run', parameter_files=self.settings(self.workspace / 'out'),
                                       workspace=str(self.workspace), **start))
        self.assertTrue(dry['run_folder'].startswith(str(self.workspace / '.ist/runs')))
        outside = yaml.safe_load(self.call('read', 'check_run', pipeline='toy', target='all', values={'tag': 't'},
                                           parameter_files=self.settings(self.tmp / 'elsewhere'),
                                           workspace=str(self.workspace)))
        self.assertTrue(any('outside the allowed folders' in p['problem'] for p in outside['problems']))

    def test_memory_off_marker_and_host_workspace(self):
        ask = dict(pipeline='toy', id='params/mode', workspace=str(self.workspace))
        self.assertIn('slow-breaks', self.call('read', 'read_contract', **ask))
        (self.workspace / '.ist').mkdir()
        (self.workspace / '.ist/memory-off').touch()
        self.assertNotIn('slow-breaks', self.call('read', 'read_contract', **ask))
        os.environ['IST_WORKSPACE'] = str(self.tmp)                     # a host that knows the session
        try:
            with self.assertRaises(Exception) as caught:
                self.call('read', 'read_contract', **ask)
            self.assertIn("differs from this session's workspace", str(caught.exception))
        finally:
            os.environ.pop('IST_WORKSPACE')


if __name__ == '__main__':
    unittest.main()
