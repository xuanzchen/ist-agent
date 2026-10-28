# Writing a pipeline contract (format 2.0)

A contract tells an agent how to run a native pipeline and what to expect from it. Tools
read it to check a planned run, run it, and judge progress by the files each entry should
write. Write only what helps that; write each fact once; keep it short.

The format holds only what pipelines of every kind share. How this pipeline organizes its own
configuration (which INI section is a run, which file overrides which, how stages are
switched), how it restarts and what environment it needs are written in words, in the notes of
`pipeline.yaml` and in issues. Never invent a structure for something the format does not
have: write it in words.

## Rules

1. **Only what the source shows.** Read code, scripts, config files, workflow files and
   notebooks; do not guess. Describe what the code does in `entries`, `data`, `params`,
   `workflows` and `rules`; a declared choice that crashes is still a declared choice there.
   Problems found while reading (a choice that crashes, a silent failure, two settings that
   must agree, a stage that is off by default and fails silently) go in `issues/`, each
   pointing at the records it concerns.
2. **Describe the pipeline by its entries**: whatever a user runs (a script, a command, a
   notebook, a workflow file, a function) and the steps of the workflow or command that does
   the work, one level deep: every script or job a launcher submits, every process, rule or
   nested workflow the top workflow calls, every stage a command runs in turn. A wrapper that
   only sets up a run and calls one workflow (an nf-core `main.nf`) is the launcher; the
   steps of the workflow it calls are the entries. A step that is itself a workflow is ONE
   entry and nothing inside it is an entry: its processes and its plumbing (reading a schema,
   staging inputs, starting and stopping a compute cluster, making a temp name, splitting
   work into chunks) are its `steps`. A step started by something else has kind `stage` and
   no `run`; a step that needs a person (a visual check, a manual annotation) has kind
   `manual`. Two entries rarely share a `file`; the check reports it. An entry's `file` is
   the file that runs; a file another entry generates is written `generated:<data id>`.
3. **One fact once.** Every record has an `id`: its file name without `.yaml`, lowercase or
   the native name, unique across all kinds. Records refer to each other only by id.
4. **Absent, not empty.** If the pipeline has no config file, no scheduler or no engine, the
   related fields do not appear. Never write empty lists or empty strings as placeholders.
5. **Short.** `meaning` ≤ 120 characters, `title` ≤ 80, `algorithm` ≤ 600, `note` ≤ 300,
   `statement` and `what` ≤ 400, `consequence` and `remedy` ≤ 300, `configuration` ≤ 1200,
   `restart` and `environment` ≤ 600, a formula's `holds` ≤ 200 besides spaces.
6. **Useful to an operator.** A setting that every stage reads under its own prefixed key
   (`gr_partition`, `ls_partition`, …; CPUs, array sizes, waits, script paths) is ONE
   parameter with one place per stage (`for`), not one record per stage; the check reports
   such families. One setting that can be given in several places (a parameter file and a
   workflow input, two files) is one parameter whose `set_in` lists them in precedence
   order, not one parameter per place. A launcher lists only the parameters it uses itself, not every value it
   passes on. `written_when` only where an output is conditional inside its entry. A
   parameter's meaning says what its values do, never just its name in words.

## Layout

```text
CONTRACT_DIR/
├── pipeline.yaml
├── entries/<id>.yaml
├── data/<id>.yaml
├── params/<id>.yaml
├── workflows/<id>.yaml
├── rules/<id>.yaml
└── issues/<id>.yaml
```

Allowed fields are exactly these; any other field is an error. Fields marked * are required.

**pipeline.yaml**: `format`* (`2.0`), `id`* (stable name of the pipeline, the same for every
revision), `name`*, `purpose`*, `assay`, `source`* `{repository, revision}`, `requires` (list
of environment needs), `start`* (a workflow or entry id), `repeats`, and three notes in words,
each citing the source lines it rests on as `(file:line)`:
- `configuration`: which files, flags and defaults make up one run; how one run is chosen
  when a file holds several; which source overrides which (command line, files, defaults);
  where the defaults live; how stages are switched on and off, and what is off by default.
