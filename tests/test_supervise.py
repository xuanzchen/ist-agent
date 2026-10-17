"""The supervisor wakes the agent when its job leaves the queue and stops at DONE (fake host, fake queue)."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FAKE_IST = textwrap.dedent('''
    import json, sys, time
    from pathlib import Path
    ws = Path.cwd()
    calls = ws / 'calls'
    n = int(calls.read_text()) + 1 if calls.exists() else 1
    calls.write_text(str(n))
    session = ws / '.ist/sessions' / f'processing-{time.time_ns()}'
    session.mkdir(parents=True)
    if n == 1:
        (ws / '.ist/runs/r1').mkdir(parents=True)
        (ws / '.ist/runs/r1/run.json').write_text(json.dumps({'job_ids': ['111']}))
        (session / 'answer.md').write_text('Submitted job 111.')
    else:
        (session / 'answer.md').write_text('DONE\\nEverything is there. Prompt was: ' + sys.argv[2][:20])
''')

FAKE_SQUEUE = textwrap.dedent('''
    from pathlib import Path
    seen = Path(__file__).with_name('squeue-calls')
    n = int(seen.read_text()) + 1 if seen.exists() else 1
    seen.write_text(str(n))
    if n <= 2:
        print('111')                      # queued for two polls, then gone
''')


class Supervise(unittest.TestCase):
    def test_wakes_when_the_job_leaves_and_stops_at_done(self):
        tmp = Path(tempfile.mkdtemp())
        workspace = tmp / 'ws'
        workspace.mkdir()
        for name, body in (('ist', FAKE_IST), ('squeue', FAKE_SQUEUE)):
            (tmp / name).write_text(f'#!{sys.executable}\n' + body)
            (tmp / name).chmod(0o755)
        (tmp / 'request.txt').write_text('Run the thing.')
        env = {**os.environ, 'IST_SUPERVISE_IST': str(tmp / 'ist'), 'IST_SQUEUE': str(tmp / 'squeue')}
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                                 str(tmp / 'request.txt'), '--poll', '0.05', '--hours', '0.01'], env=env, timeout=60)
        log = (workspace / '.ist/supervise.log').read_text()
        self.assertEqual(result.returncode, 0, log)
        self.assertEqual((workspace / 'calls').read_text(), '2', log)
        self.assertIn('wake: jobs 111 left the queue', log)
        self.assertIn('agent reported DONE', log)

    def test_stage_jobs_submitted_from_the_workspace_count_as_running(self):
        tmp = Path(tempfile.mkdtemp())
        workspace = tmp / 'ws'
        workspace.mkdir()
        ist = FAKE_IST.replace("json.dumps({'job_ids': ['111']})", "json.dumps({'job_ids': []})")
        squeue = textwrap.dedent('''
            import os
            from pathlib import Path
            seen = Path(__file__).with_name('squeue-calls')
            n = int(seen.read_text()) + 1 if seen.exists() else 1
            seen.write_text(str(n))
            if n <= 3:
                print('222|' + os.environ['FAKE_WS'] + '/native')    # a controller's stage job, no recorded id
        ''')
        for name, body in (('ist', ist), ('squeue', squeue)):
            (tmp / name).write_text(f'#!{sys.executable}\n' + body)
            (tmp / name).chmod(0o755)
        (tmp / 'request.txt').write_text('Run the thing.')
        env = {**os.environ, 'IST_SUPERVISE_IST': str(tmp / 'ist'), 'IST_SQUEUE': str(tmp / 'squeue'),
               'FAKE_WS': str(workspace.resolve())}
        subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                        str(tmp / 'request.txt'), '--poll', '0.05', '--backoff', '0.01', '--hours', '0.01'],
                       env=env, timeout=60)
        log = (workspace / '.ist/supervise.log').read_text()
        self.assertIn('wake: jobs 222 left the queue', log)
        self.assertNotIn('nothing running', log)

    def supervise(self, ist: str, prepare=None) -> tuple[Path, str]:
        tmp = Path(tempfile.mkdtemp())
        workspace = tmp / 'ws'
        (workspace / '.ist').mkdir(parents=True)
        if prepare:
            prepare(workspace)
        for name, body in (('ist', ist), ('squeue', FAKE_SQUEUE)):
            (tmp / name).write_text(f'#!{sys.executable}\n' + body)
            (tmp / name).chmod(0o755)
        (tmp / 'request.txt').write_text('Run the thing.')
        env = {**os.environ, 'IST_SUPERVISE_IST': str(tmp / 'ist'), 'IST_SQUEUE': str(tmp / 'squeue')}
        subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                        str(tmp / 'request.txt'), '--poll', '0.05', '--retry', '0.01,0.01', '--hours', '0.01'],
                       env=env, timeout=60)
        return workspace, (workspace / '.ist/supervise.log').read_text()

    def test_a_call_without_reply_is_tried_again(self):
        ist = FAKE_IST.replace("if n == 1:", "if n == 1:\n    sys.exit(1)\nif n == 2:")
        workspace, log = self.supervise(ist)
        self.assertIn('no reply; trying again', log)
        self.assertIn('wake: start (retry 1)', log)
        self.assertIn('agent reported DONE', log)
        self.assertEqual((workspace / 'calls').read_text(), '3', log)

    def test_a_restart_resumes_instead_of_giving_the_request_again(self):
        ist = FAKE_IST.replace("if n == 1:", "if n == 0:")       # every call answers DONE with its prompt
        workspace, log = self.supervise(ist, lambda ws: (ws / '.ist/session-processing.json').write_text('{}'))
        self.assertIn('wake: resume: this workspace already has a session', log)
        self.assertIn('Prompt was: You were interrupted', log)
        self.assertEqual((workspace / 'calls').read_text(), '1', log)


if __name__ == '__main__':
    unittest.main()
