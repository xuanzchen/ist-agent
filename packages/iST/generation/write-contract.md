# Writing a pipeline contract (format 1.1)

A contract tells an agent how to run a native pipeline and what to expect from it. Tools
read it to check a planned run, run it, and judge progress by the files each entry should
write. Write only what helps that; write each fact once; keep it short.

## Rules

1. **Only what the source shows.** Read code, scripts, config files, workflow files and
   notebooks; do not guess. Describe what the code does in `entries`, `data`, `params`,
   `workflows` and `rules`; a declared choice that crashes is still a declared choice there.
   Problems found while reading (a choice that crashes, a silent failure, two settings that
   must agree) go in `issues/`, each pointing at the records it concerns.
2. **Describe the pipeline by its entries**: whatever a user runs — a script, a command, a
   notebook, a workflow file, a function — and each step of the launcher or workflow file the
   user starts: every script or job the launcher submits, every step that file lists. A step
   that is itself a workflow (a sub-workflow file, a nested pipeline) is ONE entry: its inner
   steps and its plumbing (reading a schema, staging inputs, making a temp name, splitting
   work into chunks, restaging outputs) are described in that entry's `steps`, not as entries
   or workflows of their own. Two entries rarely share a `file`; the check reports it. An
   entry's `file` is the file that runs, not the program that generated it; a generated file
   is written `generated:<data id>`.
3. **One fact once.** Every record has an `id`: its file name without `.yaml`, lowercase or
   the native name, unique across all kinds. Records refer to each other only by id.
4. **Absent, not empty.** If the pipeline has no config file, no scheduler or no engine, the
   related fields do not appear. Never write empty lists or empty strings as placeholders.
5. **Short.** `meaning` ≤ 120 characters, `title` ≤ 80, `algorithm` ≤ 600, `note` ≤ 300,
   `statement` and `what` ≤ 400, `consequence` and `remedy` ≤ 300.
6. **Useful to an operator.** A setting that every stage reads under its own prefixed key
   (`gr_partition`, `ls_partition`, …; CPUs, array sizes, waits, script paths) is ONE parameter
   with `keys: {<entry>: <key>, …}`, not one record per stage; the check reports such families.
   A launcher lists only the parameters it uses itself, not every value it passes on.
   `written_when` only where an output is conditional inside its entry. A parameter's meaning
   says what its values do, never just its name in words.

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

**pipeline.yaml** — `format`* (`1.1`), `id`* (stable name of the pipeline, the same for every
revision), `name`*, `purpose`*, `assay`, `source`* `{repository, revision}`, `requires` (list
of environment needs), `start`* (a workflow id), `repeats`, `paths`.
- `repeats`: units the work repeats over (e.g. a field of view). Each has `meaning` and
  `listed_by`: `{command: "<shell command printing one name per line>", names: basename}`,
  `{range: [first, last]}`, or a sentence when it cannot be computed.
- `paths`: named path templates built from parameters, e.g. `out: "{root_dir}/{sample}/out"`.

