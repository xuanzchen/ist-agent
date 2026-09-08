# Phase Two: First Evidence-Gated STATES Pilot

Recorded: 2026-09-06. Repository content and publication artifacts use English.

## Objective and boundaries

Demonstrate a narrow Magenta-driven loop on real STATES data: execute a frozen
baseline, collect a SpatialData result and deterministic QC, propose one bounded
parameter intervention, and record an independent review and a justified
accept/reject/inconclusive decision. This is the first portion of the larger
STATES MVP in [AGENT_DESIGN.md](AGENT_DESIGN.md), not a replacement architecture.

The current implementation starts with the acquisition and method preflight.
Do not describe preflight success, package imports, or lazy image construction
as a completed numerical pipeline, a complete AcquisitionBundle, a validated
SpatialDataSnapshot, or a Magenta agent run.

P2.0 has now passed for Position1 in Slurm job `42308947`: 38 tests, 43
native TIFFs, all 11 source OME documents, method-source identities, and native
PyStar input/schema qualification. The retained positive and negative evidence
is indexed in [evidence/phase-2](../evidence/phase-2/README.md). Position225 has
not yet been preflighted. P2.1 through P2.4 remain unimplemented.

## Checkpoints

| Checkpoint | Deliverable | Completion evidence |
|---|---|---|
| P2.0: source and method qualification | Development source index, method identities, split limitations, native configuration probe | Scheduler receipt, file hashes, OME validation, source immutability checks, negative-path tests |
| P2.1: numerical baseline | Explicitly selected method and input-preparation route, isolated run, stage outputs | New execution from identified inputs; no reuse of historical output as a new run |
| P2.2: domain tool surface | Minimal Magenta HCP package with asynchronous submit/status/collect | Package loads in pinned Magenta; actual calls and job identities are recorded |
| P2.3: spatial result and evidence | FOV-local SpatialData, integer counts after assignment, fixed QC panels and metrics | Reload/integrity tests and assay-specific metric qualification |
| P2.4: one controlled intervention | Immutable child trial with frozen policy and independently reviewed evidence | Disjoint development/acceptance access, retained failures, explicit decision |

P2.1 method selection is deliberately distinct from P2.0 PyStar configuration
inspection. A schema can be inspected safely without selecting its numerical
implementation as the scientific baseline. See
[STATES_BASELINE_AUDIT.md](STATES_BASELINE_AUDIT.md) for the outstanding choice.

## Initial data scope

- Development FOVs: Position1 and Position225; first preflight reads Position1.
- Prospectively reserved IDs: Position126 and Position127, chosen before new
  processing using fixed mid-range IDs, not favorable QC results.
- Known prior processing IDs: 1, 214, 225, 236, 246.
- All 252 FOVs have historical round-1 image-survey exposure. The reservation
  therefore does not establish previously unseen data, spatial separation,
  independent specimens, or publication-quality held-out generalization.
- The current command rejects reserved and unlisted FOVs. A future evaluator
  needs its own frozen policy and an enforced access boundary before accessing
  acceptance data. Changing a reserved ID after seeing outcomes creates a new
  protocol and must retain the previous one.
- Source-wide OME schema validation necessarily parses the shared metadata for
  all FOVs; only development pixels are hashed and development calibration is
  materialized. No reserved pixel or processing-result inspection is performed.
- Export only FOV-local coordinates. Do not infer a global layout from FOV IDs
  or unqualified OME stage positions.

The checked-in `config/states-pilot.toml` is an agent task/source-qualification
record. It does not redefine OME, SpaceTx, SpatialData, or the PyStar argument
schema. Its digest is captured in every preflight receipt.

## First implementation

- `states_pilot.py`: typed selection guards, immutable output-directory
  reservation, source hashing, native TIFF header checks, official OME parsing,
  source-code/license identity checks, and failure-preserving receipts.
