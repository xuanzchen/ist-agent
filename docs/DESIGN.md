# Design

Agreed with the user on 2026-10-01. This is the only design document; change it
only with the user's agreement.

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
    ├── read ──▶ memory: what was learned by using it; can be switched off as a whole
    │
    ▼ executes
native pipeline code + Slurm + data (native repository unchanged)
```

- **Contract**: everything learned by reading the source, in one pipeline-independent
  format (see "Contract format"), including known issues found while reading. Example:
  `gd_spotfinding_method` in {max3d, log3d, SpotFlow} is a parameter record; "log3d passes
  an undefined parameter and always fails" is a known issue with a check rule.
- **Memory**: only what was learned after running — a problem seen, its root cause, the
  fix and a check that prevents it next time, with evidence. Entries name native things
  (config keys, script paths, error text), never contract ids, so regenerating a contract
  does not orphan them. Decided 2026-10-07; run-found issues will later feed the optimizer.
- **Tools**: a standard MCP server, loadable by Magenta (`runtime = "mcp"`), Claude
  Code and Codex. Code does what code does better; the agent does what needs judgement.

## Contract format

Like a Bio-Babel package contract, it fixes kinds of records, not what a pipeline must
contain. Bio-Babel describes API functions; our unit is the **entry**: whatever the
pipeline is run through — a script, a command, a notebook, a workflow file or a function.
A config file and a scheduler are not part of the format: a config file is data that an
entry reads and a place where parameters are set; a scheduler is part of how an entry runs.

Format version 1, frozen 2026-10-07; `packages/iST/mcp/validate.py` enforces it and any
change needs the user's agreement. One folder per pipeline revision, one subfolder per
kind, one file per record, each with an `id` equal to its file name; records refer to
each other as `<kind>/<id>`.

| Kind | Each record states |
|---|---|
| `pipeline.yaml` (one) | name, purpose, assay, source revision, environment requirements, starting workflow; optionally what work repeats over (`repeats`, each `listed_by` a command, a `range` or text) and reusable path roots (`paths`) |
| `entries/` | `file`, `kind`, `run` (the native command or call), `reads` / `writes` (data), `reads_when` (conditions for some reads), `params`, `per` (repeat), `steps` (scientific steps inside: title + algorithm), `qc` |
| `data/` | `meaning`, `location` (a file path pattern, an in-memory object, a workflow input, or a location managed by a workflow engine), `format`, `layout`, `per`, `written_when`; for a parameter file, `sections` (which INI sections are separate runs) |
| `params/` | `meaning`, `type`, `default`, `choices`, `unit`, `set_in` (config key, command-line flag, variable, notebook cell, function argument, workflow input, derived by a rule, or `computed_by` an entry while it runs) |
| `workflows/` | `goal`, `launch` (entries that run the whole workflow at once, if any), `steps` (entries in order, each with an optional `when`) |
| `rules/` | a constraint the source declares across several records, with `applies_to`; a value table has `key`, `columns`, `rows`, and its columns can be `derived` parameters |
| `issues/` | a problem found while reading: `about` (records), `severity`, `source`, `what`, `consequence`, `remedy`, optional executable `check` |

Principles:

1. Only what the source shows; a kind or field the pipeline does not have stays absent.
   Problems are `issues/`, not edits to the records they concern.
2. Describe the pipeline by its entries, because entries are what the processor runs;
   the steps inside an entry are for understanding results and failures.
3. Each fact once; records refer to each other by id. Workflow inputs and outputs, and
   which entries use a parameter, are derived from these references, not written.
4. Every record must be traceable to source while it is generated; the trace is not
   stored in the contract.
5. Prose has length limits. Every field must be used by a tool or an agent decision.

Instances: `drafts/contracts/auto-starfinder/` (Slurm shell stages driven by a
generated controller) and `drafts/contracts/pipefish/` (a CWL workflow). Memory:
`drafts/memory/<pipeline>.yaml` (`experience:` list; format in the file header; empty
until real runs).

## Using a contract (processor workflow)

Overview → pre-run check (fix settings until it passes) → run → progress
(diagnose failures from logs, adjust and rerun) → results → record experience.
Tools know only the seven kinds above; everything pipeline-specific comes from the
contract and memory.

| Tool | Does |
|---|---|
| read contract | No argument: the overview and workflow list. With an id: that record, its known issues and, with memory on, the run experience naming its native keys or file |
| pre-run check | For a planned run (a workflow or entry, parameter values, input data): values against `type` / `choices`; required input data present and in the declared form; every entry's `reads` available or written by an earlier entry; declared rules; the known issues' checks; then, with memory on, memory checks. Returns problems and fixes |
| run | Executes the entry's declared `run` unchanged and records entry, parameter values, code revision and inputs. Whether it runs directly or through the cluster scheduler is site configuration, not contract |
| progress | Lists the outputs each started entry should write (expanded over `per`), compares with what exists, adds job state and log locations |
| results | Checks outputs against their declared `format` / `layout`; reads the entry's declared `qc` outputs |
| record experience | After resolving a run problem, the agent writes a memory entry naming native keys or files (not yet built) |

Conditions (`when`, `reads_when`, `written_when`) are a parameter, `param == value` or
`param != value`, joined by `and`; anything else is reported as not evaluable. Check kinds
are listed in `packages/iST/mcp/checks.py`. Pipeline-specific checks, such as "one
sample per Auto_starFinder config", are known-issue or memory
check rules, not tool logic.

Tool responses stay short; large content is returned as file paths.
Memory enters only through "read contract" and "pre-run check". With memory off,
both return the contract alone, and the agent must not be able to read memory files
by other means.

## Generating a contract

Write → check → fix, like a coding agent with tests. Code checks structure, real
data checks content. A reviewing model is not the judge.

1. Code scans the repository: files, languages, candidate entries, files that set
   parameters (config files, workflow input definitions, notebooks).
2. The agent writes in a fixed order; later records may only use ids defined earlier:
   `pipeline.yaml` and the list of entries → `data` → `params` (code first lists the
   parameter names it can read from standard formats) → each entry in full →
   `workflows` and `rules`. Large pipelines are written in groups of entries, each in a
   fresh session that receives only the data, parameters and relevant source.
3. Checks return a list of errors to the agent, which fixes only those:
   - structure: allowed fields and length limits; every referenced id exists; every
     intermediate data record has a writer and a reader; every parameter the scan found
     is covered;
   - reality: input locations match the real data; predicted outputs match an earlier
     real output directory of the same code revision; the pre-run check can read the
     shipped parameter files; where possible, a trial run on the smallest unit of work.
4. After all checks pass, a separate pass writes `issues/` for problems found while reading.

Stop when all checks pass, or when the round/token budget runs out; then list the
unresolved problems for the user.

Quality: compared with a human-checked contract, how many entries, data and
parameters were found and how many are wrong; and, more importantly, whether the
processor completes the same tasks with the generated contract as with the human one.

## Order of work

1. Clean the repository. Done 2026-10-01; earlier state is in Git tag
   `archive/before-cleanup-20261001`.
2. Contract format: done 2026-10-02 (above). The user checks the Auto_starFinder
   contract for stages gr → lr_subtile → ls → grd → egc.
3. MCP tools. The server is `packages/iST/mcp/` (`server.py`, `contract.py`,
   `checks.py`, `runs.py`; start with `mcp/run.sh`, `--with-memory` turns memory on).
   Magenta loads two declarations: `tools/ist-processor/` (read only: `ist_read_contract`,
   `ist_check_run`, `ist_run_progress`) and `tools/ist-processor-run/` (`ist_start_run`,
   workspace write). Done 2026-10-06: tested with a standard MCP client, Magenta and
   Claude Code; checks on the real GBM010 config and data; a real Slurm submission of a
   synthetic pipeline; `tests/test_mcp_tools.py`. Magenta starts a new server process per
   call, so each run keeps `.ist/runs/<run_id>/run.json`. `start_run` only shows the
   commands unless `submit=true`. Not yet: "results" and "record experience"; running a
   single entry needs complete `run` lines (Auto_starFinder's are abbreviated); Magenta
   always loads memory, so the memory-off condition still needs a switch there.
4. One real run with the human contract on 1–2 GBM FOVs (`module load matlab/2023a`).
5. Automatic generation, examined against step 2's contract and real outputs.
6. STATES_analysis (same lineage: does memory transfer?), then PIPEFISH (different
   execution style); accumulate run memory; memory on/off experiments.

Builder and optimizer wait; they will reuse the same contract and tools.

## Known state

- Existing tools `ist_inspect`, `ist_submit`, `ist_status`, `ist_collect`, `ist_compare`
  are Magenta-internal and serve the bounded PIPEFISH/PyStar/ClusterMap examples. They,
  the old contract readers (`runtime/ist_runtime/pipeline.py`, `bundle.py`) and the
  old schemas stay until the MCP tools replace them.
- The Auto_starFinder contract was generated (run gen-r5) and corrected after a source audit on
  2026-10-07; the audit found it more accurate than the earlier hand-written one (kept in Git). The
  PIPEFISH contract has not been audited.
