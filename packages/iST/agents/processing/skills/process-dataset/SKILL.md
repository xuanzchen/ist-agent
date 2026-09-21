---
name: ist-process-dataset
description: Understand existing iST pipelines, maintain their scientific and execution contracts, and prepare, inspect or recover processing while preserving the measurement policy.
---

For a new pipeline, dataset layout, execution environment or incomplete/stale
contract, read [preparation guidance](references/prepare.md). For autonomous contract
generation, use the [v3 annotation workflow](references/annotate-v3.md): source
inventory, scoped module sessions, checked bindings/interfaces and independent
review. The [v2 reference](references/annotate.md) describes legacy tasks only.
Keep pipeline.yaml, execution.yaml and explicitly indexed contracts/*.yaml with
native code; reusable integration gaps go to building.

Use Magenta read/write/edit/bash for run-local preparation and Todo for a nontrivial
plan. `ist_inspect(resources=true)` reports allocation/storage and scheduler facts.
Native submission/recovery is still being connected; do not replay a generated
controller until its child jobs and ambiguous submissions can be recovered.
Consume structured observations, choose a supported scoped action, then re-inspect
its effect. Keep run/task and code/config identity, metrics, artifact references,
uncertainties and action history available for the next decision. Detailed logs
and images stay in referenced files; read relevant evidence when diagnosing.

1. Inspect the workspace and the native pipeline's `pipeline.yaml` and `execution.yaml`.
   Follow the preparation guidance to resolve source identity, algorithm/parameter
   semantics and file flow for the requested outputs. Update incomplete descriptions
   in the native working copy and check data compatibility and validation scope.
2. For Auto_starFinder, read [its execution reference](references/autostarfinder.md).
   Generate native shell without submitting, then inspect with `pipeline_path`,
   `native_config` and `generated_script`. Fix operational configuration in a new
   attempt and regenerate; task mismatches block submission. Missing reusable
   connections belong to building. Resource/config fixes require fresh observations.
3. Recover persisted jobs with `ist_status` before submitting. An uncertain
   scheduler response requires inspecting logs; it is not permission to replay.
4. For a bounded example that already has `release.json`, use `ist_submit` with
   `stage=sample`, `sample_action=advance`. This continues its fixed processing
   plan. Creating, restarting, tuning or selecting a sample is unavailable here.
   An unfinished calibration/selection belongs in optimizing.
5. Collect structured artifact/QC evidence with `ist_collect`, and read diagnostic
   panels when image input is supported. Use failed FOVs, missing frames and drift
   to decide whether to continue, recover or route a scientific issue to optimizing.
   Preserve measurement policy; verify every supported action against fresh evidence.
6. Return verified artifact references, coverage, QC and unresolved limitations as
   machine-readable results for subsequent agent actions. `stage=delivery` remains
   an optional example-report export. Partial or diagnostic results remain explicit.

Task/config agreement is not data compatibility, runtime success or scientific QC.
Auto_starFinder's controller finishing does not mean its children completed.
