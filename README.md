# iST Agent

A clean implementation repository for an adaptive scientific coding agent for
upstream imaging-based spatial transcriptomics (iST).

## Status

The repository begins from a product and scientific design baseline. It does
not yet claim an implemented end-to-end agent or a completed STATES result.

The authoritative design is
[docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md).
Its standards and interoperability decisions are specified in
[docs/STANDARDS_AND_ADAPTERS.md](docs/STANDARDS_AND_ADAPTERS.md).
Dataset identity, lineage, and benchmark roles are specified in
[docs/DATASET_STRATEGY.md](docs/DATASET_STRATEGY.md).
The first evidence-backed assay-to-standard mapping is recorded in
[docs/FIELD_CROSSWALK.md](docs/FIELD_CROSSWALK.md).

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

## Language Policy

English is required for source code, documentation, configuration, schemas,
tests, logs, figures, reports, issues, pull requests, and commit messages.
