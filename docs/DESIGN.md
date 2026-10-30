# Design

Agreed with the user on 2026-10-01; revised after the design review of 2026-10-08.
This is the only design document; change it only with the user's agreement.

## Goal

Three agents: **builder**, **optimizer** and **processor**. The processor comes first:
given a native pipeline, data and the cluster, it runs the pipeline correctly,
monitors it, recovers failures and delivers checked results. The processor with
memory is the thesis; memory on/off comparison is its central evaluation.

## Parts of the processor

```text
processor agent (Magenta; prompt holds the workflow only, no pipeline details)
    │ calls
    ▼
MCP tools (written once, shared by all pipelines)
    ├── read ──▶ contract: one per pipeline revision, generated from source
    ├── read ──▶ memory: what running it taught; can be switched off as a whole
    │
    ▼ executes
native pipeline code + Slurm + data (native repository unchanged)
```

- **Contract**: what reading the source shows, in one pipeline-independent format,
  including known issues found while reading (`issues/`). Example: `gd_spotfinding_method`
  in {max3d, log3d, SpotFlow} is a parameter record; "log3d passes an undefined parameter
  and always fails" is a known issue with a check.
- **Memory**: only what was learned after running — a problem seen, its root cause, the
  fix and a check that prevents it next time, with evidence. Entries name native things
  (config keys, script paths, file patterns, error text), never contract ids, and are kept
  per pipeline (`pipeline.yaml` `id`), so regenerating a contract does not orphan them.
  Run-found issues will later feed the optimizer.
- **Tools**: a standard MCP server, loadable by Magenta (`runtime = "mcp"`), Claude Code
  and Codex. Code does what code does better; the agent does what needs judgement.

## Contract format (version 2.0)

Agreed with the user on 2026-10-26; it replaces 1.1 (2026-10-08), which had grown around
Auto_starFinder. `packages/iST/mcp/validate.py` enforces it and the writing guide
(`packages/iST/generation/write-contract.md`) teaches it. Any change needs the user's agreement
and must update all three together.

A contract tells an agent how to operate one pipeline, and gives the tools just enough
structure to start runs, check them before they start and follow them. The agent is general;
the contract is a guide, not a cage. What it does not describe, the agent reads in the source
and runs as an ad hoc command, with the same records and safety checks.

What belongs in the format:

1. **Only what pipelines of different kinds share.** A structure enters the format only when
   pipelines that are run in different ways need it. What only one pipeline does (which INI
   section is a run, which file overrides which, how its stages are switched) is prose for the
   agent: the `configuration`, `restart` and `environment` notes, `note` fields and issues.
   The count of pipelines that use each field (over all contracts) shows what to remove.
2. **The tools know no pipeline's conventions.** They read only the formats listed below, with
   their standard readers, and point into them with JSONPath (RFC 9535). Any other value is
   given by the agent.
3. **Missing structure never blocks.** Everything is optional except `id`, `name`, `purpose`,
   `source` and one way to start the pipeline; what the contract lacks, the agent reads in the
   source. The pre-run check blocks what it can see would fail (a value nothing sets, a wrong
   type or choice, a missing input, a blocking known issue), and the agent may start anyway
   with a reason; the tools refuse outright only a run that would write outside the allowed
   folders and an entry that needs a person.
4. **Generality is tested on pipelines the format was not designed from.** It was designed from
   Auto_starFinder, PIPEFISH, coppafisher, easifish and MERlin, which differ in how they start
   (a generated Slurm controller, CWL, a Python command, Nextflow, Snakemake behind a command)
   and in where values live. It is tested on hold-outs (Baysor, the Nilsson lab's
   `in_situ_seq`); a hold-out that needs a change is a finding, and the change follows rule 1.

One folder per pipeline revision, one subfolder per kind, one file per record, each with an
`id` equal to its file name and unique across kinds; records refer to each other as
`<kind>/<id>`.

