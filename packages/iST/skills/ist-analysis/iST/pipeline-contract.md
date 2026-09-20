# Native pipeline contracts

Keep `pipeline.yaml` and `execution.yaml` beside the original code, INI/config
files, notebooks and entry points. They describe the native implementation;
neither is an executable DAG or mandatory replacement launcher.

New annotations use [pipeline.schema.json](pipeline.schema.json) **version 2** and
[execution.schema.json](execution.schema.json) **version 1**. Record objects reject
unknown fields; named artifact/parameter maps validate their values. Duplicate
keys are errors. Legacy scientific v1 contracts remain inspectable, including the
[partial example](../../../../../config/pipeline.example.yaml), but need staged
migration for new annotation acceptance. Preserve original provenance and history.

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
| `pipeline, backend, origin` | `pipeline.yaml`; local or Slurm; native/agent/mixed execution code |
| `entrypoints` | Native CLI, function or notebook; invocation, workflow IDs, optional working directory/environment; functions require a symbol |
| `bindings` | Map scientific parameters/artifacts or operational settings to existing config, CLI, Python, notebook or constant locations |
| `tasks` | Native task IDs, scientific `steps`, code, scope, mapping and completion; optional enable switch, dependencies, resources, cache/retry |
| `lifecycle` | Submission, job discovery, status, completion, resume and cancellation behavior; explicitly state unsupported operations |
| `slurm` | Required only for Slurm: job IDs, arrays and dependency semantics |
| `integration` | Optional native/launch/connect tier, entrypoint and concrete gaps |
| `evidence, unknowns, validation` | Source anchors, unresolved execution facts and validation scope |

Every scientific parameter needs a source binding. Operational-only keys can use
`target: {setting: name}` without polluting scientific parameters. Inputs/outputs
may target top-level artifacts or a specific step. Example inside `bindings`:

```yaml
- target: {step: detect, parameter: threshold}
  task: detect_array
  source: {kind: config, file: config.ini, section: DEFAULT, key: spot_threshold}
  argument: --threshold
```

A Python source uses `kind: python`, `file`, `symbol`, `key`; a notebook source uses
`kind: notebook`, `file`, `cell`, `key`. A constant needs `kind: constant` and `file`,
with its location/meaning grounded by evidence. `argument` is optional, and may be
an ordered flag list when one native key supplies several arguments. Bindings
locate values; original config remains authoritative for a run. Do not dump every
INI key or copy sample values into the contracts. One task may execute multiple
scientific steps; dependencies describe existing execution, never inferred order.

## Acceptance and use

Checks reject invalid shapes, broken references, uncovered steps/parameters/tasks,
cyclic task dependencies and invalid source anchors. Auto_starFinder registry checks
are additional execution checks. Generic inventory does not prove completeness;
source review must identify omitted methods and routes. Valid wiring and valid
line numbers alone prove neither scientific compatibility nor semantic accuracy.

The annotation loop hashes/reviews both files together; changing either invalidates
the previous review. Interrupted publication blocks inspection until resumed.
Keep final provenance concise and independent of disposable task logs.
`ist_inspect.pipeline_path` checks contracts, referenced files and Git state without
executing code. Invocation strings are descriptions, not trusted shell commands.
See [annotation](../../../agents/processing/skills/process-dataset/references/annotate.md),
[preparation](../../../agents/processing/skills/process-dataset/references/prepare.md)
and [integration tiers](../../../../../docs/PROCESSING.md#integration-tiers).
