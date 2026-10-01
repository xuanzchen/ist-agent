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

- **Contract**: only what the source itself declares. One YAML file next to the
  native repository, in five parts: identity (name, assay, source revision); how to
  run (entry, config file, step order, how a step becomes Slurm jobs); parameters;
  files (every input, intermediate and output: path pattern, format, columns/axes,
  per FOV or not); steps (algorithm, files read and written, parameters, QC output).
  Every field must be used by a tool or by an agent decision; otherwise remove it.
  Prose fields have length limits. Starting point: `drafts/contract.schema.json`
  and `drafts/instances/`.
- **Memory**: what was learned beyond the source's declaration — pitfalls found by
  reading code, failures and fixes from runs, problems shared by several pipelines.
  Each entry is attached to a contract name (a step, parameter or file). Entries that
  can be checked automatically are written as check rules. Example: the source declares
  `gd_spotfinding_method` in {max3d, log3d, SpotFlow} (contract); log3d passes an
  undefined parameter and always fails (memory).
- **Tools**: a standard MCP server, loadable by Magenta (`runtime = "mcp"`), Claude
  Code and Codex. Code does what code does better; the agent does what needs judgement.

## Using a contract (processor workflow)

Overview → pre-run check (fix config until it passes) → submit → progress
(diagnose failures from logs, adjust and resubmit) → results → record experience.

| Tool | Does | Contract part used |
|---|---|---|
| read contract | No argument: one-page overview (step order, required inputs, final outputs, key parameters). With a name: that step/parameter/file, plus attached memory | all |
| pre-run check | Config values, input files (names, counts, z-depth), then memory check rules; returns problems and fixes | parameters, files |
| submit | Runs the declared entry; records job IDs, config snapshot, code revision, FOV list | how to run |
| progress | Per step and FOV, which expected output files exist; Slurm state; log location of failures | files, step order |
| results | Output columns, coordinates and counts against the contract; QC values | files, steps |
| record experience | The agent writes a memory entry attached to a contract name | names |

Tool responses stay short; large content is returned as file paths.
Memory enters only through "read contract" and "pre-run check". With memory off,
both return the contract alone, and the agent must not be able to read memory files
by other means.

## Generating a contract

Write → check → fix, like a coding agent with tests. Code checks structure, real
data checks content. A reviewing model is not the judge.

1. Code scans the repository: files, languages, candidate entries, config files.
2. The agent writes in a fixed order; later parts may only use names defined earlier:
   how to run and step list → files → parameters (code lists the config keys first)
   → each step. Large pipelines are written in step groups, each in a fresh session
   that receives only the files, parameters and relevant source.
3. Checks return a list of errors to the agent, which fixes only those:
   - structure: schema and length limits; every referenced name exists; every
     intermediate file has a writer and a reader; every config key is covered;
   - reality: input patterns match the real data directory; predicted outputs match
     an earlier real output directory of the same code revision; the pre-run check
     can read the shipped config; where possible, a one-FOV trial run.
4. After all checks pass, a separate pass looks for pitfalls and writes memory only.

Stop when all checks pass, or when the round/token budget runs out; then list the
unresolved problems for the user.

Quality: compared with a human-checked contract, how many steps, files and
parameters were found and how many are wrong; and, more importantly, whether the
processor completes the same tasks with the generated contract as with the human one.

## Order of work

1. Clean the repository. Done 2026-10-01; earlier state is in Git tag
   `archive/before-cleanup-20261001`.
2. Fix the contract format (start from the v4 draft, remove unused fields); the user
   checks the Auto_starFinder contract for stages gr → lr_subtile → ls → grd → egc.
3. MCP tools for Slurm-script pipelines like Auto_starFinder. First a minimal server
   with "read contract" only, called once from Magenta and once from Claude Code,
   confirming Slurm access from inside the tool. The prototypes in `drafts/processor/`
   become "pre-run check", "submit" and "progress".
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
- The v4 Auto_starFinder draft has one known error, noted in its header.