| Kind | Each record states |
|---|---|
| `pipeline.yaml` | `format: 2.0`, `id` (stable across revisions), name, purpose, assay, source repository and revision, `requires`, `start` (a workflow or entry); optional `repeats`; notes for the agent, each citing the source: `configuration` (which files, flags and defaults make up one run, how one run is chosen, which source overrides which, how stages are switched), `restart` (what a rerun skips, reuses or overwrites, and how to continue) and `environment` (interpreters, modules, environments, containers, network) |
| `entries/` | `file`, `kind` (`script`, `command`, `notebook`, `workflow`, `function`, `stage` for a step that an engine or another entry starts, `manual` for a step that needs a person), optional `run` (the command that starts it on its own), `env` (setup lines before `run`), `reads` / `writes`, `reads_when`, `params`, `per`, `steps` (title and algorithm), `qc`, `log`, `resources`, `note` |
| `data/` | `meaning`, `location` (a `file` template; `managed` by an engine, optionally `published` to a path; an `object` in memory; a `workflow_input`), `format`, `layout`, `per`, `written_when`, `note` |
| `params/` | `meaning`, `type`, `default`, `choices`, `unit`, `set_in` (places, in the native precedence), `note` |
| `workflows/` | `goal`, `launch` (entries that start it), `steps` (entries in run order, each with an optional `when`), `note` |
| `rules/` | a constraint the source declares across records: `statement`, `applies_to` |
| `issues/` | a problem found while reading: `about`, `severity`, `source`, `what`, `consequence`, `remedy`, optional `check` |

**Places** (`set_in`):

- `{file: <data id>, at: <JSONPath>}`: a value in a parameter file. `at` may hold `{param}`
  placeholders filled from given values, such as the INI section that holds this run:
  `$['{job_section}'].run_stitch`; `for: [entries/<id>, ...]` limits a place to the entries
  that read it (one setting that each stage reads under its own key is one parameter with one
  place per stage).
- `{given: flag | argument | variable | cell | input, name}`: given when starting the run
  (command-line flags and arguments, environment variables, notebook parameter cells, engine
  inputs); the agent supplies it as `values`.
- `{computed_by: entries/<id>}`: computed while the pipeline runs (array sizes, offsets,
  generated names); unknown before.
- A value written in code (a variable in a MATLAB or Python script) is a place in that file;
  scripts are not a readable format, so the agent gives the value, and changing it means
  editing a copy of the code, a new run identity.

**Readable formats**, each read into a tree by its standard reader: JSON, YAML and TOML as
parsed; INI as sections → keys, with the `DEFAULT` section's values in every section and
`%(name)s` interpolation, as Python's `configparser` reads them; CSV and TSV as a list of rows
(column → text); dotenv as `KEY = value`. A value in any other format (a Nextflow config, a
script) is given.

**Values.** The agent may give any parameter's value, naming where it found it; a given value
is used. A value the tools can also read is compared with the given one, and a difference is
a warning. A parameter nothing sets is reported with its places, so the agent can find it.
`null` and `none` in a parameter file mean "not set"; so does an empty value in INI, CSV, TSV
and dotenv files, which have no null. An empty string in JSON, YAML or TOML is a value.

**Repeats** (`pipeline.repeats`, used by `per`): `listed_by` is a `range`, a place in a
parameter file (`{file, at}`), a file pattern (`files`), a `command`, or a sentence, in which
case the agent lists them.

**Checks** (in `issues/` with contract ids; in memory with native names): `allowed_values`,
`at_least`, `at_most`, `pattern` (a regular expression the value must match),
`at_most_one_set`, `equals_template`, and `formula` for relations between parameters
(`holds: "base_end >= base_start"`: names, numbers, strings, lists, `x[i]`, arithmetic,
comparisons, `in`, and/or/not, `len()`, `lower()`; a formula that needs a value nothing gives
does not apply; at most 200 characters besides spaces, one condition the source tests: a problem that only a formula
redoing the pipeline's own logic could state stays in words); any check may carry `when`. Conditions are `param` (true for a bool, "has a value"
otherwise), `param == value`, `param != value`, joined by `and`. An issue's check applies when
an entry in its `about` would run. A problem that depends on the contents of data files stays
an issue in words, for the agent to judge.

Severity: `blocking`: the run fails or must not be started; `correctness`: it runs but results
are wrong or incomplete; `operational`: running or recovery is affected, results are not;
`minor`.

Writing principles: only what the source shows, and a field the pipeline has no use for stays
absent; problems are issues, not edits to the records they concern; every step a launcher
starts separately is its own entry; each fact once, records referring to each other by id;
short prose.

Instances: `contracts/<pipeline id>/` for Auto_starFinder, MERlin, pipefish, coppafisher,
EASI-FISH, Baysor and in situ sequencing, each generated from scratch under the method frozen
at 813af53; the commit that installed each names the revision it describes. Memory:
`memory/<pipeline id>.yaml`, an `experience:` list written by `record_experience`.

## Using a contract (processor workflow)

Overview → pre-run check (fix settings until it passes) → run → progress (diagnose
failures from logs, adjust and rerun) → results → record experience. Tools know only the
seven kinds above; everything pipeline-specific comes from the contract's records and notes,
from the source, and from memory.

