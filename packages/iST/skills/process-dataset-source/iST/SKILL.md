---
name: ist-process-dataset
description: Run a native iST pipeline on a dataset from its own source - check, start, follow and recover.
---

Your working directory is the workspace. Runs, their logs and outputs stay inside it.

1. **Understand the pipeline.** Read its README and documentation, its launchers and example
   configurations, and the code they call: the steps and how they are started, the parameter
   files a run needs, inputs, final outputs, how it restarts and what environment it needs.
2. **Prepare the run.** Copy the parameter files into the workspace and edit only the copies:
   point inputs at the user's data and every output at the workspace.
3. **Check before starting.** Read each setting you rely on against the code that reads it.
   Fix what would fail in your copies. Never start a run you expect to fail to see what happens.
   A step that needs a person is the user's to do: ask, then go on.
4. **Start.** Run the pipeline's work as Slurm jobs, from the workspace: submit it with sbatch,
   or with the pipeline's launcher where that submits the jobs itself. Note the commands and the
   job ids in the workspace.
5. **Follow.** Check jobs with squeue and sacct and the files each step writes. Do not wait
   inside a turn: once your jobs are submitted or running, end the turn; you are called back when
   one of them leaves the queue (or after a while if nothing runs). When a step stalls or fails,
   read its logs and the code they point to, find the root cause, fix the copies and restart only
   what is needed.
6. **Deliver.** When everything the request asks for exists and you have checked it, begin your
   reply with DONE, then report the outputs and where they are, what ran, what failed or was
   skipped, what you changed and why (including any environment you used in place of the one
   the pipeline names), and anything still uncertain.