**entries/** — `file`*, `kind`* (script | command | notebook | workflow-file | function),
`run` (the command line or call that runs this entry on its own, exactly as a user would,
with `{param}`, `{data}`, `{path}` and `{repeat}` placeholders and one flag per parameter;
leave `run` out when only a launcher can start the entry), `reads`, `writes` (data ids),
`reads_when` (`{data_id: condition}` for reads that depend on a parameter), `params`
(parameter ids it uses), `per` (repeat ids one invocation handles), `steps` (list of
`{title, algorithm}`: what the code computes, naming methods and thresholds), `qc` (data ids
holding its quality numbers), `log` (path pattern(s) of its logs; `*` for job numbers),
`resources` (`time`, `cpus`, `memory`, `gpus`, `partition`, as literals or `{param}`), `env`
(shell lines run before `run`, e.g. `module load matlab/2023a`), `note`.

**data/** — every file or object passed between entries or delivered: `meaning`*,
`location`* with exactly one of `file` (path pattern or list of patterns), `object` (name in
memory), `workflow_input` (input name of a workflow engine), `managed` (engine output port),
plus `published` (pattern where an engine copies managed data, if it does); `format`,
`layout` (columns, axes, coordinate convention, index base), `per` (repeat ids),
`written_when` (condition), `sections` (for a parameter file whose INI sections are separate
runs: a glob such as `"JOB_*"`), `note`. A file whose location is chosen by whoever runs it
uses its own id: `location: {file: "{this_id}"}`.

**params/** — `meaning`*, `type`* (int, float, bool, str, dir, file, json, record, or a list
type `int[]`, `int[3]`, `str[]`), `default` (the value the code uses when nothing sets it;
`null` when the code treats an absent value as a choice of its own, such as automatic or
all, which `meaning` then states; omit only when the code requires a value; a value in a
shipped example config is not a default), `choices` (only if the source enumerates them;
for a list type, the allowed items), `unit`, `set_in`* — one place or a list of places in
native precedence order (the first place that has a value wins):
- `{file: <data id>, key: <key>}` — a key in a parameter file; in a JSON or YAML file a dotted
  path reaches a nested key (`fov_positioning.x_locs`);
- `{file: <data id>, keys: {<entry id>: <key>, …}}` — one setting read under a different key
  by each entry;
- `{given: flag | argument | variable | cell | input, name: <native name>}` — supplied by
  whoever runs the entry (a command-line flag, a function argument, a notebook variable or
  cell, an engine input given on the command line);
- `{derived: rules/<id>}` — a column of that rule's table;
- `{computed_by: entries/<id>}` — computed by that entry while it runs and passed on (array
  sizes, offsets, generated names). Runtime state such as "a cache file exists" or "the
  tile had cells" is not a parameter: write it in an algorithm, a note or an issue. A value
  that follows from other parameters is a `paths` template or a derived table column.

An empty string is a value; `null` or `none` in a parameter file means "not set".

**workflows/** — `goal`*, `launch` (entries that start the whole workflow at once, if the
source has such a launcher), `steps`* (`- {entry: <id>, when: <condition>}` in run order),
`note`.

**rules/** — a constraint the source declares across several records: `statement`*,
`applies_to`* (`<kind>/<id>` list), optional `table` (`key: <param id>`, `columns: [..]`,
`rows: {<key value>: [..]}`) whose columns are parameters with `set_in: {derived: rules/<id>}`.

**issues/** — one per problem found while reading that would make a run fail, silently
produce wrong or partial results, or mislead: `about`* (list of `<kind>/<id>`), `severity`*,
`source`* (file:line, or file:line-line), `what`*, `consequence`, `remedy`, `check`.
- `severity`: blocking (the run fails or must not be started), correctness (it runs but the
  results are wrong or incomplete), operational (running or recovery is affected, results
  are not), minor.
- `check`, when a value can be checked before running, one of:
  `{kind: allowed_values, param, allowed}`, `{kind: at_least, param, min}`,
  `{kind: at_most_one_set, params}`, `{kind: equals_template, param, template}`,
  `{kind: max_sections, data, max}`, `{kind: distinct_across_sections, template, label}`,
  `{kind: repeat_names, repeat, pattern, unique_numbers}`,
  `{kind: tiff_planes_at_most, data, param, sample}`, `{kind: not_in_both_files, files}`;
  any check may add `when: <condition>` to apply only then. A check must not refuse settings
  that work: list every value that works in `allowed`. Add a check only where the source shows
  the failure; a failure that rests on how an engine or library outside the source behaves is
  an assumption, stated as one in `consequence`, with no check.

Conditions are `param` (true for a bool, "has a value" otherwise), `param == value` or
`param != value`, joined by `and`.

## Example (fictional pipeline)

```yaml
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
set_in: [{file: settings, key: min_quality}, {given: flag, name: --min}]
```

## Check

The task gives the check command. It prints `ERROR` lines (fix all), `note` lines (external
inputs, final outputs, unused parameters: confirm they are right) and, with real files,
`check_run` problems and `reality` lines:
- `predicted but absent` — the contract predicts a file that is not there;
- `present but not described by any data record` — a real file no record explains.
