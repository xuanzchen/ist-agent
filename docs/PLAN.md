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
and lifecycle. Preserve the original INI, notebooks and controllers.
See the [contract format](../packages/iST/skills/ist-analysis/iST/pipeline-contract.md).
Human origin, publication and optimizer changes are independent facts.

Building completes new or existing pipelines and establishes a baseline. Optimizing
compares changes against that baseline. Processing configures complete flows for
samples and follows their declared calibration policy; it may add a thin launcher.
Reusable adapters and new orchestration belong in building. Measurement changes
create an optimizing copy with fixed criteria and separate validation data.
Pipelines are shared user artifacts. Unfinished annotation state stays hidden in
the workspace; successful tasks keep both YAMLs and prune intermediate traces.

## Next implementation

Follow [the processing design memory](PROCESSING.md): apply an existing native pipeline
to new samples, or adopt/resume its runs, without requiring a builder-produced
release.json. Start with Auto_starFinder input/config/task reconciliation and run
review, then native execution/recovery, then QC gates and verified delivery.
Use prepare → run → review as an observation/action loop. Optional integration tiers describe
native execution, missing launchers or missing I/O connections and route the work.
Auto_starFinder task inspection and resource discovery are connected; the example
submit tool retains its frozen-release restriction while native execution is built.

Keep additions tied to this usable path: no empty modules or mandatory wrapper.
See [operations](OPERATIONS.md), [scientific limits](KNOWLEDGE.md) and the
[Auto_starFinder source review](../evidence/references/auto-starfinder-54a2da3.md).
