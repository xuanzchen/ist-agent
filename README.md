# iST Agent

Agents for imaging-based spatial transcriptomics upstream processing (STARmap, STATES, MERFISH),
running on Magenta.

| Agent | Responsibility | State |
|---|---|---|
| **Processor** | Run a native pipeline on the user's data, follow it, recover failures, deliver checked results, and record what the run taught | in use; the thesis |
| **Builder** | Integrate native methods and establish a validated baseline | future work |
| **Optimizer** | Diagnose a measured problem and evaluate changes against the baseline | future work |

Each pipeline has a **contract** generated from its source code; a standard MCP server provides the
tools that read it; **memory** holds what running the pipeline taught. See [DESIGN.md](docs/DESIGN.md).

```text
contracts/            one folder per pipeline (format 2.0), read by the tools
memory/               run experience, one file per pipeline, written by the processor
packages/iST/         the iST Harness Package (magenta --harness-package iST:processing)
  system-prompt*/      the processing agent's instructions, per profile (everyday use and the benchmark's groups)
  skills/             its workflow skills: process-dataset (everyday) and process-dataset-source (all groups)
  agents/             instructions of the generating role
  mcp/                the MCP server: read_contract, check_run, record_experience; start_run,
                      run_command and run_progress for everyday use
  tools/              Magenta's declarations of that server (read tools; run and memory tools)
  generation/         generating, evaluating, updating and installing contracts
scripts/              ist (enter a workspace), supervise.py (follow long runs), sbatch-record and
                      workspace-slurm (job record and job view of a benchmark run), Magenta assembly
experiments/benchmark/  benchmark tasks and their grader
experiments/memory/   the runner, scheduler and analysis of the benchmark and memory test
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
