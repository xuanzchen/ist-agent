"""Follow a long processing run, waking the processing agent only when something happened.

    python scripts/supervise.py WORKSPACE --request FILE [--hours 16]

The first call gives the agent the request, or, when the workspace already has a session (the
supervisor was stopped and started again), tells it to check its existing runs before starting
anything. Later calls resume the same session with a short prompt, when one of the jobs its runs
recorded leaves the queue or a process its runs or sessions left running on this node ends, when
nothing is running (after 10 min, then 20, ... up to 2 h while the agent chooses to wait), and
every 2 h while jobs run. A call that brings no reply (the model could not be reached) is tried
again after 1, 5 and 15 min. Polling the queue costs no model
tokens. Stops when the agent's reply begins with DONE. A session waits for the commands its shell
moved to the background until its time limit; if the limit stopped any, the agent is woken at once
and told which, even after a DONE.
Every sbatch call in the session, and in the jobs it submits, goes through scripts/sbatch-record,
which lists it in .ist/jobs.tsv; those jobs count as the workspace's whatever tool submitted them.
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
CONTINUE = ("Continue the task. Check your runs and jobs; start the next steps when their inputs exist; "
            "diagnose and fix failures. Do not wait inside this turn: end it once your jobs are submitted or "
            "running; you are called again when one of them leaves the queue. When everything the request asks "
            "for exists and you have checked it, begin your reply with DONE and give the report.")
RESUME = ("You were interrupted: the process that follows your runs stopped and has started again, and time may "
          "have passed. Your request, as given at the start:\n\n{request}\n\nBefore starting anything, check every "
          "run and job you started in this workspace: they may have finished, failed or still be running. Go on from what exists; do not start again what is done or still "
          "running. " + CONTINUE.removeprefix('Continue the task. '))
STOPPED = ("Your last session reached its time limit while these commands in your shell were still running; "
           "they were stopped and did not finish: {commands}.\n\n")
SESSION = '.ist/session-processing.json'          # written by scripts/ist once the role has a session
JOBS = '.ist/jobs.tsv'                            # written by scripts/sbatch-record


def submissions(workspace: Path) -> list[dict]:
    """The sbatch calls recorded in the workspace: time, job id (None if refused), exit status,
    the job it was called from (None outside a job) and its folder."""
    path = Path(workspace) / JOBS
    rows = []
    for line in path.read_text().splitlines() if path.is_file() else []:
        fields = line.split('\t')
        if len(fields) == 5 and fields[0].isdigit():
            rows.append({'time': int(fields[0]), 'job': None if fields[1] == '-' else fields[1],
                         'status': int(fields[2]) if fields[2].lstrip('-').isdigit() else None,
                         'parent': None if fields[3] == '-' else fields[3], 'folder': fields[4]})
    return rows


def running(pid) -> bool:
    """A process of this user on this node that has not ended (a zombie has)."""
    try:
        proc = Path(f'/proc/{int(pid)}')
        return proc.stat().st_uid == os.getuid() and (proc / 'stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z'
    except (OSError, ValueError, IndexError):
        return False


def left_running(workspace: Path, sandboxed: bool) -> set[str]:
    """Processes of this user on this node that a session of the workspace left running, such as a
    command its shell started in the background: they carry the workspace's job record (recording)
    in their environment. Behind a sandbox prefix only those inside a sandbox (another mount
    namespace) count, so that the prefix's own helpers, such as a network tunnel, do not."""
    marker = f'IST_JOB_RECORD={workspace / JOBS}'.encode()
    own, found = os.readlink('/proc/self/ns/mnt'), set()
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) in (os.getpid(), os.getppid()):
            continue
        try:
            if (proc.stat().st_uid != os.getuid() or marker not in (proc / 'environ').read_bytes().split(b'\0')
                    or sandboxed and os.readlink(proc / 'ns/mnt') == own):
                continue
        except OSError:
            continue
        if running(proc.name):
            found.add(f'pid {proc.name}')
    return found


def recording(workspace: Path) -> dict:
    """The environment that sends every sbatch call through scripts/sbatch-record."""
    folder = workspace / '.ist/bin'
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / 'sbatch').is_symlink():
        (folder / 'sbatch').symlink_to(INSTALL / 'scripts/sbatch-record')
    return {'PATH': f"{folder}{os.pathsep}{os.environ.get('PATH', '')}", 'IST_JOB_RECORD': str(workspace / JOBS)}


