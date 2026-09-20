# Prepare a processing run

Use when an existing scientific flow must run on new data or in a new environment.
Check execution readiness for a declared input/output scope. Builder completes
reusable pipeline integration; processing binds each run. Readiness does not certify
scientific accuracy or imply that pipelines produce interchangeable measurements.
Available tools and current execution limits are stated in [SKILL.md](../SKILL.md).

## Understand and describe the selected flow

Establish required inputs/outputs, then read both contracts and native configuration.
Use `ist_inspect` for an existing contract's current revision, local changes and file
hashes; compare them with its review evidence. Missing documentation is preparation
work here. Cover the steps needed for the requested outputs and mark other branches
as unreviewed. Use the [shared format](../../../../../skills/ist-analysis/iST/pipeline-contract.md)
for field definitions; the source review below belongs to this skill.

For an absent, incomplete or changed contract:

1. Follow the selected native entry and enabled flags through dispatch branches into
   the called algorithm functions. Establish the actual method and assumptions;
   distinguish alternatives, consecutive operations and algorithms sharing one job.
2. Trace native configuration keys through CLI arguments to their consumers. Resolve
   override precedence, wrapper/function defaults and hard-coded measurement settings.
   Read the calculation to establish units, normalization and constraints; parameter
   names alone can mislead. Record meanings and modification constraints in
   pipeline.yaml, source bindings in execution.yaml; run values stay in native config.
3. Follow loaders and writers across steps. Resolve path construction and sample/FOV/
   round/channel indexing; verify intermediate variables, columns, axes and units.
   Check that the next step consumes the files actually produced by the selected branch.
4. Inspect native dependencies, completion evidence and cache/retry conditions.
   Establish what existing files cause the code to skip and which input/config changes
   invalidate reuse. A matching filename or successful controller is insufficient.

Write scientific findings to pipeline.yaml and execution findings to execution.yaml, linking
relative code files and relevant functions to the reviewed revision/local changes.
Preserve authorship/history and state the covered scope. Record source discrepancies
and unknowns; unresolved required semantics block the affected execution. Source-only
review stays unvalidated. Later runs check identity and data compatibility, rereading
source where it changed, remains unclear or contradicts runtime evidence.

Missing methods, reusable adapters or step connections need building; scientific
policy changes need optimizing. Bind existing mappings and follow declared calibration,
recording sample/FOV values. Use [execution planning](../../../../../../../docs/PROCESSING.md#execution-planning)
for location, allocation and entry selection, with concrete resource reasons.

## Route gaps and prepare the run

Use read/write/edit/bash for preparation. Inspect resources with `ist_inspect` using
`resources=true`; report unknown limits rather than treating visible hardware as
allocated capacity. Native job tracking/controls remain separate from preparation.

| Tier | Action | Evidence needed |
|---|---|---|
| native | Bind native data/config/environment and retain its runner or scheduler | Native configuration and generated tasks match the selected data and output locations |
| launch | Wrap a complete native entry for this run; new orchestration/dependencies/recovery mechanisms go to building | Correct working directory, interpreter/kernel, parameters, task mapping, exit status and output capture |
| connect | Identify missing reusable adapters/connections for building, then inspect and configure the completed flow | Explicit data semantics and missing connections; subsequent integration evidence covers mappings, intermediate formats and task coverage |

For Auto_starFinder, use [its preparation reference](autostarfinder.md) to generate
and inspect sample/FOV arrays and offsets before submission. Recheck the selected
revision rather than assuming a previously observed defect persists.

## Evidence of readiness

- The intended scope, native source/changes, methods, inputs and outputs are known.
- Data bindings, codebook/axes/units, environment and resource plan are resolved.
- A reproducible native invocation exists; tasks cover intended inputs with unique
  outputs, and progress/failure can be observed through identified jobs/logs/artifacts.
- Evidence covers the current adaptation. Inspect generated tasks without submission
  where supported. When execution evidence is needed, run a representative bounded
  case with fixed scientific settings and check the affected intermediate/final
  outputs. A one-FOV success does not establish full-sample quality or throughput.

Keep evidence and unresolved gaps in existing experiment/run records. Recheck when
code, bindings or environment change; do not add a release/certification format.
Return structured observations and artifact references for agent decisions. Record
the agent's scoped config/launch changes and verify their effects through fresh reads.

## References, helpers and generated code

This skill owns the method for understanding and preparing pipelines. Its references
hold conditional preparation guidance; the native pipeline's YAML holds the reviewed
algorithm/parameter/file descriptions. Maintain one detailed description with the code.
Skill scripts perform repeated deterministic checks with explicit scope and failures.
Keep run-local launch helpers with the run; builder maintains reusable integration.
Scripts need execution tools or runtime integration to become callable capabilities.
