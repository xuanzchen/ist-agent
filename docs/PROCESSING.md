# Processing design memory

Agreed design, updated 2026-09-20. Maintain decisions and acceptance criteria here.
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
Contract generation follows the [v3 annotation workflow](../packages/iST/agents/processing/skills/process-dataset/references/annotate-v3.md),
using overview/module writers and independent reviewers, edit feedback and
code-controlled rounds. Module authors own scientific meanings and native bindings;
the overview owns cross-module file flow and execution lifecycle. Unfinished tasks under `.ist/tasks/` resume within fixed budgets;
successful publication prunes intermediate traces by default. Source annotation,
model review and runtime validation remain distinct; unknown semantics block affected
processing. Magenta owns model/session execution. V3 replaces the whole-repository
writing scope and removes native-specific annotation assumptions. Sessions run
sequentially in this first version; concurrent module execution remains deferred.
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

Use Auto_starFinder as the first native execution case. Keep its conventions out
of the general annotator. Reuse existing shared utilities; keep new implementation
local to processing until another agent actually needs it.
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

## General source annotation (v3)

Implemented as a multi-pipeline testing release on 2026-09-20; see
[acceptance evidence and limits](../evidence/annotation-v3-20260920.md).
Existing v1/v2 snapshots remain unchanged.
Annotate an unfamiliar pipeline without adding repository-specific framework code.
Domain skills guide scientific interpretation; the core manages source identity,
evidence, contracts, task state and acceptance. INI is a standard format, but a
repository's sections, inheritance, argument wiring and scheduler conventions are
source facts for the agent to discover, not built-in rules.

| Responsibility | Owner |
|---|---|
| Inventory, source spans, supported language syntax, source identity, scaffolding, schema/reference checks, task budgets, assembly and publication | Generic deterministic code; parsing reports candidates and unresolved constructs, not a complete inferred workflow |
| Actual entry points/calls, scientific steps, algorithm and parameter meanings, config precedence, file flow and execution behavior | Annotation agent, grounded in native source; public syntax/format tools may assist reading |
| Semantic omissions and cross-module compatibility | Independent review, combined with code checks of explicitly declared interfaces |
| Repository-specific generator/config inspection | Optional native or task-local helper, only for a concrete need; never a prerequisite or automatic core branch |

Do not build an adapter/plugin registry or a dedicated parser for each pipeline.
Using a standard format reader is different from encoding one repository's semantics.
Removing a specialized helper must not prevent generic annotation. Preserve useful
existing processing checks outside the general annotation path.

Keep `pipeline.yaml` as identity, module index and workflows; keep `execution.yaml`
for source-backed entry/config/task/lifecycle descriptions. Large pipelines may add
referenced `contracts/*.yaml`; small ones need no forced split. Modules follow actual
functional boundaries, with step-local parameters and explicit input/output semantics.
Scientific steps and execution tasks are independent. Bindings use generic source
locations; no mandatory INI sections, native registry, Slurm graph or fixed module list.
Deduplicate shared facts and sample values, retain scientific constraints, expose
unknowns with their affected operations, and load only the requested workflow/step/task.

Inventory -> agent-confirmed scope/modules -> isolated module annotation -> static
checks -> semantic/interface review -> affected-module repair -> checked publication.
Magenta supplies independent worker sessions; the code coordinator owns transitions,
budgets and checkpoints. Workers own separate drafts and return structured results;
assembly does not require another model to rewrite them. Start with sequential isolated
sessions, then bounded concurrency. Coverage accounts for relevant source candidates
and unresolved calls, not just declared steps; static parsing cannot prove completeness.
Repairs invalidate affected module/interface reviews by source and content identity.
Record unsupported routes accurately; annotation completion does not mean executable
or scientifically validated. Retain final contracts, prune successful-task intermediates.

Implemented sequence and acceptance criteria:

1. Remove native-specific inventory/scaffold/acceptance branches. Keep
   `inspect_autostarfinder.py` as an explicitly requested preparation check.
   Inventory records syntax failures and unsupported languages without executing
   source. Exercise Python/config and notebook cases immediately.
2. Add a versioned contract bundle with explicit member paths and module ownership.
   Retain scientific and execution entry files, with optional module files for
   steps and execution fragments. The same module author traces both aspects.
   Keep legacy readers. Implement selective views, reference/interface checks,
   complete bundle hashing and guarded resumable publication before changing sessions.
3. Add sequential isolated module sessions. A persistent overview session owns
   scope, shared facts, entrypoints and cross-module workflows; module writers own
   only their drafts. They may read any inventoried native source and request scope
   changes. Independent reviewers inspect modules and the final assembled interfaces.
   Assembly is deterministic and never rewrites scientific descriptions.