class Supervisor:
    def __init__(self, workspace: Path, request: str, poll: float, backoff: float, heartbeat: float,
                 retries: tuple[float, ...] = (60, 300, 900)):
        self.workspace, self.request = workspace.resolve(), request
        self.poll, self.first_backoff, self.heartbeat, self.retries = poll, backoff, heartbeat, retries
        self.log = self.workspace / '.ist/supervise.log'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.stopped: list[str] = []       # background commands the last session left running at its deadline
        self.receipts_read: set[Path] = set()

    def note(self, text: str):
        with self.log.open('a') as out:
            out.write(f"{time.strftime('%F %T')} {text}\n")

    def active(self) -> set[str]:
        """Jobs of this workspace still queued or running: the ids its runs and its sbatch calls
        recorded, and jobs submitted from inside it (one the record missed); and, as 'pid N', the
        processes its runs started detached (a run tool starts a command that is not a submission so)
        and those its sessions left running."""
        recorded = {s['job'] for s in submissions(self.workspace) if s['job']}
        jobs = left_running(self.workspace, bool(os.environ.get('IST_SUPERVISE_PREFIX')))
        for path in (self.workspace / '.ist/runs').glob('*/run.json'):
            try:
                record = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            recorded |= {str(j) for j in record.get('job_ids') or []}
            jobs |= {f'pid {p}' for p in record.get('processes') or [] if running(p)}
        queue = subprocess.run([SQUEUE, '-u', getpass.getuser(), '-h', '-o', '%F|%Z'], capture_output=True, text=True)
        inside = str(self.workspace)
        for line in queue.stdout.splitlines():
            job, _, workdir = line.strip().partition('|')
            if job in recorded or workdir == inside or workdir.startswith(inside + '/'):
                jobs.add(job)
        return jobs

    def opening(self) -> tuple[str, str]:
        if (self.workspace / SESSION).exists():
            return 'resume: this workspace already has a session', RESUME.format(request=self.request.strip())
        return 'start', self.request

    def turn(self, why: str, prompt: str | None) -> bool:
        """One wake, tried again after short pauses while no reply comes; True when the reply
        begins with DONE and the session's deadline stopped none of its shell's commands (a DONE
        given while they ran was given before they ended). prompt None: the opening prompt, decided
        again on every try (a failed start may already have created the session)."""
        for attempt, pause in enumerate([0, *self.retries]):
            if pause:
                self.note(f'no reply; trying again in {pause:g} s')
                time.sleep(pause)
            label, text = self.opening() if prompt is None else (why, prompt)
            answer = self.wake(label + (f' (retry {attempt})' if attempt else ''), text)
            if answer is not None:
                return answer.lstrip().startswith('DONE') and not self.stopped
        return False

    def wake(self, why: str, prompt: str) -> str | None:
        """One agent turn in the workspace's session; its reply, or None when there was none."""
        self.note(f'wake: {why}')
        started = time.time()
        prefix = shlex.split(os.environ.get('IST_SUPERVISE_PREFIX', ''))
        env = {**{k: v for k, v in os.environ.items() if k != 'IST_FRESH_SESSION'},  # resume the same session
               **recording(self.workspace)}
        with (self.workspace / '.ist/supervise-session.log').open('a') as out:
            subprocess.run(prefix + [IST, 'processing', prompt], cwd=self.workspace, env=env, stdout=out,
                           stderr=subprocess.STDOUT)
        answers = [p for p in (self.workspace / '.ist/sessions').glob('processing-*/answer.md')
                   if p.stat().st_mtime >= started - 5]
        answer = max(answers, key=lambda p: p.stat().st_mtime).read_text() if answers else ''
        self.note('reply: ' + ' '.join(answer.split())[:300] if answer else 'no reply')
        receipts = [p for p in (self.workspace / '.ist/sessions').glob('processing-*/receipt.json')
                    if p.stat().st_mtime >= started - 5 and p not in self.receipts_read]
        self.receipts_read |= set(receipts)
        try:
            receipt = json.loads(max(receipts, key=lambda p: p.stat().st_mtime).read_text()) if receipts else {}
        except (OSError, ValueError):
            receipt = {}
        self.stopped = [str(c) for c in receipt.get('background_stopped') or []]
        if self.stopped:
            self.note('stopped at the session deadline: ' + '; '.join(self.stopped)[:300])
        return answer or None

    def continuation(self) -> str:
        """The prompt of a later wake, telling first what the last session's deadline stopped."""
        if not self.stopped:
            return CONTINUE
        return STOPPED.format(commands='; '.join(self.stopped)) + CONTINUE

    def run(self, hours: float) -> bool:
        deadline = time.time() + hours * 3600
        if self.turn('start', None):
            self.note('agent reported DONE')
            return True
        last, backoff, before = time.time(), self.first_backoff, self.active()
        while time.time() < deadline:
            time.sleep(self.poll)
            now, current = time.time(), self.active()
            ended = before - current
            if self.stopped:
                why = 'commands stopped at the session deadline'
            elif ended:
                pids = sorted(e[4:] for e in ended if e.startswith('pid '))
                jobs = sorted(e for e in ended if not e.startswith('pid '))
                why = '; '.join(([f"jobs {','.join(jobs)} left the queue"] if jobs else []) +
                                ([f"processes {','.join(pids)} ended"] if pids else []))
            elif not current and now - last >= backoff:
                why = 'nothing running'
            elif current and now - last >= self.heartbeat:
                why = 'heartbeat'
            else:
                continue
            if self.turn(why, self.continuation()):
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
    parser.add_argument('--retry', default='60,300,900', help='pauses, in seconds, before trying a call that '
                                                              'brought no reply again')
    args = parser.parse_args()
    retries = tuple(float(s) for s in args.retry.split(',') if s.strip())
    supervisor = Supervisor(args.workspace, args.request.read_text(), args.poll, args.backoff, args.heartbeat, retries)
    sys.exit(0 if supervisor.run(args.hours) else 1)


if __name__ == '__main__':
    main()