- `states_pystar_preflight.py`: a separate-runtime native schema and lazy-input
  probe. It retains PyStar's parameters, changing only the input interface and
  output path; it executes no scientific stages.
- `states-pilot-preflight.sbatch`: explicit CPU allocation and isolated
  micromamba reader-environment build. The observed existing PyStar environment
  is fingerprinted, not changed or declared promotion-approved.
- `tests/test_states_pilot.py`: acquisition semantics, disjoint selection,
  source/output containment, immutability, and source-version drift tests.

OME validation uses the original schema bundled with the pinned `ome-types`
reader and [lxml's incremental parser](https://lxml.de/parsing.html#iterparse-and-iterwalk).
The complete document is schema-validated, including unselected images; only
the named development Image is materialized as a Python model. This bounds
memory for the approximately 151 MB source XML without weakening validation.
Regression tests require a malformed unselected Image to fail the entire
document. Source files and the bundled XSD retain their hashes.

The preflight records 43 native TIFFs per FOV: 32 sequencing volumes and 11
DAPI volumes. The historical deconvolution launch set is different: 34 volumes,
including co-located DAPI in rounds 1 and 11 but not the nine separately stored
DAPI volumes. Neither collection may be silently substituted for the other.

Run from the repository root after configuring the ignored local bindings:

```bash
mkdir -p .artifacts/slurm
# Populate .local/states-site.toml using config/states-site.example.toml.
sbatch slurm/states-pilot-preflight.sbatch
# The second known development FOV is an independent preflight receipt:
sbatch --export=ALL,IST_AGENT_STATES_FOV=225 slurm/states-pilot-preflight.sbatch
```

Build logs and environment identities appear in
`.artifacts/states-pilot-build-JOB_ID/`. Execution receipts and source indices
appear in `.artifacts/states-pilot-JOB_ID/`. Failed receipts are retained. All
raw source paths remain outside Git; portable records use logical asset IDs
and relative paths. Native runtime configuration files may contain resolved
paths and remain in ignored local artifacts.

## Adaptation task backlog

These are scenario definitions, not validated acceptance metrics or completed
benchmarks. The first parameter task is selected only after baseline evidence
exists, and its policy is frozen before acceptance execution.

| Task | Intervention | Required evidence and acceptable outcome |
|---|---|---|
| Missing readout | Diagnose declared absent versus unexpectedly missing channel | Reject unexpected omissions; preserve round-11 channel-3 absence without calling it an acquired image |
| Layout adaptation | Correct directory/round/channel projection | One-to-one native source mapping, preserved hashes, no DAPI-to-sequencing substitution |
| Spot threshold | One bounded supported parameter patch | Fixed detection/decoding panels, yield and quality guardrails; higher yield alone is insufficient |
| Registration failure | Supported parameter patch | Fixed inter-round overlays and validated residual metrics; reject deformation artifacts |
| Decoder vintage | Diagnose terminal-channel/codebook mismatch | Versioned source evidence and a semantic gate; never remap RNA subtype labels merely to improve agreement |
| Environment mismatch | Environment-only child trial | Same scientific parameters, imports plus execution tests, explicit package/source identities |
| Segmentation change | Registered algorithm swap | Independent masks/assignment/count evidence and frozen evaluation policy; defer to SegmentationTrialSuite |
| Global-coordinate ambiguity | Diagnostic-only abstention | Retain valid local results; request authoritative geometry instead of inventing a mosaic |

## Remaining promotion guards

No automatic promotion is available yet. Still required are a validated Trial
record and artifact graph, explicit baseline selection, independent reviewer
permissions, deterministic ReviewBundle generation, held-out policy
qualification, and reproducible SpatialData/count export. Generated code also
requires external isolation; application-level path guards are not a sandbox.

MERFISH remains an early cross-assay contract fixture. Its full numerical route,
code/environment adaptation, segmentation algorithm replacement, and
MagentaBenchmark evaluation follow the first parameter loop.
