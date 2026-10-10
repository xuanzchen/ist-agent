# iST Agent

Agents for imaging-based spatial transcriptomics upstream processing (STARmap, STATES, MERFISH),
running on Magenta.

| Agent | Responsibility | State |
|---|---|---|
| **Processor** | Run a native pipeline on the user's data, follow it, recover failures, deliver checked results, and record what the run taught | in use |
| **Builder** | Integrate native methods and establish a validated baseline | to be redesigned |
| **Optimizer** | Diagnose a measured problem and evaluate changes against the baseline | to be redesigned |

Each pipeline has a **contract** generated from its source code; a standard MCP server provides the
tools that read it; **memory** holds what running the pipeline taught. See [DESIGN.md](docs/DESIGN.md).

```text
contracts/            one folder per pipeline (format 1.1), read by the tools
memory/               run experience, one file per pipeline, written by the processor
packages/iST/         the iST Harness Package (magenta --harness-package iST:processing)
  system-prompt/       the processing agent's instructions (profile `processing`)
  skills/             its workflow skill, ist-process-dataset
  agents/             placeholder instructions of the building, optimizing and generating roles
  mcp/                the MCP server: read_contract, check_run, start_run, run_progress, record_experience
  tools/              Magenta's declarations of that server (read tools; run and memory tools)
  generation/         generating, evaluating, updating and installing contracts
scripts/              ist (enter a workspace), supervise.py (follow long runs), Magenta assembly
experiments/memory/   the memory on/off experiment
tests/                tests of the above
config/ environments/ site, sandbox and repository settings; environment recipes
docs/ evidence/       design, operations, scientific background, reproducible evidence
```

```bash
cd my-workspace
ist processing "Run Auto_starFinder on sample GBM012, fields of view 1-2, up to decoded spots ..."
python scripts/supervise.py my-workspace --request request.txt     # inside Slurm, for long runs
```

[Design](docs/DESIGN.md) · [Operations](docs/OPERATIONS.md) · [Scientific knowledge](docs/KNOWLEDGE.md) ·
[Evidence](evidence/README.md)
