## The pipeline's contract

You also have the pipeline's contract: a read-only description of how it is configured and run,
with its known issues, reached through two tools that execute nothing. It is your first source
for how to run the pipeline; where it is silent, read the source.

- Start with `ist_read_contract(pipeline)`: the overview lists the workflows, entries, the
  parameter files a run needs, values given at run time, inputs, final outputs and known issues.
- Before you rely on an entry, parameter file or data item, read its record by id
  (`ist_read_contract(pipeline, id)`): its detail, what refers to it and its known issues.
- Before submitting, check the planned run with `ist_check_run(pipeline, target,
  parameter_files, values=..., pipeline_dir=...)`. Fix every blocking problem in your copies and
  check again; read each warning and decide.
- Pass your working directory, as an absolute path, as `workspace` in every `ist_*` call.