- `restart`: what a rerun skips, reuses or overwrites, and how to continue a stopped run.
- `environment`: interpreters, modules, environments (by name), containers, network access.
- `repeats`: units the work repeats over (a field of view, a tile, a round). Each has
  `meaning` and `listed_by`: `{range: [first, last]}`; a place in a parameter file
  `{file: <data id>, at: <JSONPath>}` (e.g. the ids of a samplesheet, `$[*].id`); a file
  pattern `{files: "<pattern with {params}>", names: basename | stem | path}`; a command
  `{command: "<shell command printing one name per line>", names: basename}`; or a sentence
  when none of these lists them (the agent then lists them).

**entries/**: `file`*, `kind`* (script | command | notebook | workflow | function | stage |
manual), `run` (the command line that runs this entry on its own, exactly as a user would,
with `{param}`, `{data}` and `{repeat}` placeholders and one flag per parameter; leave `run`
out when only a launcher or engine starts the entry), `reads`, `writes` (data ids),
`reads_when` (`{data_id: condition}` for reads that depend on a parameter), `params`
(parameter ids it uses), `per` (repeat ids one invocation handles), `steps` (list of
`{title, algorithm}`: what the code computes, naming methods and thresholds), `qc` (data ids
holding its quality numbers), `log` (path pattern(s) of its logs; `*` for job numbers),
`resources` (`time`, `cpus`, `memory`, `gpus`, `partition`, as literals or `{param}`), `env`
(shell lines run before `run`, e.g. `module load matlab/2023a`), `note`.

**data/**: every file or object passed between entries or delivered: `meaning`*,
`location`* with exactly one of `file` (path pattern or list of patterns; a URL for remote
data), `object` (name in memory), `workflow_input` (input name of a workflow engine),
`managed` (an engine's output), plus `published` (pattern where an engine copies managed
data, if it does); `format` (name the format: JSON, YAML, TOML, INI, CSV, TSV and dotenv are
the ones the tools read; say what any other is, e.g. "Nextflow config", "MATLAB script"),
`layout` (columns, axes, coordinate convention, index base), `per` (repeat ids),
`written_when` (condition), `note`. A file whose location is chosen by whoever runs it uses
its own id: `location: {file: "{this_id}"}`.

**params/**: `meaning`*, `type` (int, float, bool, str, dir, file, json, record, or a list
type `int[]`, `int[3]`, `str[]`), `default` (the value the code uses when nothing sets it;
`null` when the code treats an absent value as a choice of its own, such as automatic or
all, which `meaning` then states; omit only when the code requires a value; a value in a
shipped example config is not a default), `choices` (only if the source enumerates them; for
a list type, the allowed items), `unit`, `set_in`*: one place or a list of places in native
precedence order (the first place that has a value wins; a value the agent gives wins over
all):
- `{file: <data id>, at: <JSONPath>}`: a value in a parameter file. The tools read the file
  into a tree with its standard reader and take the value at `at` (JSONPath, RFC 9535):
  - JSON, YAML, TOML: as parsed: `$.outputs.dir`, `$['key with space']`;
  - INI: sections → keys, with `DEFAULT` values in every section and `%(name)s`
    interpolation applied: `$.file_names.input_dir`; when each section is a separate run,
    a given parameter names this run's section: `$['{job_section}'].run_stitch`;
  - CSV and TSV: a list of rows: `$[*].filename`, `$[?@.id == '{round}'].filename`;
  - dotenv: `$.DATA_HOME`;
  - an item of a list chosen by a field: `$.analysis_tasks[?@.task == 'Decode'].parameters.x`.

  `{param}` placeholders in `at` are filled from given values. `for: [entries/<id>, …]`
  limits the place to those entries (one setting each stage reads under its own key). For a
  file in any other format (an engine config, a script with the value as a variable) write
  the place anyway, `at` naming the key or variable (`$.params.max_cpus`, `$.minIntensity`):
  the tools do not read it and the agent gives the value.
- `{given: flag | argument | variable | cell | input, name: <native name>}`: supplied by
  whoever runs the entry (a command-line flag, a function argument, an environment variable,
  a notebook parameter cell, an engine input given on the command line);
- `{computed_by: entries/<id>}`: computed by that entry while it runs and passed on (array
  sizes, offsets, generated names). Runtime state such as "a cache file exists" or "the
  tile had cells" is not a parameter: write it in an algorithm, a note or an issue.

`null` or `none` in a parameter file means "not set"; so does an empty value in INI, CSV, TSV and
dotenv files, which have no null. An empty string in JSON, YAML or TOML is a value.

**workflows/**: `goal`*, `launch` (entries that start the whole workflow at once, if the
source has such a launcher), `steps`* (`- {entry: <id>, when: <condition>}` in run order),
`note`.

**rules/**: a constraint the source declares across several records: `statement`*,
`applies_to`* (`<kind>/<id>` list).

**issues/**: one per problem found while reading that would make a run fail, silently
produce wrong or partial results, or mislead: `about`* (list of `<kind>/<id>`), `severity`*,
`source`* (file:line, or file:line-line), `what`*, `consequence`, `remedy`, `check`.
- `severity`: blocking (the run fails or must not be started), correctness (it runs but the
  results are wrong or incomplete), operational (running or recovery is affected, results
  are not), minor.
- `check`, when a parameter value can be checked before running, one of:
  `{kind: allowed_values, param, allowed}`, `{kind: at_least, param, min}`,
  `{kind: at_most, param, max}`, `{kind: pattern, param, pattern}` (a regular expression the
  value must match), `{kind: at_most_one_set, params}`, `{kind: equals_template, param,
  template}`, `{kind: formula, holds: "<formula>"}` for a relation between parameters (`end >=
  start`, `y_col == x_col + 1`, `anchor in channels`, `len(order) == rounds`, `x != None`, `not
  flag or a <= b`); any check may add `when: <condition>` to apply only then. A formula uses
  parameter ids, numbers, strings, None/True/False, lists, `x[i]`, `+ - * / // %`, comparisons,
  `in`, `and`/`or`/`not`, `len()` and `lower()`. A parameter set to null, left empty or set
  to the text none or null (any case) is None (test it with `x != None`, never against `""`
  or `"none"`); the
  formula does not apply when it compares, adds, measures or looks inside None, or names a
  parameter nothing sets. A formula states one condition the source tests or fails on; when
  stating the problem would mean redoing the pipeline's own logic (which of several places
  applies, which branch runs) or it does not fit in 200 characters besides spaces, the issue
  stays in words.
  A short check that misses a rare case is better than a long one nobody can verify by
  reading. A check applies when an entry in the issue's `about` would run.
  A check must not refuse settings that work: list every value that works in `allowed`. Add a check only where
  the source shows the failure; a failure that rests on how an engine or library outside the
  source behaves is an assumption, stated as one in `consequence`, with no check. A problem
  that depends on the contents of data files, not on parameter values, stays an issue in words.

Conditions are `param` (true for a bool, "has a value" otherwise), `param == value` or
`param != value`, joined by `and`.

## Example (fictional pipeline)

```yaml
# pipeline.yaml (part)
configuration: >-
  One run is one [JOB_*] section of the batch INI; keys it lacks come from [DEFAULT]
  (bin/run.py:40-52). Stages run only when their run_<stage> key is true; all are false in
  the shipped file (config/batch.ini:12-20).
# entries/count.yaml
id: count
file: bin/count.sh
kind: script
run: bash bin/count.sh --in {spots} --min {min_quality} --out {out_dir}/counts_{sample}.csv
per: [sample]
reads: [spots]
writes: [counts]
params: [min_quality, out_dir]
log: "{out_dir}/logs/count_{sample}.log"
env: [module load python/3.11]
steps:
  - title: Count spots per gene
    algorithm: Keep spots with quality >= min_quality and count rows per gene label.
# data/counts.yaml
id: counts
meaning: spot counts per gene for one sample
location: {file: "{out_dir}/counts_{sample}.csv"}
format: CSV
layout: columns gene, count
per: [sample]
# params/min_quality.yaml
id: min_quality
meaning: lowest spot quality kept; spots below it are dropped before counting
type: float
default: 0.5
set_in: [{given: flag, name: --min}, {file: batch, at: "$['{job_section}'].min_quality"}]
```

## Check

The task gives the check command. It prints `ERROR` lines (fix all), `note` lines (external
inputs, final outputs, unused parameters: confirm they are right) and, with real files,
`check_run` problems and `reality` lines:
- `predicted but absent`: the contract predicts a file that is not there;
- `present but not described by any data record`: a real file no record explains.

In `checks.yaml`, `values` holds only what a run is given (parameters with a `given` place,
the section of this run) and values set in files the tools do not read. A value the given
parameter files set must be read from them: giving it there hides a wrong place.