| Tool | Does |
|---|---|
| read contract | No id: overview (workflows, entries, parameter files, inputs and outputs, the configuration, restart and environment notes, issue list, record counts). With an id: that record, its known issues and, with memory on, run experience naming its native keys or file |
| pre-run check | For a planned run (workflow or entry, parameter files, given `values`): refuses unreadable parameter files; reads every value it can from its place, compares it with a given one and reports parameters nothing sets; types and choices for every entry that would run, launchers included; inputs present (workflow inputs read from the job file); outputs that would be overwritten; outputs that an earlier run of the workspace, its jobs still queued or running, writes too (a warning, also shown with the commands); outputs and logs outside the folders a run may write (`IST_WRITE_ROOTS`, by default the workspace), which block and cannot be forced; entries that need a person; issue checks; then, with memory on, memory checks. Identical problems are reported once |
| run | Executes the declared `env` and `run` lines from the pipeline checkout, with every filled value quoted; scheduler submissions are recorded with their job ids, other commands start detached with logs in the run folder. Builds every command before creating the run folder; `submit=false` only shows them; a blocked check refuses unless a reason is given; a `manual` entry is refused (a person does it). An **ad hoc command** the contract does not describe runs the same way when the agent names the files it writes (they must lie in the allowed folders) and why it is needed; it gets a run record and is not checked against the contract |
| progress | Per entry: files it should write (expanded over `per`) present, missing or older than the run; for an ad hoc command, the files it named; job states of this run; log locations of entries with problems |
| results | Checks outputs against their declared format and layout; reads declared `qc` outputs (not yet built) |
| record experience | After resolving a run problem: one memory entry in native names (`when` keys, scripts or log text; cause with source lines; fix; optional `prevent` check). Refused without a started run of this workspace as evidence, with keys the contract does not know, with a `prevent` that does not translate into a pre-run check, or with memory off. The same id again counts one more sighting |

Every tool takes `workspace`, the agent's working directory: Magenta passes tool processes
neither the session's directory nor most variables, so the agent names it (a host that knows the
session may set `IST_WORKSPACE` instead; the two must agree). Runs, logs and outputs stay inside
the workspace, and a workspace holding `.ist/memory-off` runs without memory. The server finds
contracts on a search path: `IST_CONTRACTS`, the development checkout's `contracts/`,
`~/.magenta/ist/contracts` (generated or updated on this machine), then the package's own;
memory lives in the checkout's `memory/` or `~/.magenta/ist/memory` (an installed package is
read-only).

