# Processing design memory

Agreed design, updated 2026-09-19. Maintain decisions and acceptance criteria here.
Processing has Magenta code tools/Todo, resource discovery, native task inspection
and a source-annotation task with automatic acceptance feedback.
Durable native execution/recovery and real-data qualification remain targets.

## One workflow

Given a selected runnable pipeline, data and an environment, processing
understands the native execution contract, prepares the sample and its execution,
executes/monitors analysis, recovers operational failures and delivers traceable
results. Human-written or published pipelines enter with native code and
pipeline.yaml and execution.yaml; no builder/optimizer pass or iST release.json is inherently required.
The [preparation skill reference](../packages/iST/agents/processing/skills/process-dataset/references/prepare.md)
owns the source-understanding and contract-maintenance procedure. Shared knowledge
defines both schemas; each native copy carries its own contracts.
Contract generation follows the [annotation workflow](../packages/iST/agents/processing/skills/process-dataset/references/annotate.md),
informed by Bio-Babel toolkit: strict schemas, reused writer session, isolated
reviewer, edit feedback and program-controlled rounds. Static checks gate review;
the first review covers steps/workflows/execution tasks, later reviews check changes
and their effects. Scientific parameters and file flow live in pipeline.yaml;
config/argument bindings and scheduling live in execution.yaml. Native jobs may
map to multiple scientific steps. The contracts describe the existing runner.
An unfinished task under `.ist/tasks/` is resumable; successful publication prunes
its intermediates by default and leaves the two self-contained YAMLs.
Transient model failures recover from that checkpoint within fixed retry, round,
tool and time budgets; this is separate from native analysis-job recovery.
Static checks, model review and runtime validation remain distinct; unknown
semantics block affected processing. Magenta owns the model/session loop.
Contracts are versioned pipeline knowledge: compatibility, modification constraints
and QC belong here now. Cross-run observations and learned recommendations belong
to later memory research; they must not silently change these contracts or run policy.
Three actions organize an agent control loop: observe, decide, modify, execute,
then observe and verify again. Structured results feed the agent's next action.

| Action | Agent reads | Agent changes or does next |
|---|---|---|
| Prepare | Native contract/config/source, data bindings, environment/resources and readiness evidence | Bind native config, apply declared calibration, select resources and prepare a thin launcher; recheck task coverage |
| Run | Job/dependency state, sample/FOV/stage coverage, resource usage, logs and artifact state | Submit/adopt, hold/resume, cancel selected jobs or adjust resources and retry affected work within policy; verify effects |
| Review | Structured QC, image evidence, artifact checks and unresolved failures | Continue, recover, collect verified results or supply evidence to builder/optimizer; recheck resulting state |

Use existing tool responses and run records as the interface. Return structured
observations with run/task scope, code/config identity, states, measurements/units,
artifact/evidence references and unknowns. Keep large arrays, logs and images in
native files; expose enough metadata for targeted reads and visual inspection.
The agent chooses scoped changes from evidence; helpers perform deterministic
inspection/actions. Record changes to native configuration, run-local helpers and
execution requests, including their reasons and resulting run/attempt identity.
Re-read current state before acting and verify afterward; preserve prior observations
and attempts. Changing a status field is not evidence that a failure was resolved.
Machine-readable artifacts, QC and provenance are the completion interface; human
reports are optional exports. Extend the existing tools; keep task state with its
task and model transcripts with their sessions. Native preparation can use
Magenta code tools; persistent submission/recovery remains to be connected.

Implement the Auto_starFinder path first. Reuse existing shared utilities; keep
new implementation local to processing until another agent actually needs it.
One processing skill can cover this path initially. Do not create a general
adapter framework, separate supervisor or new model loop in anticipation of reuse.
Builder completes reusable pipeline integration; processing prepares individual runs.
Use the skill's [preparation reference](../packages/iST/agents/processing/skills/process-dataset/references/prepare.md)
for readiness evidence and routing. Keep deterministic checks in skill scripts when
needed and generated launch helpers with the run. Adding scripts alone does not
enable execution tools. Pipelines are shared user artifacts, not owned by a role.

