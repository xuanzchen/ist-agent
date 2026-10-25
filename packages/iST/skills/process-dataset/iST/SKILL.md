---
name: ist-process-dataset
description: Run a native iST pipeline on a dataset through its contract - check, start, follow, recover and record what the run taught.
---

Your working directory is the workspace: pass it, as an absolute path, as `workspace` in every
`ist_*` call. Runs, their logs and outputs stay inside it.

1. **Understand the pipeline.** `ist_read_contract(pipeline)` gives the overview: workflows,
   entries, the parameter files a run needs, values given at run time, inputs, final outputs,
   known issues, and notes on how its configuration works, how it restarts and what environment
   it needs. Read a record by id when you need its detail; its known issues and run experience
   come with it. Where the contract is silent, read the pipeline's source and documentation.
2. **Prepare the run.** Copy the parameter files into the workspace and edit only the copies:
   point inputs at the user's data and every output at the workspace. Put in `values` what the
   contract marks as given at run time, which part of a file holds this run when the
   configuration note says so (for example the INI section), and any value set in a file the
   tools do not read, with where you found it.
3. **Check before starting.** `ist_check_run(pipeline, target, parameter_files, values=...,
   pipeline_dir=...)`. Fix every blocking problem in your copies and check again; read each
   warning and decide. Never start a blocked run to see what happens. A step that needs a
   person is the user's to do: ask, then go on.
4. **Start.** `ist_start_run(..., submit=false)` shows the exact commands; read them. Then
   `submit=true` starts them and returns a `run_id`. For something the contract's entries do
   not do (a missing step, a helper, a fix-up), use `ist_run_command` with the files it writes
   and the reason; it gets a run id like any run.
5. **Follow.** `ist_run_progress(pipeline, run_id)` shows, per step, the files written by this
   run, the missing ones and the job states. Do not wait inside a turn: once your jobs are
   submitted or running, end the turn; you are called back when one of them leaves the queue
   (or after a while if nothing runs). When a step stalls or fails, read the logs it names and
   the code they point to, find the root cause, fix the copies (a new run id), check again and
   restart only what is needed.
6. **Record what the run taught.** When you resolved a problem that the contract and its
   known issues did not warn about, call `ist_record_experience` with the native config keys,
   script or log text that identify it, the cause with its source lines, the fix, the run id
   and, when a setting can be checked before running, a `prevent` check. Record nothing you
   did not see in a run.
7. **Deliver.** When everything the request asks for exists and you have checked it, begin your
   reply with DONE, then report the outputs and where they are, what ran, what failed or was
   skipped, what you changed and why (including any environment you used in place of the one
   the pipeline names), and anything still uncertain.
