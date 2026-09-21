# Native pipeline contracts

Keep `pipeline.yaml` and `execution.yaml` beside the original code, INI/config
files, notebooks and entry points. They describe the native implementation;
neither is an executable DAG or mandatory replacement launcher.

New annotations use [bundle.schema.json](bundle.schema.json): scientific root
**version 3**, execution root **version 2** and optional module **version 1**.
The [legacy scientific v2](pipeline.schema.json) and [execution v1](execution.schema.json)
schemas remain readable. Record objects reject
unknown fields; named artifact/parameter maps validate their values. Duplicate
keys are errors. Legacy scientific v1 contracts remain inspectable, including the
[partial example](../../../../../config/pipeline.example.yaml), but need staged
migration for new annotation acceptance. Preserve original provenance and history.

## V3 bundle and selective views

Both roots remain required. The scientific root has a `modules` index with explicit
`id`, `path`, `description`, `depends_on`, `steps` and `tasks` exports. Paths are
`contracts/NAME.yaml`; unindexed files are never loaded. A module contains `version`,
`id`, `steps`, `execution: {locations, bindings, tasks}`, `evidence` and `unknowns`.
Scientific and task IDs are globally unique. Module dependencies form a DAG.
Small pipelines can use `modules: []` with all steps/bindings/tasks in the roots.

Root `coverage` accounts for inventoried candidates with path, status
(`included`, `excluded`, `unresolved`), module owners and a reason. Root/module
`unknowns` are records `{message, affects: [operations], evidence: [anchors]}`.
Per-step unknowns retain the legacy list of source limitations. Every unknown
remains a limitation on using the affected operation, even after source review.

V3 execution uses generic locations `{file, lines: [start, end], cell?, kind?, key?,
symbol?, description?}`. Bindings and task `enabled_by` can use these records or
name a `locations` entry. Shared locations belong in the execution root; a module
can define its own locations. `backend` is a source-backed string, `scheduler` an
optional description. There is no required INI/Slurm structure. An empty task list
is valid when native source has no separate execution tasks; optional `native_id`
preserves an original task name distinct from the unique contract ID.

`ist_inspect` accepts one of `module`, `step`, `workflow`, `task` together with
`pipeline_path`. CLI equivalents are `python -m ist_runtime inspect --pipeline-path
PATH --module ID` and the other named selectors. A view reads the roots, selected
modules and their dependency closure. Its hashes cover only those documents;
`complete_bundle: false` explicitly excludes unrelated modules from validation.
Full inspection hashes every indexed member. Neither view executes native code.

## Scientific contract: pipeline.yaml

| Content | Meaning |
|---|---|
| `name, assays, source` | Identity, assay scope, repository and revision |
| `authorship, publications, history` | Independent origin, publication and change provenance |
| `inputs, outputs` | Named artifacts: format/description; optional path, contents, axes, units, coordinates, conditions and compatibility constraints |
| `environment` | Dependency requirements and notes; machine/sample settings stay in native run config |
| `steps` | Scientific IDs, algorithms, relative code paths, local parameters, artifacts, checks, evidence and unknowns |
| `workflows` | Named routes with ordered invocations and explicit file/port handoffs |
| `execution` | Always `execution.yaml` |
| `validation` | Status, precise scope and evidence; source annotation stays unvalidated |

Within each step, describe the actual algorithms, branches, assumptions and
hard-coded settings. Scientific step IDs need not match scheduler jobs.
`parameters` defines meanings locally as `step_id.parameter_name`; equal names in
different algorithms are independent. Include source-supported defaults/precedence,
units, constraints and scientific/operational/calibration role. Processing must
resolve modification policy before changing a value. No INI or CLI bindings here.

Describe actual input/output path patterns, variables/columns, coordinate/index
and identity semantics, compatibility limits and conditional/empty outputs.
`checks` records native checks with an effect of `block`, `warn` or `report`.
If no checks exist, use `[]` and describe the limitation; do not invent QC gates.
`evidence` uses native relative paths, inclusive 1-based lines and supported fields.
For notebook code, add a zero-based `cell`; lines are relative to that cell.
`unknowns` preserves unavailable semantics and discrepancies, including limitations
that block processing despite a structurally valid contract.

