"""The supervisor wakes the agent when its job leaves the queue and stops at DONE (fake host, fake queue)."""
import json
import os
import shutil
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

    def test_the_next_wake_names_commands_the_session_deadline_stopped(self):
        tmp = Path(tempfile.mkdtemp())
        workspace = tmp / 'ws'
        workspace.mkdir()
        ist = FAKE_IST.replace(
            "(session / 'answer.md').write_text('Submitted job 111.')",
            "(session / 'answer.md').write_text('DONE, it is still running.'); "
            "(session / 'receipt.json').write_text(json.dumps({'background_stopped': ['python -m merlin x']}))"
        ).replace("else:\n", "else:\n    (ws / 'prompt2').write_text(sys.argv[2])\n")
        for name, body in (('ist', ist), ('squeue', FAKE_SQUEUE)):
            (tmp / name).write_text(f'#!{sys.executable}\n' + body)
            (tmp / name).chmod(0o755)
        (tmp / 'request.txt').write_text('Run the thing.')
        env = {**os.environ, 'IST_SUPERVISE_IST': str(tmp / 'ist'), 'IST_SQUEUE': str(tmp / 'squeue')}
        subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                        str(tmp / 'request.txt'), '--poll', '0.05', '--hours', '0.01'], env=env, timeout=60)
        log = (workspace / '.ist/supervise.log').read_text()
        self.assertIn('stopped at the session deadline: python -m merlin x', log)
        self.assertIn('wake: commands stopped at the session deadline', log)   # the first DONE did not end it
        self.assertEqual((workspace / 'calls').read_text(), '2', log)
        prompt = (workspace / 'prompt2').read_text()
        self.assertTrue(prompt.startswith('Your last session reached its time limit'), prompt)
        self.assertIn('python -m merlin x', prompt)
        self.assertIn('Continue the task.', prompt)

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

    def test_sbatch_record_passes_output_through_and_records_each_call(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'bin').mkdir()
        (tmp / 'bin/sbatch').symlink_to(ROOT / 'scripts/sbatch-record')
        (tmp / 'scheduler').mkdir()
        (tmp / 'scheduler/sbatch').write_text('#!/bin/bash\n[[ $1 == bad ]] && { echo "error: no partition" >&2; exit 1; }\n'
                                              '[[ $1 == --parsable ]] && echo "4243;cluster" || echo "Submitted batch job 4242"\n')
        (tmp / 'scheduler/sbatch').chmod(0o755)
        (tmp / '.ist').mkdir()
        env = {**os.environ, 'PATH': f"{tmp / 'bin'}:{tmp / 'scheduler'}:{os.environ['PATH']}",
               'IST_JOB_RECORD': str(tmp / '.ist/jobs.tsv'), 'SLURM_JOB_ID': '77'}
        runs = [subprocess.run(['sbatch', *args], env=env, cwd=tmp, capture_output=True, text=True)
                for args in (['x.sh'], ['--parsable', 'x.sh'], ['bad'])]
        self.assertEqual([r.stdout for r in runs], ['Submitted batch job 4242\n', '4243;cluster\n', ''])
        self.assertEqual([r.returncode for r in runs], [0, 0, 1])
        self.assertIn('no partition', runs[2].stderr)
        sys.path.insert(0, str(ROOT / 'scripts'))
        from supervise import submissions
        self.assertEqual([(s['job'], s['status'], s['parent'], s['folder']) for s in submissions(tmp)],
                         [('4242', 0, '77', str(tmp)), ('4243', 0, '77', str(tmp)), (None, 1, '77', str(tmp))])

    def test_wrappers_laid_over_the_schedulers_paths_find_the_scheduler(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / '.ist').mkdir()
        (tmp / 'over').mkdir()                         # the sandbox's view: copies of the wrappers at the scheduler's path
        shutil.copy(ROOT / 'scripts/sbatch-record', tmp / 'over/sbatch')
        shutil.copy(ROOT / 'scripts/workspace-slurm', tmp / 'over/squeue')
        for folder in ('hidden', 'scheduler'):         # the scheduler's own, hidden in the sandbox, and a decoy after it
            (tmp / folder).mkdir()
            for name in ('sbatch', 'squeue'):
                (tmp / folder / name).write_text(f'#!/bin/bash\necho "{folder} {name} $*"\n')
                (tmp / folder / name).chmod(0o755)
        env = {**os.environ, 'PATH': f"{tmp / 'over'}:{tmp / 'scheduler'}:{os.environ['PATH']}",
               'IST_JOB_RECORD': str(tmp / '.ist/jobs.tsv')}
        run = lambda *a, **e: subprocess.run([str(tmp / 'over' / a[0]), *a[1:]], env={**env, **e}, cwd=tmp,
                                             capture_output=True, text=True).stdout
        self.assertEqual(run('sbatch', 'x.sh', IST_SLURM_BIN=str(tmp / 'hidden')), 'hidden sbatch x.sh\n')
        self.assertEqual(run('sbatch', 'x.sh'), 'scheduler sbatch x.sh\n')    # not itself, though not a link to it
        env.pop('IST_JOB_RECORD')
        self.assertEqual(run('squeue', '-j', '1', IST_SLURM_BIN=str(tmp / 'hidden')), 'hidden squeue -j 1\n')
        self.assertEqual(run('squeue', '-j', '1'), 'scheduler squeue -j 1\n')

    def test_jobs_submitted_with_plain_sbatch_wake_the_agent(self):
        tmp = Path(tempfile.mkdtemp())
        workspace = tmp / 'ws'
        workspace.mkdir()
        (tmp / 'scheduler').mkdir()
        (tmp / 'scheduler/sbatch').write_text('#!/bin/bash\necho "Submitted batch job 333"\n')
        (tmp / 'scheduler/sbatch').chmod(0o755)
        ist = FAKE_IST.replace("(ws / '.ist/runs/r1').mkdir(parents=True)\n    "
                               "(ws / '.ist/runs/r1/run.json').write_text(json.dumps({'job_ids': ['111']}))",
                               "import subprocess; subprocess.run(['sbatch', 'stage.sh'], check=True)")
        squeue = FAKE_SQUEUE.replace("print('111')", "print('333')")
        for name, body in (('ist', ist), ('squeue', squeue)):
            (tmp / name).write_text(f'#!{sys.executable}\n' + body)
            (tmp / name).chmod(0o755)
        (tmp / 'request.txt').write_text('Run the thing.')
        env = {**os.environ, 'IST_SUPERVISE_IST': str(tmp / 'ist'), 'IST_SQUEUE': str(tmp / 'squeue'),
               'PATH': f"{tmp / 'scheduler'}:{os.environ['PATH']}"}
        subprocess.run([sys.executable, str(ROOT / 'scripts/supervise.py'), str(workspace), '--request',
                        str(tmp / 'request.txt'), '--poll', '0.05', '--hours', '0.01'], env=env, timeout=60)
        log = (workspace / '.ist/supervise.log').read_text()
        self.assertIn('wake: jobs 333 left the queue', log)
        self.assertEqual((workspace / '.ist/jobs.tsv').read_text().split('\t')[1], '333')

    def test_a_detached_process_of_a_run_wakes_the_agent_when_it_ends(self):
        ist = FAKE_IST.replace("json.dumps({'job_ids': ['111']})",
                               "json.dumps({'job_ids': [], 'processes': [__import__('subprocess').Popen("
                               "['sleep', '1'], start_new_session=True).pid]})")
        workspace, log = self.supervise(ist)                 # the first wait when nothing runs is 10 min
        self.assertRegex(log, r'wake: processes \d+ ended')
        self.assertNotIn('nothing running', log)
        self.assertEqual((workspace / 'calls').read_text(), '2', log)

    def test_a_process_the_session_left_in_the_background_wakes_the_agent_when_it_ends(self):
        ist = FAKE_IST.replace("(ws / '.ist/runs/r1').mkdir(parents=True)\n    "
                               "(ws / '.ist/runs/r1/run.json').write_text(json.dumps({'job_ids': ['111']}))",
                               "__import__('subprocess').Popen(['sleep', '1'], start_new_session=True)")
        workspace, log = self.supervise(ist)                 # no run records it; it carries the job record
        self.assertRegex(log, r'wake: processes \d+ ended')
        self.assertNotIn('nothing running', log)
        self.assertEqual((workspace / 'calls').read_text(), '2', log)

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
