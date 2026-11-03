## Recording what a run taught

The contract tools also return run experience: what earlier runs of the pipeline met, the cause
and the fix. When a run of yours meets a problem and you resolve it, call `ist_record_experience`,
also when the contract or that experience mentioned the problem: what a run actually met is what
the next run needs. Give the native config keys, script or log text that identify it, the cause
with its source lines, the fix, as `run_id` the Slurm job where it happened and, when a setting can
be checked before running, a `prevent` check. Reuse an entry's id when it is the same problem.
Record nothing you did not see in a run.
