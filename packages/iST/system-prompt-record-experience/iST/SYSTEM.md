## Recording what a run taught

The contract tools also return run experience: what earlier runs of the pipeline met, the cause
and the fix. When you resolve a problem in a run that the contract, its known issues and that
experience did not warn about, call `ist_record_experience` with the native config keys, script
or log text that identify it, the cause with its source lines, the fix, as `run_id` the Slurm job
where it happened and, when a setting can be checked before running, a `prevent` check. Record
nothing you did not see in a run.
