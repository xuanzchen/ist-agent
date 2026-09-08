# iST Agent

A clean implementation repository for an adaptive scientific coding agent for
upstream imaging-based spatial transcriptomics (iST).

## Status

The repository has an implemented phase-one standards layer: a relocatable
dataset registry, a field-level STATES/MERFISH crosswalk, nine executable
interoperability probes, and a read-only audit of representative source bytes.
It does not yet claim an implemented end-to-end agent, a completed STATES
processing result, or cross-assay scientific accuracy.

The authoritative design is
[docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md).
Its standards and interoperability decisions are specified in
[docs/STANDARDS_AND_ADAPTERS.md](docs/STANDARDS_AND_ADAPTERS.md).
Dataset identity, lineage, and benchmark roles are specified in
[docs/DATASET_STRATEGY.md](docs/DATASET_STRATEGY.md).
The first evidence-backed assay-to-standard mapping is recorded in
[docs/FIELD_CROSSWALK.md](docs/FIELD_CROSSWALK.md).
Executable probe results and limitations are recorded in
[docs/COMPATIBILITY_REPORT.md](docs/COMPATIBILITY_REPORT.md), and the actual
source-byte checks are recorded in
[docs/SOURCE_AUDIT.md](docs/SOURCE_AUDIT.md).

Phase two has started with a development-only STATES source/method preflight.
The scope, acceptance checkpoints, and execution commands are recorded in
[docs/PHASE_2_PLAN.md](docs/PHASE_2_PLAN.md); the baseline identity and historical
evidence issues are recorded in
[docs/STATES_BASELINE_AUDIT.md](docs/STATES_BASELINE_AUDIT.md).
Preflight is not a numerical baseline or an implemented Magenta loop.

For GitHub-based transfer and pinned external pipeline restoration, see
[docs/GITHUB_MIGRATION.md](docs/GITHUB_MIGRATION.md).

## Product Direction

The agent will:

- represent raw cyclic acquisition with an immutable AcquisitionBundle;
- compose OME, SpaceTx, REMBI/MITI/MIFA, and archive profiles instead of
  inventing a monolithic experiment format;
- represent derived spatial results with SpatialData, with AnnData count tables;
- call traditional pipelines as coarse method adapters;
- create isolated parameter, algorithm, code, and environment trials;
- generate deterministic quantitative and visual evidence;
- use independent, preferably blinded review before promotion; and
- export accepted results with complete executable provenance.

STATES is the first complete vertical slice. The public MERFISH mouse-liver
source and its separately identified silver-reference package are the
second-assay standards fixture and full-route pressure test.

## Repository Boundary

This repository owns the new agent contracts, runtime, Magenta package,
adapters, evidence builders, tests, and publication-facing documentation.

The surrounding workspace contains legacy prototypes, laboratory pipelines,
reference repositories, large environments, and run artifacts. Those assets
are inputs and evidence, not implicit dependencies. Code is imported only
through an explicit, reviewed decision with provenance and tests.

Raw data and large generated artifacts do not belong in Git.

## Phase-One Execution

Portable dataset declarations live in `config/datasets.toml`; absolute site
bindings live only in ignored `.local/site-registry.toml`. On the current
cluster, submit the independent gates with:

```bash
sbatch slurm/test-core.sbatch
sbatch slurm/test-formats.sbatch
sbatch slurm/test-spacetx.sbatch
sbatch slurm/test-model.sbatch
sbatch slurm/test-source-audit.sbatch
```

All phase-one gates select the `xiaojie` CPU partition. The accepted BioImage.IO
interoperability candidate uses a TorchScript projection and does not require a GPU;
later scientific methods may select `owners` only when their declared runtime
actually requires one. Every script builds a hash-addressed micromamba
environment with job-local caches and writes receipts and explicit environment
identities below ignored `.artifacts/`.

After all three probe jobs pass, build the nine-gate aggregate on `xiaojie`
with the exact receipt-producing job IDs:

```bash
sbatch --export=ALL,IST_AGENT_FORMATS_JOB_ID=<job>,IST_AGENT_SPACETX_JOB_ID=<job>,IST_AGENT_MODEL_JOB_ID=<job> \
  slurm/build-compatibility-report.sbatch
```

## Language Policy

English is required for source code, documentation, configuration, schemas,
tests, logs, figures, reports, issues, pull requests, and commit messages.