## Execution planning

Prepare chooses and records three independent aspects; integration tiers stay unchanged:

| Aspect | Choices and basis |
|---|---|
| Location | Configured, authorized workstation/server/cluster; prefer compute near data and check compatible environments, storage and transfer needs |
| Allocation | Direct execution where permitted, native/batch Slurm submission, or a bounded allocation for interactive work; inspect and reuse an existing allocation when suitable |
| Entry | Native CLI/script/workflow or parameterized notebook; preserve its scientific flow and interpreter/kernel. Notebooks can run inside Slurm jobs |

Inspect accessible CPU/RAM/GPU/VRAM, storage, scheduler partitions/queues/limits and
current allocation; visible hardware is not necessarily allocated or permitted.
Use native requirements, input sizes and measured usage to budget CPUs, RAM, GPUs,
wall time and worker/thread concurrency. State uncertainty; profile a representative
case when needed. Record requested/observed resources and reasons in existing run records.
Long unattended work normally uses native batch submission. [salloc](https://slurm.schedmd.com/salloc.html)
obtains resources; verify execution placement and use [srun](https://slurm.schedmd.com/srun.html)
for compute-node execution as needed. Reuse native scheduler graphs and release owned allocations.
This cluster requires Slurm for Python, tests, installation and numerical work.
Notebook runs need explicit parameters, a fresh kernel and a retained executed copy;
[Papermill](https://papermill.readthedocs.io/en/latest/usage-execute.html) supports execution but does not resolve hidden state or unspecified transformations.
Resource recovery must preserve scientific settings and stay within configured budgets.

## Integration tiers

Completeness is relative to declared inputs and outputs. Raw images to decoded
molecules can be a complete flow; a request for cell counts also needs specified
segmentation/assignment. Missing scientific methods belong to building.

Optional `integration: {tier, entrypoint, gaps}` in execution.yaml describes work
needed for a particular entry, revision and intended environment/data layout:

| Tier | What exists | Responsibility |
|---|---|---|
| `native` | Complete flow, input/output handling and an existing execution entry | Bind config/paths; use its scheduler or batch runner; observe and check results |
| `launch` | Defined end-to-end scientific flow and I/O; deployment/batch launch is missing | Processing can wrap a complete entry for this run; builder establishes new orchestration, dependencies or recovery mechanisms |
| `connect` | Defined methods, step order and data semantics; connections/I/O plumbing are incomplete | Builder implements reusable adapters and step connections; processing later configures the completed flow |

Tier summarizes integration work; source/authorship/history and scientific validation
remain separate. Native flows can contain bugs or lack QC/recovery. Inspect actual
files before accepting a tier; absent declarations require inspection. Several gaps
can coexist, including launch and connection work; list them without adding tiers.
Keep concrete gaps, not capability flags or duplicated native parameters/DAG/logs.

Examples are conditional classifications of entries, not permanent repository grades:

| Native source | Interpretation |
|---|---|
| [PIPEFISH](https://github.com/hubmapconsortium/spatial-transcriptomics-pipeline#example-pipefish-run) | Its CWL flow and input preparation support native execution for supported data/runtime; a missing outer cluster launcher adds launch work |
| [PyStar](https://github.com/1508324011/Pystar/blob/6c4681e0af87771f6e4fa10d31715308fc813044/README.md) | Already has a worker and Slurm template; reuse configured template as native, or add launch support around the worker. Task IDs index the FOV list, not FOV IDs |
| [STATES_analysis](https://github.com/ZenghuPKU/STATES_analysis/tree/80fdac6e3e78bffea7b6e073c9f9c8eb533cf52b/demo) | Demo already has submission scripts; new sample layouts need connect work only where known mappings or step connections are missing |
| [starfish recipes](https://spacetx-starfish.readthedocs.io/en/latest/gallery/pipelines/index.html) | A fixed recipe with specified input semantics may need connect work for new data; selecting the scientific workflow requires building |

## What processing may complete

Processing may bind paths and sample metadata, create output directories or staged
input views using existing mappings/adapters, parameterize execution and write a
thin launcher around a complete native entry. Preserve identity, coverage and raw
inputs; record and check run-local changes. No mandatory flattened run.py.
Builder creates reusable input adapters, step connections and missing execution
machinery, including for existing repositories. Initial methods, parameters and
calibration policy form its baseline; optimizer compares changes to an existing baseline.
Processing follows the selected measurement and calibration policy. Per-sample/FOV
values may vary under that policy; record them. Searching thresholds, changing
algorithms or inventing calibration rules belongs to development. Runtime resource
settings can change within budgets; comparable samples retain the same measurement policy.
Preparation supports run-local code/config edits and static Auto_starFinder task
checks. General calibration policies and durable native execution remain targets.

## Checks that every tier needs

- Reconcile data, config and generated tasks: sample/FOV/round/channel/Z, codebook,
  axes/units, missing frames and output destinations. Vendor metadata support does
  not establish general pixel-format ingestion. Missing fields remain unknown.
- Record code/config/environment/input identity and every known controller/child/
  array task. Adopt historical runs with unknown provenance explicitly. Reconcile
  ambiguous submissions before retrying; keep successful work and attempt history.
- Expose sample/FOV/stage progress and scoped controls: hold future submissions,
  resume, cancel selected jobs and retry affected work. Record actions and reconcile
  native generators/dependencies; a hold does not imply running jobs were stopped.
- Distinguish scheduler completion, artifact validity and scientific QC. Check
  coverage, cell/molecule identities, coordinates and counts; preserve unassigned
  reads and RNA-layer semantics. Empty outputs require context, not an automatic verdict.
- Interpret registration, decoding and segmentation metrics with representative
  and anomalous image panels. More spots/assignments is not accuracy. Report
  insufficient evidence explicitly. Preserve panel provenance and distinguish
  image reads from validated visual interpretation.
- Use bounded resource/retry policy for operational failures. Scientific failures
  need diagnosis. Rebind downstream dependencies after subset retries. A separate
  Slurm monitor can persist observations while the conversation is closed.
- A monitor provides observations. Blocking bad outputs before downstream use
  requires a native validation hook/dependency; do not promise this until connected.
- Scientific anomalies need an explanation with affected data/steps, code/settings,
  logs and QC/image evidence for optimizer; incomplete integration goes to builder.
  Link existing artifacts rather than invent a separate handoff format.

The workspace keeps native code, native run config, experiment.yaml with
pipeline/config/data references, results/ and hidden .ist/. Reuse existing run
records. Return native artifact references with structured QC and provenance.

## First implementation

Start with native-tier Auto_starFinder: input/config/resource/task checks, an existing-run
review and a checked execution plan, then submission/recovery and verified results.
Add thin launch support for a concrete complete script/notebook; builder closes
connect gaps. Build no empty tier handlers. Extract common code only when a second
caller establishes what is actually shared.

Auto_starFinder's [514ce35 generator](https://github.com/SunWenhao98/Auto_starFinder/blob/514ce35ed1f4e461deee40989e8266a27893d5e7/01_upstream_pipeline/generator_upstream_pipeline.py)
already provides 26 registered steps, array chunking, quotas and dependency checks.
Reuse those facilities. A generation-only probe found that two samples with 2/5
FOVs produce 5/5 tasks and incorrect first-sample tile offset; see
[the source evidence](../evidence/README.md#processing-design-source-check).
That case must fail preparation before numerical execution. Existing source pins
remain unchanged; do not assume different native revisions share one interface.

Other design references: [SpatialAgent](https://github.com/Genentech/SpatialAgent)
separates agent/skills/tools; [Nextflow recovery](https://docs.seqera.io/nextflow/cache-and-resume)
checks execution identity and outputs; [Slurm exit codes](https://slurm.schedmd.com/job_exit_code.html)
and [array dependencies](https://slurm.schedmd.com/job_array.html) explain scheduler
limits; [molkart outputs](https://nf-co.re/molkart/1.2.0/docs/output) illustrate
scientific outputs with QC and provenance. These inform design, not added dependencies.