Within a workflow, external `inputs` use artifact records. Ordered invocations
have an `id`, a scientific step `uses`, and `inputs` bound by `{input: name}` or
`{step: earlier_invocation_id, output: port}`. Optional `parameters` supplies local
values without redefining meanings. Workflow outputs bind the same way. Repeated
calls are allowed; alternative stitching/registration routes get separate workflows
with their conditions and evidence. For example, within one workflow:

```yaml
steps:
  - id: transform
    uses: estimate
    inputs: {tiles: {input: tiles}}
  - id: mosaic
    uses: apply
    inputs:
      tiles: {input: tiles}
      transform: {step: transform, output: transform}
outputs:
  mosaic: {step: mosaic, output: image}
```

## Execution contract: execution.yaml

| Content | Meaning |
|---|---|
| `pipeline, backend, origin` | `pipeline.yaml`; native execution backend description; native/agent/mixed execution code |
| `entrypoints` | Native CLI, function or notebook; invocation, workflow IDs, optional working directory/environment; functions require a symbol |
| `bindings` | Map scientific parameters/artifacts or operational settings to existing config, CLI, Python, notebook or constant locations |
| `tasks` | Native task IDs, scientific `steps`, code, scope, mapping and completion; optional enable switch, dependencies, resources, cache/retry |
| `lifecycle` | Submission, job discovery, status, completion, resume and cancellation behavior; explicitly state unsupported operations |
| `scheduler` | Optional native scheduler behavior; legacy v1 instead uses a `slurm` record |
| `integration` | Optional native/launch/connect tier, entrypoint and concrete gaps |
| `evidence, unknowns, validation` | Source anchors, unresolved execution facts and validation scope |

Every scientific parameter needs a source binding. Operational-only keys can use
`target: {setting: name}` without polluting scientific parameters. Inputs/outputs
may target top-level artifacts or a specific step. Example inside `bindings`:

```yaml
- target: {step: detect, parameter: threshold}
  task: detect_array
  source: {kind: config, file: config.ini, lines: [12, 12], key: DEFAULT.spot_threshold}
  argument: --threshold
```

A Python source can add `kind: python`, `symbol` and `key`; a notebook source uses
`file`, `cell` and lines within that cell. Every location needs a source line range.
Its meaning must be grounded by evidence. `argument` is optional, and may be
an ordered flag list when one native key supplies several arguments. Bindings
locate values; original config remains authoritative for a run. Do not dump every
INI key or copy sample values into the contracts. One task may execute multiple
scientific steps; dependencies describe existing execution, never inferred order.

## Acceptance and use

Checks reject invalid shapes, broken references, missing parameter bindings,
cyclic dependencies and invalid source anchors. Explicit format, axes, units and
coordinate declarations must agree across workflow connections; text agreement
does not prove physical compatibility. Optional Auto_starFinder preparation checks
remain separate from annotation. Generic inventory does not prove completeness;
source review must identify omitted methods and routes. Valid wiring and valid
line numbers alone prove neither scientific compatibility nor semantic accuracy.

Module review identities bind source/policy, content, dependency interfaces and
referenced shared locations. Interface changes invalidate dependent reviews. The
overview review binds the whole bundle. Interrupted publication blocks inspection
until resumed; publication verifies every member before removing the guard.
Keep final provenance concise and independent of disposable task logs.
`ist_inspect.pipeline_path` checks contracts and referenced files without
executing code. Invocation strings are descriptions, not trusted shell commands.
See [annotation](../../../agents/processing/skills/process-dataset/references/annotate-v3.md),
[preparation](../../../agents/processing/skills/process-dataset/references/prepare.md)
and [integration tiers](../../../../../docs/PROCESSING.md#integration-tiers).
