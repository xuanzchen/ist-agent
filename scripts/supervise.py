"""Follow a long processing run, waking the processing agent only when something happened.

    python scripts/supervise.py WORKSPACE --request FILE [--hours 16]

The first call gives the agent the request; later calls resume the same session with a short
prompt, when one of the jobs its runs recorded leaves the queue, when nothing is running (after
10 min, then 20, ... up to 2 h while the agent chooses to wait), and every 2 h while jobs run.
Polling the queue costs no model tokens. Stops when the agent's reply begins with DONE.
IST_SUPERVISE_PREFIX wraps every call (a sandbox or network wrapper), e.g. "bwrap --ro-bind ...".
Run it inside a Slurm job: it waits for hours.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

INSTALL = Path(__file__).resolve().parents[1]
IST = os.environ.get('IST_SUPERVISE_IST') or str(INSTALL / 'scripts/ist')       # a test can substitute a fake
SQUEUE = os.environ.get('IST_SQUEUE') or 'squeue'
CONTINUE = ("Continue the task. Check your runs with ist_run_progress; start the next steps when their inputs exist; "
            "diagnose and fix failures. Do not wait inside this turn: end it once your jobs are submitted or "
            "running; you are called again when one of them leaves the queue. When everything the request asks "
            "for exists and you have checked it, begin your reply with DONE and give the report.")


class Supervisor:
    def __init__(self, workspace: Path, request: str, poll: float, backoff: float, heartbeat: float):
        self.workspace, self.request = workspace.resolve(), request
        self.poll, self.first_backoff, self.heartbeat = poll, backoff, heartbeat
        self.log = self.workspace / '.ist/supervise.log'
        self.log.parent.mkdir(parents=True, exist_ok=True)

    def note(self, text: str):
        with self.log.open('a') as out:
            out.write(f"{time.strftime('%F %T')} {text}\n")

    def active(self) -> set[str]:
        """Jobs of this workspace still queued or running: the ids its runs recorded, and jobs
        submitted from inside it (a controller's stage jobs, whose ids no run records)."""
        recorded = set()
        for path in (self.workspace / '.ist/runs').glob('*/run.json'):
            try:
                recorded |= {str(j) for j in json.loads(path.read_text()).get('job_ids') or []}
            except (OSError, ValueError):
                continue
        queue = subprocess.run([SQUEUE, '-u', getpass.getuser(), '-h', '-o', '%F|%Z'], capture_output=True, text=True)
        inside = str(self.workspace)
        jobs = set()
        for line in queue.stdout.splitlines():
            job, _, workdir = line.strip().partition('|')
            if job in recorded or workdir == inside or workdir.startswith(inside + '/'):
                jobs.add(job)
        return jobs

    def wake(self, why: str, prompt: str) -> bool:
        """One agent turn in the workspace's session; True when the reply begins with DONE."""
        self.note(f'wake: {why}')
        started = time.time()
        prefix = shlex.split(os.environ.get('IST_SUPERVISE_PREFIX', ''))
        env = {k: v for k, v in os.environ.items() if k != 'IST_FRESH_SESSION'}     # resume the same session
        with (self.workspace / '.ist/supervise-session.log').open('a') as out:
            subprocess.run(prefix + [IST, 'processing', prompt], cwd=self.workspace, env=env, stdout=out,
                           stderr=subprocess.STDOUT)
        answers = [p for p in (self.workspace / '.ist/sessions').glob('processing-*/answer.md')
                   if p.stat().st_mtime >= started - 5]
        answer = max(answers, key=lambda p: p.stat().st_mtime).read_text() if answers else ''
        self.note('reply: ' + ' '.join(answer.split())[:300] if answer else 'no reply')
        return answer.lstrip().startswith('DONE')

    def run(self, hours: float) -> bool:
        deadline = time.time() + hours * 3600
        if self.wake('start', self.request):
            return True
        last, backoff, before = time.time(), self.first_backoff, self.active()
        while time.time() < deadline:
            time.sleep(self.poll)
            now, current = time.time(), self.active()
            ended = before - current
            if ended:
                why = f"jobs {','.join(sorted(ended))} left the queue"
            elif not current and now - last >= backoff:
                why = 'nothing running'
            elif current and now - last >= self.heartbeat:
                why = 'heartbeat'
            else:
                continue
            if self.wake(why, CONTINUE):
                self.note('agent reported DONE')
                return True
            last, before = time.time(), self.active()
            backoff = min(backoff * 2, self.heartbeat) if not before else self.first_backoff
        self.note('stopped: time limit reached')
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('workspace', type=Path)
    parser.add_argument('--request', type=Path, required=True, help='file holding the request for the first turn')
    parser.add_argument('--hours', type=float, default=16)
    parser.add_argument('--poll', type=float, default=120, help='seconds between queue checks')
    parser.add_argument('--backoff', type=float, default=600, help='first wait when nothing runs, seconds')
    parser.add_argument('--heartbeat', type=float, default=7200, help='wake at least this often while jobs run')
    args = parser.parse_args()
    supervisor = Supervisor(args.workspace, args.request.read_text(), args.poll, args.backoff, args.heartbeat)
    sys.exit(0 if supervisor.run(args.hours) else 1)


if __name__ == '__main__':
    main()