4. Bind accepted reviews to module content, declared dependency interfaces, source
   snapshot and policy. Recheck affected dependencies after repair, preserving
   unrelated accepted modules. Use a task-wide invocation budget plus bounded local
   attempts; interruption/resume never resets consumption. Save structured handoffs
   and check write ownership at each completed/interrupted invocation.
5. Deliver the production `ist processing annotate` entry and a repeatable test
   procedure for multiple native copies. Verify Python/config, notebook and
   mixed-language/Slurm-shaped cases with the same core, legacy readability,
   selective inspection, stale-review rejection, scope changes, budgets and partial
   publication recovery. Run checks in Slurm; separate deterministic tests from
   real-model source annotation. Native numerical execution is outside this version.

The manifest-driven `ist processing annotate-suite` command retains independent
tasks, per-attempt logs and a summary across working copies. It continues after a
failed case and resumes unfinished tasks without resetting their budgets. Review
findings about scope or generated module-index descriptions return to the scope
owner; integration cannot overwrite those generated fields. Deterministic checks
cover this routing and subsequent review invalidation. Full-repository semantic
convergence remains an empirical test, not a condition inferred from schema success.

The initial v3 release keeps sessions sequential. Source changes require a new
task; local repair means changing contract drafts against the same source snapshot.
Modules follow source responsibilities, not files, scheduler tasks or fixed method
categories. Their declared source coverage includes exclusions and unresolved
constructs. An unresolved fact can be documented with its affected operations;
an unexamined source candidate is never silently counted as covered.

Publication identity includes the two roots and every explicitly referenced module.
Exclude only these owned files from native inventory, never an entire directory.
Readers refuse an incomplete publication. Preserve original contracts and provenance
until the new bundle has passed checks and source/interface review. Measure semantic
coverage, file handoffs, context volume, tool calls and repair cost during subsequent
multi-pipeline testing; do not infer generality or savings from one successful case.

Planned round-state revision (2026-09-21; not yet implemented): follow the
[pinned Bio-Babel source comparison](../evidence/references/biobabel-round-state.md).
These are design notes, not an approved replacement schema. The user rejected the
subsequent output/schema proposal as unclear and insufficiently generic and
requested [handoff to Claude](HANDOFF.md); do not treat that proposal as a release plan.
Both inspected Bio-Babel runners resume a session within a task and send a
continuation prompt based on current gaps. Do not describe them as resetting the
session every round. Their useful boundary is durable artifact state plus
targeted continuation feedback.

- Reuse existing task state, drafts, result/review records and hashes as the
  durable state. Synchronize and validate them at each invocation boundary;
  recover from receipts rather than relying on conversational memory or transient
  worker notifications. Receipt identity and artifact checks must precede advancement.
- Split initial, continuation and restored-session prompts. Initial prompts carry
  scope and source/contract references. Continuations carry the current action,
  changed artifacts, unresolved findings, next operation and remaining budget.
  Remove full dependency-interface bodies and duplicate handoff embedding from
  repeated prompts; keep the actual artifacts available for selective reading.
- Reuse the current module session while useful and within a measured context
  budget. Start another at module boundaries or when the context limit requires
  it, restoring concise source-linked decisions and pending work from disk.
  Independent reviewers retain separate sessions. Session rotation is an iST
  addition, not a mechanism demonstrated by the inspected Bio-Babel runners.
- Keep full source/content/dependency identity in deterministic review validity
  checks. Compact prompt payloads must not weaken those checks. Notes and summaries
  aid continuation; they do not replace native evidence or validation.
- Detect stalled work using unresolved finding identities, artifact content hashes
  and verified coverage changes. Repeated prose rewrites are not evidence of
  progress; unchanged coarse findings alone do not prove a stall. Keep all token,
  request, tool and elapsed-time consumption across continuation and session reset.

Validate prompt size, state reconstruction, stale-result rejection and selective
repair on a bounded case before another full-repository model run. Shorter
continuation text alone does not prove lower total token use when history remains.

After annotation, resume native execution work: preparation, submission/recovery,
QC and delivery. Auto_starFinder's multi-sample count/offset defect remains a required
pre-submission check; see [source evidence](../evidence/README.md#processing-design-source-check).

Other design references: [SpatialAgent](https://github.com/Genentech/SpatialAgent)
separates agent/skills/tools; [Nextflow recovery](https://docs.seqera.io/nextflow/cache-and-resume)
checks execution identity and outputs; [Slurm exit codes](https://slurm.schedmd.com/job_exit_code.html)
and [array dependencies](https://slurm.schedmd.com/job_array.html) explain scheduler
limits; [molkart outputs](https://nf-co.re/molkart/1.2.0/docs/output) illustrate
scientific outputs with QC and provenance. These inform design, not added dependencies.
