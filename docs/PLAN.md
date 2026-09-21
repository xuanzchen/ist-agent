# Product design

Three independently selected Magenta agents share a host and scientific runtime.
Finish the usable STARmap/STATES/MERFISH product before memory research.
Keep new role implementations local; extract common code when another role uses it.

```text
packages/iST/
├── package.toml                   # Shared Magenta package registration
├── agents/
│   ├── building/
│   │   ├── AGENT.md               # Role and boundaries
│   │   └── skills/build-pipeline/
│   ├── optimizing/
│   │   ├── AGENT.md
│   │   └── skills/optimize-pipeline/
│   └── processing/
│       ├── AGENT.md
│       ├── annotation.mts         # Magenta bridge; task state belongs to the skill helper
│       ├── annotation-prompts.mts # Initial, repair and source-review prompts
│       └── skills/process-dataset/
├── skills/ist-analysis/           # Shared assay/QC knowledge and contract format
├── tools/                        # Five shared HCP interfaces
├── methods/                      # Native method contracts
└── runtime/ist_runtime/          # Computation, validation, jobs and results
scripts/
├── ist                           # Role selection and workspace entry
├── magenta-paths.mts              # Shared role/resource loading
├── run-agent-session.mts          # Native Magenta session
└── run-local-magenta.mts          # Same resource assembly, without model calls
```

This structure is implemented. Each role loads its own instructions/skill plus
shared knowledge and host orchestration guidance. All roles can use Magenta's
read/write/edit/bash, Todo and scientific tools. Sessions remain separate by role,
while a workspace lock prevents concurrent mutations. There is no supervisor or
separate Python engine per agent.

Skills guide scientific reasoning. Shared code checks inputs, coordinates, output
integrity, run identity, budgets and recovery. Structured observations and artifact
references feed agent decisions, scoped modifications and verification; human reports
are optional exports. The retained example controller
still combines development and processing internally; the processing tool boundary
allows only advancing an existing frozen release or publishing a report.

## Pipeline deliverable

Keep the native repository, including its original subdirectories and entry points.
Add `pipeline.yaml` describing algorithms and local parameters per step, named native
workflows and file flow, environment, source revision, authorship and validation history.
Add `execution.yaml` for native config/argument bindings, entry points, job mapping
and lifecycle. Preserve original configuration, notebooks and controllers.
See the [contract format](../packages/iST/skills/ist-analysis/iST/pipeline-contract.md).
Human origin, publication and optimizer changes are independent facts.

The [v3 annotator](PROCESSING.md#general-source-annotation-v3) keeps these
entry files and allows referenced `contracts/*.yaml` modules for larger pipelines.
Module names follow the inspected pipeline; no fixed algorithm categories, config
format, task registry or scheduler is required. Sequential module sessions,
independent reviews, selective contract reads and resumable publication are implemented.

Building completes new or existing pipelines and establishes a baseline. Optimizing
compares changes against that baseline. Processing configures complete flows for
samples and follows their declared calibration policy; it may add a thin launcher.
Reusable adapters and new orchestration belong in building. Measurement changes
create an optimizing copy with fixed criteria and separate validation data.
Pipelines are shared user artifacts. Unfinished annotation state stays hidden in
the workspace; successful tasks keep the indexed bundle and prune intermediate traces.

## Next implementation

Resolve the cost, semantic acceptance and schema-design concerns documented in the
[2026-09-21 handoff](HANDOFF.md) before another large annotation experiment.
The user rejected the latest proposed output/schema simplification as unclear and
insufficiently generic; no replacement schema has been implemented or approved.
Use the published artifacts and source-backed audits to establish a clearer generic
design, then validate it on bounded cases across repository styles. Static checks
do not certify scientific semantics. Auto_starFinder is one test case, not the
definition of the annotator.

Then continue native preparation, execution/recovery, QC and verified delivery as
described in [the processing design memory](PROCESSING.md). Existing pipelines need
no builder-produced release.json. Auto_starFinder remains the first real processing
case; that execution priority does not impose its conventions on source annotation.

Keep additions tied to this usable path: no empty modules or mandatory wrapper.
See [operations](OPERATIONS.md), [scientific limits](KNOWLEDGE.md) and the
[Auto_starFinder source review](../evidence/references/auto-starfinder-54a2da3.md).
