# iST Agent

Three specialist agents on Magenta for developing and operating imaging-based
spatial transcriptomics pipelines, initially for STARmap, STATES and MERFISH.

Current work: [handoff to Claude, 2026-09-21](docs/HANDOFF.md). The published v3
annotation needs semantic fixes; the proposed schema redesign is not approved.

| Agent | Responsibility |
|---|---|
| **Building** | Reuse native methods, write missing integration and establish a validated baseline |
| **Optimizing** | Diagnose a measured problem and evaluate justified changes against that baseline |
| **Processing** | Continue a selected fixed pipeline, monitor QC and deliver verified results |

Each agent has its own instructions, skills and resumable session. Magenta supplies
the model loop and development tools; iST shares scientific tools, numerical code,
Slurm execution and recovery. Processing can edit run-local configuration/launch
code and inspect native tasks/resources; scientific tuning belongs in optimizing.

A pipeline deliverable keeps its native repository layout and entry points, with
`pipeline.yaml` describing science/provenance and `execution.yaml` describing native
configuration, entry points and scheduling. No mandatory `run.py` or MCP server.
V3 contracts can index `contracts/*.yaml` modules. Separate module authors/reviewers
describe science and native bindings; the overview connects their workflows.
Inventory reads Python/notebooks and other source as text, without a required
configuration format or scheduler. Task budgets, targeted repair and guarded bundle
publication support interruption/resume. Successful tasks retain native code and
the contract bundle; `--keep-trace` also retains their intermediate records.

After [setup](docs/OPERATIONS.md), enter a workspace:

```bash
ist building "Inspect these images and build a pipeline"
ist optimizing "Review this pipeline and diagnose its registration errors"
ist processing                  # open/resume this role's session
ist processing annotate ./Auto_starFinder  # source -> checked contract, no scientific execution
ist processing annotate-suite pipelines.json  # sequential tests, retained traces and summary
ist status
ist report
```

Implemented: role loading and tool boundaries; native contract inspection; bounded
PIPEFISH MERFISH and PyStar STARmap PLUS analysis with optional ClusterMap, QC,
diagnostics and reports. Processing can advance a frozen MERFISH example release
and publish existing example results. Auto_starFinder contract inspection is
supported; its complete Slurm graph execution/monitoring is still to be integrated.
These examples do not establish general assay or biological validation.

Local workspaces: `.local/workspaces/`; current check logs: `.local/checks/`.
See [workspace layout](docs/OPERATIONS.md#development-and-data).

[Design](docs/PLAN.md) · [Operations](docs/OPERATIONS.md) ·
[Scientific knowledge](docs/KNOWLEDGE.md) · [Validation evidence](evidence/README.md)
