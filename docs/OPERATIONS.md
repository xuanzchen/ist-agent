# Operations

Use Slurm for Python, tests, installation and numerical work on this cluster.

## Setup

- Copy [the site template](../config/site/agent.example.json) to `.local/agent-site.json` and
  bind the model, egress and Slurm partition (`IST_AGENT_SITE_FILE` overrides the location).
- Magenta loads from `.local/references/Magenta` or `MAGENTA_REPO_ROOT` (tested revision
  `e00f693d409042ff807f1b4c3f8858ef4d21e9ad`). Put Node on PATH, or `.local/envs/magenta` is used.
- The MCP server (`packages/iST/mcp/run.sh`) needs Python with `mcp` 1.30 and PyYAML: it takes
  `IST_MCP_PYTHON`, else `.local/envs/mcp` in this checkout, else `~/.magenta/ist/env`, else
  `python3`. Where an installed package finds contracts and memory: `~/.magenta/ist/` (see the
  design). Other environments: [environments](../environments/README.md).
- [Reference repositories](../config/external-repositories.tsv) are separate checkouts under
  `.local/references/`; restore pins with `bash scripts/restore-references.sh .local references/Magenta`.
- Compute nodes reach the model through `.local/network/with-egress.sh` (site `agent.egress_*`
  or `IST_EGRESS_HOST/PORT`). `bwrap` is missing on some nodes; sandboxes use
  `/gpfs/share/home/2300012257/codex/tools/bwrap/bwrap`. So is `socat` (a2n16c1, a3n06c1, a6n18c1
  on 2026-11-04); the contract tools' relay then uses `.local/tools/socat`, a copy of the system one.

The site template uses `openai-codex`, `gpt-5.6-sol`, thinking `high` and a 272,000-token window;
`IST_MODEL_PROVIDER/ID`, `IST_THINKING_LEVEL` and `IST_CONTEXT_WINDOW` override them. The Codex
login stays outside the repository (`IST_CODEX_AUTH_FILE`).

## Processing a dataset

Put `scripts/ist` on PATH and enter a workspace (its `.ist/` holds sessions and runs):

```bash
ist processing "the request: pipeline, data, what to produce"   # one turn
ist processing                                                   # open the session interactively
```

`ist` allocates Slurm resources when needed; each role keeps its own resumable session. The
processor reads the pipeline's contract from `contracts/`, checks a planned run, starts it, and
follows it. A turn ends once jobs run, so a long run is followed by
`scripts/supervise.py WORKSPACE --request FILE` inside a Slurm job: it resumes the session when
one of the run's jobs leaves the queue and stops when the reply begins with DONE. Started again on
the same workspace, it continues the session and has the agent check its runs first. Runs may write
only inside the workspace (`IST_WRITE_ROOTS` widens that). A workspace holding
`.ist/memory-off` runs without memory.

## Contracts

- **Generate** with `packages/iST/generation/orchestrate_contract.py TASK.yaml` (the task fields
  are in its docstring), inside a Slurm job with egress, the source checkout mounted read-only.
  Its sessions run in the `generating` role.
- **Install** with `install_contract.py WORKDIR`: it copies the contract into `contracts/` and
  commits it (refused for a run that did not end clean unless `--accept "reason"`); push yourself.
- **Evaluate** with `evaluate_contract.py SUITE.yaml CONTRACT_DIR OUT_DIR` (fixed cases, known
  issues, comparison with real outputs, an independent Codex audit).
- **Update**: `check_updates.py` compares every contract with its upstream repository every 30
  days (`.local/updates/monthly.sh`, reports in `.local/updates/`); an update runs the
  orchestrator with `update_from`.

## Development and data

Tests are flat files in `tests/`; run them within Slurm with `.local/envs/mcp`:

```bash
srun -p C64M256G -c 2 --mem=4G --time=00:10:00 .local/envs/mcp/bin/python -m unittest discover -s tests
ist processing --check /path/to/requests.json     # model-free check of the role's skills and tools
```

`.local/` (not in Git) holds the site settings (`agent-site.json`), `envs/`, `references/`,
`network/` and `tools/`, and the work: `generation/` (`runs/orch-*` of contract generation,
`evaluations/` with the suites and outputs, `launchers/`), `processing/` (real runs, such as
`real-gbm010`), `updates/` (update reports and `monthly.sh`) and `experiments/` (the memory
experiment's shared inputs, starting config, runs and memories). Real Auto_starFinder inputs and
the lab's earlier outputs are under `/dfs/share/zenghuLab/2401111558/01_project/08_projGBM/01_Data/`
(read-only to us); MATLAB is `module load matlab/2023a`. Example datasets stay in `data/` (not in
Git).
