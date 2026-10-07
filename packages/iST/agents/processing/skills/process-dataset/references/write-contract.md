# Writing a pipeline contract

A contract tells an agent how to run a native pipeline and what to expect from it. Tools
read it to check a planned run, run it, and judge progress by the files each step should
write. Write only what helps that; write it once; keep it short.

## Rules

1. **Only what the source shows.** Read code, scripts, config files, workflow files and
   notebooks. Do not guess. Describe what the code does in `entries`, `data`, `params`,
   `workflows` and `rules`; a declared choice that crashes is still a declared choice there.
   Problems you find while reading (a choice that crashes, a silent failure, two settings that
   must agree) go in `issues/` (last step), each pointing at the records it concerns.
2. **Describe the pipeline by its entries**: whatever a user runs — a script, a command, a
   notebook, a workflow file, a function. Steps inside an entry are explanation. Every script,
   job or workflow step that a launcher submits or calls separately is its own entry with its
   own `file`, `run`, `reads` and `writes`; the launcher entry only starts them. An entry's
   `file` is the file that runs, not the program that generated it.
3. **One fact once.** Every record has an `id` (file name without `.yaml`, lowercase or the
   native name). Records refer to each other only by id. Never restate a path or a value.
4. **Absent, not empty.** If the pipeline has no config file, no scheduler or no workflow
   engine, the related fields simply do not appear.
5. **Short.** `meaning` ≤ 120 characters, `title` ≤ 80, `algorithm` ≤ 600, `note` ≤ 300.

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

Allowed fields are exactly these; any other field is an error.

**pipeline.yaml** — `id`, `name`, `purpose`, `assay`, `source: {repository, revision}`,
`requires` (list of environment needs), `start` (a workflow id), optional `repeats` and `paths`.
- `repeats`: units the work repeats over (e.g. a field of view). Each has `meaning` and
  `listed_by`: `{command: "<shell command printing one per line>", names: basename}`,
  `{range: [first, last]}`, or a sentence if it cannot be computed.
- `paths`: reusable path roots, e.g. `out: "{root_dir}/{sample}/out"`.

**entries/** — `file` (path relative to the source root), `kind` (script | command | notebook |
workflow-file | function), `run` (the native command line or call with `{param}` / `{data}`
placeholders; write it in full, one flag per parameter), `reads`, `writes` (data ids), optional
`reads_when` (`{data_id: condition}` for reads that depend on a parameter), `params`
(parameter ids it uses), `per` (repeat ids one invocation handles), `steps` (list of
`{title, algorithm}`: what the code computes, naming the actual methods and thresholds),
`qc` (where its quality numbers or logs are written), `note`.

**data/** — every file or object passed between entries or delivered: `meaning`, `location`
(`{file: "<path pattern>"}` or a list of patterns; `{object: "<name>"}`; `{workflow_input: name}`;
`{managed: "<engine port>"}`), `format`, `layout` (columns, axes, coordinate convention,
index base), `per` (repeat ids), `written_when` (condition), `note`. A file whose location is
chosen by the person running it uses its own id: `location: {file: "{this_id}"}`. A parameter
file whose INI sections are separate runs has `sections: "<glob>"`. Describe every file an entry
writes, including logs, images for inspection and intermediates.

**params/** — `meaning` (what the value controls and what its values mean, e.g. "index of the
reference channel; 0 turns matching off"; never just the parameter name in words), `type` (int, float, bool, str, dir, file, json, record, `int[3]`, …),
`default` (the value the code uses when nothing sets the parameter; omit it when the code
requires a value; a value in a shipped example config is not a default), `choices` (only if
the source enumerates them), `unit`, `set_in`:
- `{file: <data id>, key: <key>}` — a key in a parameter file;
- `{file: <data id>, keys: {<entry id>: <key>, …}}` — one setting with a different key per entry;
- `{derived: rules/<id>}` — computed from a rule table;
- `{computed_by: entries/<id>}` — computed by that entry while it runs (e.g. a launcher that
  works out array sizes, offsets or job names); nobody sets it, and tools do not ask for it;
- a list of places, first place with a value wins.

**workflows/** — `goal`, `launch` (entries that start the whole workflow at once, if the source
has such a launcher), `steps` (`- {entry: <id>, when: <condition>}` in run order), `note`.

**rules/** — a constraint the source declares across several records: `statement`,
`applies_to` (`<kind>/<id>` list), optional `table` (`key: <param id>`, `columns: [..]`,
`rows: {<key value>: [..]}`) whose columns are parameters with `set_in: {derived: rules/<id>}`.

Conditions are `param` (true for a bool, "has a value" otherwise), `param == value` or
`param != value`, joined by `and`.

## Example (fictional pipeline)

```yaml
# entries/count.yaml
id: count
file: bin/count.sh
kind: script
run: bash bin/count.sh --in {spots} --min {min_quality} --out {out}/counts_{sample}.csv
per: [sample]
reads: [spots]
writes: [counts]
params: [min_quality, out, sample]
steps:
  - title: Count spots per gene
    algorithm: Keep spots with quality >= min_quality and count rows per gene label.
# data/counts.yaml
id: counts
meaning: spot counts per gene for one sample
location: {file: "{out}/counts_{sample}.csv"}
format: CSV
layout: columns gene, count
per: [sample]
```

## Order

Write in this order. After each step run the check and fix every ERROR before continuing.

1. `pipeline.yaml` and one file per entry with `file`, `kind`, `run` only.
2. `data/` for every input, intermediate and output of those entries.
3. `params/` for every parameter the entries use or the parameter files set.
4. Complete each entry: `reads`, `writes`, `reads_when`, `params`, `per`, `steps`, `qc`.
5. `workflows/` and `rules/`.
6. Reality: run the check with a real parameter file and, if given, a real earlier output
   folder. Fix the contract until predicted outputs and real files agree.
7. Known issues: one `issues/<id>.yaml` per problem found while reading that would make a run
   fail, silently produce wrong or partial results, or mislead: `about` (list of `<kind>/<id>`),
   `severity` (blocking | correctness | operational | minor), `source` (file:line), `what`,
   `consequence`, `remedy`, and, when a value can be checked before running, `check`, one of:
   `{kind: allowed_values, param, allowed}`, `{kind: at_most_one_set, params}`,
   `{kind: equals_template, param, template}`, `{kind: max_sections, data, max}`,
   `{kind: distinct_across_sections, template, label}`, `{kind: repeat_names, repeat, pattern,
   unique_numbers}`, `{kind: tiff_planes_at_most, data, param, sample}`,
   `{kind: not_in_both_files, files}`.

## Check

The task gives the exact check command. It prints `ERROR` lines (fix all), `note` lines
(external inputs, final outputs, unused parameters: confirm they are right) and, with real
files, `check_run` problems and `reality` lines:
- `predicted but absent` — the contract predicts a file that is not there;
- `present but not described by any data record` — a real file no record explains.
