# Design

Agreed with the user on 2026-10-01; revised after the design reviews of 2026-10-08 and 2026-11-02.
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
   folders.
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
| `entries/` | `file`, `kind` (`script`, `command`, `workflow`, `stage` for a step that an engine or another entry starts), optional `run` (the command that starts it on its own), `env` (setup lines before `run`), `reads` / `writes`, `reads_when`, `params`, `per`, `steps` (title and algorithm), `qc`, `log`, `resources`, `note` |
| `data/` | `meaning`, `location` (a `file` template; `managed` by an engine; an `object` in memory; a `workflow_input`), `format`, `layout`, `per`, `written_when`, `note` |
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
- `{given: flag | argument | variable | input, name}`: given when starting the run
  (command-line flags and arguments, environment variables, engine inputs); the agent supplies
  it as `values`.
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
parameter file (`{file, at}`), or a sentence, in which case the agent lists them.

**Checks** (in `issues/` with contract ids; in memory with native names): `allowed_values`,
`at_least`, `at_most`, `pattern` (a regular expression the value must match), and `formula`
for relations between parameters (`holds: "base_end >= base_start"`: names, numbers, strings,
lists, `x[i]`, arithmetic, comparisons, `in`, and/or/not, `len()`; a formula that needs a value nothing gives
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

Pruned on 2026-11-02 to what the seven contracts use (`format_usage.py`, rule 1): the entry
kinds notebook, function and manual, the given kind cell, `published` locations, repeats listed
by a file pattern or a command, the checks `at_most_one_set` and `equals_template`, and
`lower()` in formulas were removed. No contract used them; all seven validate unchanged.

Instances: `contracts/<pipeline id>/` for Auto_starFinder, MERlin, pipefish, coppafisher,
EASI-FISH, Baysor and in situ sequencing, each generated from scratch under the method frozen
at 813af53; the commit that installed each names the revision it describes. Memory:
`memory/<pipeline id>.yaml`, an `experience:` list written by `record_experience`.

## Using a contract (processor workflow)

Overview → pre-run check (fix settings until it passes) → run → progress (diagnose
failures from logs, adjust and rerun) → record experience. Tools know only the
seven kinds above; everything pipeline-specific comes from the contract's records and notes,
from the source, and from memory.

| Tool | Does |
|---|---|
| read contract | No id: overview (workflows, entries, parameter files, inputs and outputs, the configuration, restart and environment notes, issue list, record counts and, with memory on, one line per memory entry). With an id: that record, its known issues and, with memory on, run experience naming its native keys or file |
| pre-run check | For a planned run (workflow or entry, parameter files, given `values`): refuses unreadable parameter files; reads every value it can from its place, compares it with a given one and reports parameters nothing sets; types and choices for every entry that would run, launchers included; inputs present (workflow inputs read from the job file); outputs that would be overwritten; outputs that an earlier run of the workspace, its jobs still queued or running, writes too (a warning, also shown with the commands); outputs and logs outside the folders a run may write (`IST_WRITE_ROOTS`, by default the workspace), which block and cannot be forced; issue checks; then, with memory on, memory checks. Identical problems are reported once |
| run | Executes the declared `env` and `run` lines from the pipeline checkout, with every filled value quoted; scheduler submissions are recorded with their job ids, other commands start detached with logs in the run folder. Builds every command before creating the run folder; `submit=false` only shows them; a blocked check refuses unless a reason is given. An **ad hoc command** the contract does not describe runs the same way when the agent names the files it writes (they must lie in the allowed folders) and why it is needed; it gets a run record and is not checked against the contract |
| progress | Per entry: files it should write (expanded over `per`) present, missing or older than the run; for an ad hoc command, the files it named; job states of this run; log locations of entries with problems |
| record experience | After resolving a problem a run met (also one the contract mentions): one memory entry in native names (`when` keys, scripts or log text; cause with source lines; fix; optional `prevent` check). Refused without a started run or Slurm job of this workspace as evidence, with keys the contract does not know, with a `prevent` that does not translate into a pre-run check, or with memory off. The same id again counts one more sighting |

The evaluation's groups use only read contract, pre-run check and record experience; run and
progress serve everyday use (`ist processing`) and are not part of the evaluation.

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
tokens. A shell command still running after a few seconds moves to the background, and Magenta
tells the agent its result will wake it; so a session waits for such commands, and for the turns
their results start, up to its time limit; if the limit stopped any, the agent is woken at once
and told which, even after a DONE (pilot 7 lost two runs of 4 h each when these were stopped at the
end of the turn; a check on 2026-11-03 saw luna answer DONE while its command still ran). (A single session ends when the model ends its turn; a 15-minute wake-up was rejected as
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
Built and tested, not yet used on an installed contract; the evaluation keeps every contract at
its revision.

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

## Evaluation (draft for pre-registration, 2026-11-03)

Replaces the memory experiment agreed on 2026-10-09 (Auto_starFinder on GBM010–016, phases
0/A/B), after the pilots of 2026-10-30 to 11-03, the review of 2026-11-02 and the user's decisions
of 2026-11-03: three groups; the memory group has its memory switched on throughout, as the user
set it on 2026-10-28, and no memory is frozen; all three groups take the test requests. It is
frozen, with the numbers below, only with the user's agreement. Level 5 was defined with the user
the same day: one request across several runs set up differently.

Question: does run memory, the experience the processor records while running a pipeline and
backs with a real run, make later runs of that pipeline more reliable and cheaper without making
them less correct? Secondary: does the contract help on top of the pipeline's source?

**Groups**, three, as the user set them on 2026-10-28. As in Bio-Babel they differ only in tools
(`packages/iST/package.toml`, `scripts/magenta-paths.mts`); the pipeline's source is visible to all.
1. Source (condition `source`): basic tools (read, write, edit, bash, todo).
2. Contract (`off`): group 1 plus read contract and pre-run check, and a prompt paragraph on them.
3. Contract and memory (`learn`): group 2 with memory switched on. It has record experience and a
   paragraph on recording (a problem a run met and resolved, also one the contract mentions, in
   native names, with a Slurm job as evidence), and the contract tools show its memory (one line
   per entry in the overview, the entries that name a record when it is read, prevent checks in
   the pre-run check). It records in every request it runs, from an empty memory at the start of
   each replicate.

No session sees contracts or memory as files; their servers run outside the sandbox.

**Levels** (`experiments/benchmark/tasks/`). 1: questions answered from the source; 2: an ordinary
run; 3: resume, rerun or check a run from a seeded state; 4: one dataset with real quirks; 5: one
request on fields of several runs set up differently (data organization, codebook file, layout,
numbering), each run's results in a folder of its own and checked on its own. Each task names its origin
(a real run, or our own mistake), never names a contract, and is graded by rules: answer rules, or
output checks against reference runs, byte identity where the run is seeded and otherwise agreement
with the authors' or the lab's spots, with bounds from our own repeats (lowest r − 0.10, matched
shares 0.75 × the lowest). Publishable results use public data only: MERlin on CZ Biohub's Vizgen
MERFISH runs, and for Auto_starFinder, on levels 1–4 only, the public STATES demo (asf-L2-02 and
the resume L3-12) and a tile of STARmap PLUS, which it cannot decode (L4-07); tasks on the group's
GBM data go to an internal report. Every task used in pilots 1–8 is a development task: it may serve the comparison
on levels 1–4 or the learning sequence, never the test requests.

**Memory test** (primary), per pipeline and model. Each replicate (`schedule.py`, memory
`...-r{repeat}`) has its own memory, empty at its start, which group 3 carries through both parts.
The batches:
- MERlin (publication): the seven runs of the CZ Biohub deposit. They differ in tissue, data
  organization (liver's, or Cellbound's 24 bits over 8 rounds), codebook file, tiling (09-18 joins
  three regions), density, the two position files of Settings (only Tiles.txt is the authors'), and
  in which fields are asked for (numbers not from 0 must be renumbered). They share the cluster's
  problems: MERlin's `~/.merlinenv` for its jobs, exit 0 when steps fail, a read-only checkout.
  The Zhuang lab's raw sets are on the Brain Image Library, whose download server has been down
  since late October 2026 (still down on 2026-11-03; to be tried again in mid-November); if it
  returns before the freeze, one of its sets may join as a batch from another lab.
- Auto_starFinder (group report): GBM samples of plate04 (GBM010–016) and plate05 (GBM019–021,
  the samples of that plate with lab outputs), which differ in z depth (GBM010 and 011 have 46
  planes, the others 45), the best reference round, empty or moved fields and a configuration
  copied from the other plate (the lab's plate05 config keeps plate04's sample counts and job
  sections); the lab's earlier outputs are the reference, since our runs at 514ce35 reproduce them
  byte for byte (plate04; plate05 on GBM020, 2026-11-05), and our own runs where the lab has none
  (two reruns); tasks agreed with the user on 2026-11-04.

1. The learning sequence: 7 requests on some batches (MERlin: liver 021221 and 021621, kidney
   121021 and liver 09-18: merlin-L2-03, L2-04, L4-01 and L4-02, the resume L3-05, the area-3
   rerun L3-06 and, on other fields of three of these runs, the level-5 request L5-01;
   Auto_starFinder, on plate04: asf-L2-03 and L2-04 on GBM012 and 016, L4-01 (GBM011's 46 planes
   with a 45-plane sample's config) and L4-02 (a field of GBM014 almost outside the tissue), the
   resume L3-06 (GBM013), the rerun L3-07 (GBM015 registered to round 5, as the lab's JOB_115) and
   the level-5 request L5-01 on GBM010, 012 and 015). Group 3 learns while it runs, every replicate in this one
   order (ordinary runs, then data with quirks, then the resume and the rerun, then the request
   across batches, about as a user meets them; the user decided on 2026-11-03 not to run a
   reversed order). Groups 1 and 2 run the same requests once per repeat; they carry nothing between
   requests, so their order does not matter, and their runs also count for levels 2–5.
2. The test requests: at least 8 per pipeline on batches the learning sequence did not use (MERlin:
   10, on liver 021721 and kidney 111921, on fields no pilot used: ordinary runs on two pairs of
   fields of each, merlin-L4-03 to L4-06; a resume and an area-3 rerun on the first pair of each,
   L3-07 to L3-10; and two level-5 requests on further fields of both runs, L5-02 and L5-03;
   Auto_starFinder: 10 on GBM019–021, all starting from the lab's plate05 config: ordinary runs
   asf-L4-03 to L4-06 (an empty field, fields around the moved ones), the resumes L3-08 and L3-09,
   the reruns L3-10 (round 5) and L3-11 (intensity threshold 0.1), and the level-5 requests L5-02
   and L5-03 on all three samples), of the kinds the learning sequence had, fixed before it runs
   and never piloted. Group 3 goes on with its replicate's
   memory and goes on recording, as in use; groups 1 and 2 run them too. Each replicate takes the
   test requests in its own order (seeded), the three groups of a request back to back in random
   order, so they meet the same cluster load. This is the online setting of AWM, Evo-Memory and
   StreamBench, on held-out batches.

Each replicate's memory is published verbatim, as it was after the learning sequence and at the
end. A learn pilot per model checks that memory is recorded, shown and used: pilot 7 (2026-11-02/03,
on an earlier sequence that included 021721 and 111921) and pilot 8 (2026-11-03, luna, on this
learning sequence); for Auto_starFinder, pilot 9 (2026-11-05/06, sol and luna, on its learning
sequence): sol passed 7 of 7, luna 6 of 7, no job failed, and neither recorded an entry, since both
read past every quirk of plate04 before the first job. luna's failure came from the rerun request's
wording ("keep the results registered to round 1" read as the frame of the final results), reworded
in L3-07, L3-10 and L3-11 on 2026-11-06. So on Auto_starFinder group 3 is expected not to differ
from group 2, the contract already covering these batches; the user kept the design (2026-11-06),
and this expectation is stated before the formal runs. MERlin's level-5 learning request L5-01,
which no session had run, was run in pilot 10 (2026-11-06, sol and luna, learn): both passed in
24 minutes ($5.48 and $0.17), and neither recorded an entry.

**Measures** per run (`run_task.py`, `grade.py`): success (every check passed) and score; failed
submissions and failed jobs (Slurm's state, or a job log that ends in a traceback or a failed
Snakemake run, since MERlin exits 0 when its steps fail); CPU hours of failed jobs; CPU hours (its
jobs plus the sessions' own CPU); model cost and tokens; wake-ups; wall time; memory shown (an
entry a contract tool returned) and hit (returned on a record read or in a pre-run check), both
counting only entries the memory had when the run started; entries recorded. Whether a session
acted on an entry is read in its trace.

**Analysis** (`analyze.py`), per pipeline and model; tasks are the unit, each task's repeats
averaged. MERlin's is the publishable result; Auto_starFinder's goes to the group report.
- Primary: success on the test requests, group 3 minus group 2, the mean paired difference with a
  95% bootstrap interval (tasks resampled) and an exact sign-flip permutation p, Holm-adjusted
  across the two models; α 0.05.
- Secondary, read only if success is not worse by more than 10 points: CPU hours of failed jobs
  (difference) and model cost (ratio of geometric means), each with its interval.
- Contract (secondary study): group 2 minus group 1, analysed the same way on the test requests
  and, separately, on levels 1–4.
- Reported, not tested: the first request of the learning sequence, where group 3's memory is still
  empty, so that group 3 minus group 2 there is what the recording tool and its prompt do on their
  own; the learning curves along the sequence; pass^k (tasks passed in every repeat); harm (tasks
  group 3 failed and group 2 passed in most repeats, memory checks that blocked a working setting,
  entries that taught a wrong fix); failures no run could reveal (a wrong result with no error,
  such as the wrong position file), counted apart; memory shown and hit; tokens, wall time and
  wake-ups.

**Fixed before the formal runs:** the commit of tools, prompts and harness; task files,
references and bounds with their hashes; the models (`gpt-5.6-sol`, `gpt-5.6-luna`; the id each
run used is recorded); limits (1800 s per session, 200 tool calls, the hours per run); repeats
(luna 5, sol 3; each repeat is one replicate of group 3's memory); the order seed; the budget. A
run that got no model reply or met a cluster fault is rerun up to twice, every attempt kept;
failures the agent causes count. No repeats are added after results are seen; a harness bug found
during the runs means rerunning every group on the tasks it touched.

Estimate for MERlin, at pilot 7's model cost per run (sol $3.0, luna $0.2) and 2.5 times that for a
level-5 request: 17 requests × 3 groups × repeats, 153 sol and 255 luna runs: about $650, $780 with a
fifth more for reruns. Auto_starFinder, at pilot 9's cost per run (sol $2.40, luna $0.13; a level-5
request $4.01 and $0.25), the same 153 sol and 255 luna runs: about $450, $540 with reruns, and
about 24,000 CPU hours (60 per run).

**Isolation.** A fresh workspace per run. The sandbox shows the workspace, the shared read-only
inputs, the pipeline checkout and the iST installation; it hides the repository's history,
`experiments/`, `docs/`, `tests/`, contracts, memory, other runs and the lab's results. `squeue`,
`sacct` and `scancel` show a session only its workspace's jobs (`scripts/workspace-slurm`), and
every `sbatch` is recorded (`scripts/sbatch-record`), also when called by full path, and
the run's own record lies beside the workspace. Every request ends by asking for a reply that
begins with DONE once everything is done. Runs of a chain run one at a time. A seeded task runs at
the path its state was made at (runs/seeded-<task id>), so a run waits until that path is free
when another chain holds it. Once graded, an Auto_starFinder run loses its registered images (about
95% of its 21–69 GB); its spots, logs, configs and traces stay (the user, 2026-11-06). A run starts
only once the model's proxy (an SSH forward) answers, waiting up to 12 h, so that an outage does not
turn a chain's runs into runs without a model.

**Threats to validity**, reported with the results: the models may have seen MERlin's public
code; the harness was tuned on the development tasks, and pilot 7 saw two of the test requests'
MERlin runs (on other fields, with a memory that was discarded); group 3 differs from group 2 by
the recording tool and its prompt as well as by what its memory holds (the first-request comparison
above measures the former); the learning sequence was run in one order only, so what group 3
learned may depend on it; the publishable memory evidence rests on one deposit, the batches of
one lab; our MERlin runs match 28–83% of the authors' spots (they used Vizgen's MERlin), so success
there is agreement within bounds, not identity. Out of scope: a fourth group that runs a whole
sequence in one long session (D), a plain-notes memory (the contribution is memory backed by runs
and turned into checks, not a memory store), and a frozen-memory comparison (the user chose on
2026-11-03 to keep memory switched on, as in use).

## Order of work

1. Clean the repository. Done 2026-10-01 (tag `archive/before-cleanup-20261001`).
2. Contract format: v1.0 2026-10-07, v1.1 2026-10-08, v2.0 2026-10-26 (general across five
   pipelines), pruned 2026-11-02.
3. MCP tools: read contract, pre-run check, run, progress, record experience. Magenta loads two
   declarations, `tools/ist-processor/` (read only) and `tools/ist-processor-run/` (workspace and
   memory write).
4. Automatic generation with the orchestrator; seven contracts generated from scratch under the
   method frozen at 813af53 (2026-10-29/30). Phase one closed on 2026-10-28.
5. One real run with a generated contract (2026-10-09): spot decoding on GBM010
   Position001–002 matched the lab's outputs byte for byte ($2.89).
6. Benchmark harness and pilots 1–6 (2026-10-30 to 11-01); review and fixes 2026-11-02; learn
   pilot 7 (2026-11-02/03) and its harness fixes; MERlin's learning sequence and test requests with
   their references (2026-11-03); learn pilot 8 (2026-11-03); the level-5 requests L5-01 to L5-03
   with their references (2026-11-04); Auto_starFinder's learning sequence and test requests on
   GBM plate04/plate05 and its two public tasks (2026-11-04/05); its learn pilot 9 (2026-11-05/06)
   and the rewording of its rerun requests (2026-11-06); pilot 10 on MERlin's L5-01, and the scheduler
   commands recorded and filtered also by full path (2026-11-06).
7. Next: the freeze of this design; the formal runs.

Builder and optimizer are future work; they will reuse the same contracts and tools.

## Known state

- `memory/` holds no entries; the pilots' memories are in `.local/experiments/memory/p7-learn-*`
  and `p8-learn-*`.
- Removed, kept in Git tags: the earlier runtime, example tools and contract format
  (`archive/before-restructure-20261010`); the format-1.1 converter, the building and optimizing
  placeholders and the GBM exploration tasks of 2026-10-10 (`archive/before-review-cleanup-20261102`).
- Memory off: a workspace holding `.ist/memory-off` starts the MCP server without memory; the
  sandbox hides `memory/` in every group. `freeze.py` makes a read-only copy of a memory; since
  2026-11-03 the evaluation keeps memory switched on and uses it only to keep each replicate's
  memory as it was after the learning sequence.
