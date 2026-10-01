# iST Agent

Agents for imaging-based spatial transcriptomics upstream processing (STARmap,
STATES, MERFISH), running on Magenta.

| Agent | Responsibility |
|---|---|
| **Builder** | Reuse native methods, write missing integration and establish a validated baseline |
| **Optimizer** | Diagnose a measured problem and evaluate justified changes against that baseline |
| **Processor** | Run a selected fixed pipeline, monitor QC and deliver verified results |

Current work is the processor: each pipeline gets a contract generated from its
source, a standard MCP server provides the tools that use it, and memory records
what was learned. See [DESIGN.md](docs/DESIGN.md).

After [setup](docs/OPERATIONS.md), enter a workspace:

```bash
ist building "Inspect these images and build a pipeline"
ist optimizing "Review this pipeline and diagnose its registration errors"
ist processing                  # open/resume this role's session
ist status
ist report
```

Implemented today: role loading; bounded PIPEFISH MERFISH and PyStar STARmap PLUS
examples with optional ClusterMap, QC, diagnostics and reports. These examples do
not establish general assay or biological validation.

[Design](docs/DESIGN.md) · [Operations](docs/OPERATIONS.md) ·
[Scientific knowledge](docs/KNOWLEDGE.md) · [Evidence](evidence/README.md)
