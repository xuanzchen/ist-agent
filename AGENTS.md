# Repository Instructions

## Authority

Read [docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md) before making architectural
or product-level changes. It is the current design authority. If implementation
evidence requires a change, record the decision explicitly instead of silently
drifting from the design.

## Language

Use English for all repository content, including code, documentation,
configuration, schemas, tests, logs, figures, reports, issues, pull requests,
and commit messages.

## Design Discipline

- Read [docs/STANDARDS_AND_ADAPTERS.md](docs/STANDARDS_AND_ADAPTERS.md) before
  defining a persisted schema or scientific tool contract. Prefer official
  standards, profiles, validators, and adapters; add custom fields only for a
  demonstrated gap.
- Treat traditional pipelines as callable adapters, not as the product
  architecture.
- Keep raw acquisitions immutable and outside Git.
- Do not flatten imaging-round semantics into channel names.
- Use SpatialData as the primary derived spatial object and AnnData as its
  count-table representation and compatibility export.
- Model every parameter, algorithm, code, environment, manifest, or transform
  change as an immutable child trial.
- Separate development evidence from held-out acceptance evidence.
- Keep method builders and reviewers as distinct permission roles.
- Do not promote generated code merely because it executes successfully.
- Preserve negative trials, abstentions, and inconclusive reviews.
- Avoid absolute site-specific paths in relocatable package content.

## Legacy Sources

The parent workspace contains StarLoom, cellseg-benchmark, laboratory
pipelines, Magenta reference clones, and exploratory outputs. Inspect them as
evidence. Do not copy their architecture or code wholesale. Any reused
implementation must have a clear source, license, contract, tests, and an
explicit reason to enter this repository.

## Cluster Execution

Follow the organization-level cluster policy. Do not run Python, package
installation, tests, or heavy computation on a login node. Use the appropriate
scheduler-backed development or test workflow.

- Build isolated environments with micromamba on compute nodes.
- Submit CPU jobs to the `xiaojie` partition.
- Submit a job to the `owners` GPU partition only when its declared method
  actually requires a GPU; standards and CPU model probes remain on `xiaojie`.
- Prefer job-local package caches to avoid shared micromamba cache locks. Persist
  environment specifications and explicit package identities, not mutable node
  paths.
