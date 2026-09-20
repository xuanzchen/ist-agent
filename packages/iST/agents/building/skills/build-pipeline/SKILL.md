---
name: ist-build-pipeline
description: Build or complete an iST pipeline from acquisition requirements and native code, preserving its layout and documenting algorithms, provenance and validation.
---

Use for new scientific flows and engineering incomplete existing repositories into
reusable pipelines. Complete input adapters, step connections, batch orchestration
and missing execution/recovery machinery here. Processing binds data and resources
and may wrap an already complete entry for one run. Deliver native code plus its
contract; all roles can use the same pipeline directory.

1. Inspect the actual acquisition, assay, codebook, dimensions, pixel sizes and
   desired outputs. Resolve missing input semantics before numerical analysis.
2. Read the relevant native code and dependencies. Select algorithms by their
   applicability at each step; package names alone do not justify a method choice.
   Copy or clone a native repository into the working pipeline directory when
   modifying it. Record the upstream revision and preserve local changes.
3. Add only missing integration or algorithms in the native layout. For integration,
   define explicit file/round/channel/FOV and coordinate mappings, validate intermediate
   formats and task dependencies, and check coverage and output collisions. Document
   generated/adapted code and its assumptions. Use the existing
   environment and Slurm allocation to check small, meaningful cases first.
4. Place `pipeline.yaml` at the native repository root. Follow the shared
   [contract format](../../../../skills/ist-analysis/iST/pipeline-contract.md).
   Run `ist_inspect` with `pipeline_path` to check it against the actual files.
5. Fix evaluation criteria and independent validation data before selecting a
   baseline. Test coordinate transforms, molecule identities and output semantics,
   then run representative data and inspect numerical QC and image overlays.
6. Deliver the native directory and contract with exact commands, dependencies,
   initial parameters/calibration policy, validation scope and evidence. Leave unsupported steps
   explicit. Do not promote an untested reference to a qualified release.

The bounded PIPEFISH/PyStar example controller remains available for development;
its detailed operations are in the optimizing agent's example skill. It does not
execute arbitrary native repositories or qualify Auto_starFinder.