Long runs are followed by code, not by a waiting agent: `scripts/supervise.py` gives the agent
the request, then resumes its session only when one of the jobs its runs recorded leaves the
queue, when nothing runs (after 10 min, then 20, ... up to 2 h while the agent waits), and every
2 h while jobs run; it stops when the reply begins with DONE. Polling the queue costs no model
tokens. (A single session ends when the model ends its turn; a 15-minute wake-up was rejected as
wasteful.) A call that brings no reply is tried again after 1, 5 and 15 min. Started again on a
workspace that already has a session, the supervisor does not give the request as new: it tells
the agent it was interrupted and to check its existing runs first (tested on 2026-10-17: stopped
during local registration of GBM012 and started again 12 minutes later, the agent continued the
same run without starting another, to decoded spots identical to the lab's). Waking a long session is not
cheap, because every model call sends the whole conversation again: E4's, five days later, took
one wake of 8 model calls and $1.12 to confirm a finished run.

Tool responses stay short; large content is returned as file paths. Memory enters only
through "read contract" and "pre-run check"; with memory off both return the contract
alone, and the agent must not be able to read memory files by other means.

## Generating a contract

Code controls rounds; every round is a fresh session that receives file paths and the
current problem list, never an earlier conversation
(`packages/iST/generation/orchestrate_contract.py`). Sessions run in the `generating` role, each
with the tools its round needs.

1. **Write** in fresh sessions: one for the overview and the list of entries (if entries share
   a file, one more to merge them before anything else is written), then one per group of
   entries (at most 8 groups) for their data, parameters and steps, then one for issues. A
   failed writing session is tried once more.
2. **Check** (code): structure; the pre-run check on the real parameter files given by the
   task; comparison of predicted outputs with an earlier real output folder; size (entries
   sharing a file, one setting repeated per stage under prefixed keys); blocking issues about a
   parameter without a `check`. The checked files and the source checkout are read-only to the
   writer. Reality, size and check problems may be declared not applicable, with a reason that
   goes to the report.
3. **Repair** rounds receive only the open problems.
4. **Full audit** once: read-only auditor sessions, each given a group of records and the
   source files they cite, return JSON findings; code keeps only findings whose record
   exists (a missing known issue is reported against the record it concerns; the writer
   names the new issue) and whose cited lines lie inside the source tree. Every session is
   told its tool-call and time budget at the start and again at half of it (auditors also per
   record). Near its tool-call limit an auditor is asked for its findings and the records it
   did not finish; those, and a group that ended without an answer (split in two), are audited
   again (three tries in all).
   Records never audited do not count as clean; a run stopped by the budget resumes the audit
   where it stopped.
5. **Respond**, 25 findings per session: the writer fixes each finding (in the record or in
   `issues/`), disputes it with its own source citation, or declines it with a reason
   (outside the scope, or not needed by an operator).
6. **Verify** (sessions of 25 fixes, medium thinking): given each finding, the writer's change
   and the cited lines, judge whether it is resolved and whether the change introduced an
   error. A record the verifier saw whole in a resolved fix counts as audited.
7. **Stop** when the checks are clean and every finding is resolved, disputed or left
   unresolved after two attempts; when the open problems stop changing; at the budget (cost
   and active time, checked before every session); or when sessions in a row do not reach
   the model. Before stopping, records the writer added or changed while answering that no
   auditor or verifier saw (an issue rewritten under a new id, a parameter added on the way)
   are audited and answered in turn, at most twice.

The report lists waived problems with reasons, disputed and unresolved findings, records
never audited, records changed or deleted after the audit, and cost per round. `install_contract.py WORKDIR` then copies the contract into `contracts/<pipeline id>/` and commits
it, with the revision, size, cost and what became of the audit findings; a run that did not end
clean installs only with a stated reason. Pushing stays with the user.

## Updating a contract

Pipelines change; a contract follows its pipeline from revision to revision (agreed 2026-10-09).

1. **Find** (code, every 30 days, no model): `packages/iST/generation/check_updates.py` fetches each
   pipeline's clone and compares the contract's revision with the upstream head. When they
   differ it reports the new commits, what the change touches, whether it is an update or a full
   regeneration, and a rough cost. The user decides whether to update.
2. **Plan** (code, `contract_diff.py`): entries whose script changed, directly or through code it
   calls; known issues whose cited lines changed; citations that only moved, which code moves to
   their new line numbers; parameter-file keys added, removed or changed; new scripts no entry
   covers. Above 40% affected records the run regenerates the contract instead, with the earlier
   contract as a reference.
3. **Update** (orchestrator, `update_from`): writer sessions change only the affected records,
   given the diffs; the checks run as usual; only records that changed are audited, then the
   writer answers and the verifier judges as in generation.
4. **Install** with `install_contract.py`: one commit per update, from which revision to which;
   memory entries citing source files the update changed get a `recheck` note.

## Evaluating generation

Fixed writing guide and model per condition; at least three repeats; for every final
contract the same independent audit (fixed auditor prompt and model, sampled records,
claim-level verdicts with source lines); a fixed suite of parameter files including cases
that must be refused (values given at run time that a case leaves out get placeholders);
recall of known issues by cited source lines; then one real run
(`packages/iST/generation/evaluate_contract.py`).

## Memory experiment (agreed 2026-10-09)

Question: does run memory, the experience the processor recorded while running a pipeline,
make later runs of that pipeline more reliable and cheaper without making them less correct?

- **Pipeline and data**: Auto_starFinder on GBM010–016. The lab's earlier outputs are the
  reference: one decoded table per FOV, all from one batch config. PIPEFISH and
  STATES_analysis come later, to test generality.
- **Phase 0, exploration** (memory on): 4–6 ordinary tasks (other samples, FOVs and stage
  sets) to see what actually goes wrong. Test problems come only from what happened here,
  not from invented traps.
- **Phase A, accumulation** (memory on, from empty): a sequence of tasks; the agent records
  experience. The memory is then frozen.
- **Phase B, test**: 6 tasks not seen in phase A (other samples or FOVs), fixed before the
  phase starts. Each runs with the frozen memory and without memory, 3 times per condition;
  model, contract, tools and prompts are the same in both. A learning curve (one sequence
  run with accumulating memory and without) is secondary.
- **Measures per run**: success (the outputs match the lab's: decoded spots byte for byte; a task's
  further checks for gene counts, taken from the lab's per-spot normalization report, and for
  aligned nuclei images and their shifts); failed submissions
  and failed jobs; CPU hours of failed jobs (from Slurm); model cost, tokens, wake-ups and
  wall time; memory side effects (a memory check that refuses a working setting, or
  misleading advice).
- **Isolation**: a fresh workspace per run. Without memory, the memory tools are off, and the
  memory folder and every other run's workspace are hidden from the session, because old
  session logs hold experience too. With frozen memory, the folder is read-only.
- **Memory scope**: per pipeline. Cluster and environment experience is recorded under the
  pipeline too, for now.
- **Scale**: about 36 test runs and 150–200 dollars of model cost in all.
- **One run at a time**: concurrent runs see each other's jobs in the queue. Each (task,
  repeat) is a block whose two conditions run back to back in random order, and the blocks are
  shuffled, so both conditions meet the same cluster load.
- **The shared pipeline checkout is read-only**, as in a lab's shared installation. The
  pipeline writes Slurm logs into it, so the agent must work around that (all five agents of
  the first exploration copied it into their workspace). This stays a real problem of the setup.
- **The user's conda installation is read-only** inside the sandbox. Gene counting (and other
  Python stages) activates `data_analysis_env`, which this installation lacks; that also stays a
  real problem, to be solved inside the workspace.
- **Code**: `experiments/memory/` holds `prepare.py` (shared read-only inputs and checkout),
  `run_task.py` (one isolated run and its measures; `--resume` continues a run whose job was
  stopped), `schedule.py` (a phase as a chain of Slurm jobs), `freeze.py` (read-only memory
  with a manifest), `analyze.py` (per-task means, paired sign and permutation tests), `tasks/`
  and `plans/`.
- **State**: the exploration of 2026-10-10 to 10-12 (E1–E5, two fields of view each): E1, E3 and
  E4 reproduced the lab's decoded spots byte for byte (E4 was confirmed by a resumed session on
  10-17); E2 (gene counts) and E5 (nuclei registration) never reached the model because the
  proxy was down. Phases A and B have not run.

## Order of work

1. Clean the repository. Done 2026-10-01 (tag `archive/before-cleanup-20261001`).
2. Contract format. v1.0 2026-10-07, v1.1 2026-10-08, v2.0 2026-10-26 (general across five
   pipelines; see the format section).
3. MCP tools: read contract, pre-run check, run, progress (done; revised after the
   2026-10-08 review); record experience (done 2026-10-08); results to do. Magenta loads two
   declarations, `tools/ist-processor/` (read only) and `tools/ist-processor-run/` (workspace
   and memory write).
4. Automatic generation with the orchestrator (revised after the 2026-10-08 review).
5. Evaluation protocol and repeated experiments.
6. One real run with a generated contract on 1–2 GBM FOVs (`module load matlab/2023a`). Done
   2026-10-09: the processor ran spot decoding on GBM010 Position001–002 with the o3 contract;
   the decoded spots match the lab's earlier outputs byte for byte (model cost $2.89).
7. More pipelines, to make the format general (decided 2026-10-26): coppafisher (ISS),
   easifish (EASI-FISH, Nextflow) and MERlin (MERFISH) beside Auto_starFinder and PIPEFISH;
   format 2.0 from all five; hold-outs Baysor and `in_situ_seq` to test it. Contracts and a
   benchmark across pipelines come before the memory experiment.

Builder and optimizer wait; they will reuse the same contract and tools.

## Known state

- The earlier runtime and example tools (`ist_inspect`, `ist_submit`, `ist_status`,
  `ist_collect`, `ist_compare`), the earlier contract format (`ist-analysis` skill) and their
  tests were removed on 2026-10-10; they are in Git tag `archive/before-restructure-20261010`.
  The building and optimizing agents are placeholders until they are redesigned on the
  contracts and tools.
- Format 2.0 contracts (2026-10-26): auto_starfinder, pipefish and coppafisher converted from
  1.1; easifish generated; Baysor and `in_situ_seq` generated as hold-outs, which the format
  was not designed on. Each passes the pre-run check on its known-good inputs, or blocks only
  for what those inputs really lack. MERlin waits for its data (Brain Image Library offline
  while it moves). The hold-outs showed that checks could not relate two parameters (`end >=
  start`); the `formula` kind was added for them on 2026-10-26, so the two are no longer
  untouched hold-outs.
- Memory off: a workspace holding `.ist/memory-off` starts the MCP server without memory.
  Magenta passes only a few variables to tool processes, so an experiment gives a run its own
  memory by mounting that folder over `memory/` in the run's sandbox (experiments/memory),
  which also hides it from the agent's own file tools when memory is off.
