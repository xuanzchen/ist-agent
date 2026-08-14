# Adaptive iST Agent: Long-Term Product and Architecture Design

> **Status:** Current repository-level design baseline
>
> **Recorded:** 2026-08-14
>
> **Scope:** Product definition, scientific architecture, data contracts,
> evaluation strategy, and the intended role of existing prototypes
>
> **Implementation status:** Design only. Capabilities described here must not
> be presented as implemented until supported by executable evidence.

This document is the canonical durable design memory for the imaging-based
spatial transcriptomics (iST) agent. It supersedes the earlier workspace-level
architecture decision wherever that decision treated StarLoom or a fixed
deterministic workflow engine as the center of the final product. Legacy
subsystem documentation remains authoritative for those implementations, but
not for the final product architecture described here.

The earlier workspace domain survey and literature inventory remain important
research inputs. This document revises their agent boundary to support
controlled code generation, environment construction, metric development,
algorithm replacement, and independent result review. Primary resource links
are retained in Section 19 so this repository does not depend on an external
workspace document for its design authority.

## 1. North Star

The final product is not a chat interface for one pipeline and not a static
workflow compiler. It is an **adaptive scientific coding agent** for upstream
iST processing:

> Given raw iST data, experiment semantics, computational resources, and a
> scientific objective, the agent can reuse, compose, configure, implement,
> execute, inspect, and revise computational methods. It promotes a result only
> after deterministic evidence generation, independent review, held-out
> validation, and complete provenance; otherwise it rejects the candidate,
> requests human input, or abstains.

A traditional laboratory pipeline is one callable method and an important
baseline. It is not the architecture of the agent. The agent may also:

- modify parameters;
- replace an algorithm at a particular stage;
- write glue code, adapters, diagnostics, or a new candidate method;
- construct and lock a compatible environment;
- submit and recover cluster jobs;
- design exploratory metrics and visualizations;
- review numerical and image evidence;
- compare a candidate against a frozen baseline; and
- promote, reject, or abstain with an auditable explanation.

## 2. Product Boundary

### 2.1 In scope

The core scope starts with raw or minimally processed imaging data and ends
with spatially grounded molecular and cell artifacts:

1. acquisition inventory and experiment-semantics reconstruction;
2. raw-image validation and conversion;
3. illumination, background, deconvolution, and related preprocessing;
4. stitching, chromatic correction, and round registration;
5. spot or amplicon detection;
6. barcode or base decoding;
7. image- and transcript-informed cell segmentation;
8. transcript-to-cell assignment;
9. raw cell-by-gene count construction;
10. quantitative and visual QC at every stage;
11. reproducible export and Methods reporting; and
12. adaptive repair through parameter, algorithm, code, or environment trials.

### 2.2 Outside the core product

- The language model does not directly generate pixel values, spot
  coordinates, transcript calls, masks, counts, or QC measurements.
- Biological interpretation, cell-type annotation, differential expression,
  and downstream discovery are optional extensions, not the upstream core.
- A visually attractive output is not scientific validation.
- A successful process exit is not evidence that a scientific stage passed.
- Automatically generated code is never promoted merely because it runs.

## 3. Governing Principles

1. **Scientific facts come from programs and instruments.** Models may reason
   about supplied evidence, but all arrays, coordinates, metrics, and counts
   are computed by versioned executable code.
2. **Every change is a trial.** Parameters, code, algorithms, environments,
   manifests, and transforms are immutable inputs to a child attempt. Earlier
   results are never overwritten.
3. **Development and acceptance evidence are separated.** The agent may use
   development data to diagnose and improve a method, but promotion requires
   frozen criteria and held-out evidence.
4. **The builder and reviewer are separate roles.** The role that writes or
   selects a candidate cannot be its sole evaluator.
5. **Metrics are executable, versioned objects.** Their inputs, computation,
   direction, limitations, thresholds, and validation status are explicit.
6. **Visual review is standardized and reproducible.** Candidate and baseline
   use the same crops, projections, color scales, sampling policy, and render
   implementation.
7. **Raw sources are immutable.** Generated methods write only to isolated
   workspaces and derived-artifact stores.
8. **Uncertainty is a first-class result.** Inconclusive, human review, and
   unsupported are valid outcomes.
9. **Interoperability is tested, not assumed.** A store that round-trips in one
   library is not automatically compatible with independent readers.
10. **The conversation is not the provenance record.** A complete result must
    be reconstructable from persisted contracts and artifacts alone.

## 4. Data Architecture

No single existing format adequately represents raw cyclic acquisition,
derived spatial elements, adaptive trials, and execution provenance. The
system therefore composes existing standards into three related logical
objects. These names do not introduce three new file formats. The normative
standard mapping, dispositions, and compatibility gates are defined in
[Standards-First Architecture and Adapter Policy](STANDARDS_AND_ADAPTERS.md).

### 4.1 AcquisitionBundle

AcquisitionBundle preserves the semantics and identity of the measurement:

~~~text
AcquisitionBundle
|-- immutable native acquisition assets
|   +-- DAX plus companions, TIFF, OME-TIFF, or other qualified source formats
|-- canonical OME-Zarr image assets
|-- standards-backed semantic views
|   |-- source OME-XML or a validated OME metadata projection
|   |-- SpaceTx experiment, FOV, tile, round, channel, z, and codebook view
|   |-- REMBI / MITI / EMBL-EBI reporting profile
|   +-- MIFA source-to-annotation relationships where applicable
|-- import receipt
|   +-- measured, declared, inferred, unresolved, and incompatible facts
|-- source checksums
+-- RO-Crate-compatible dataset and artifact relationships
~~~

AcquisitionBundle is a composition profile, not a monolithic custom manifest.
OME carries a normalized microscopy-metadata view; immutable native metadata
remains authoritative for source facts that were not originally OME. SpaceTx
carries cyclic experiment and codebook semantics when they can be represented
losslessly; REMBI, MITI, and the EMBL-EBI spatial-transcriptomics
recommendations define metadata completeness; MIFA links reusable annotations
to their source images; and the import receipt records source fields,
projection, inference, unresolved ambiguity, and compatibility gaps. Agent
state, resources, artifact identity, and QC policy are not hidden inside a
fork of any of those standards.

Raw iST acquisition must not be forced into one SpatialData image. Current
SpatialData image models use c/y/x or c/z/y/x axes and do not natively encode
an imaging-round axis. A safe representation is an explicit collection of
acquisition images, organized by FOV and round, plus the standards-backed
semantic views and import receipt. Round identity must never be silently
flattened into channel names.

### 4.2 SpatialDataSnapshot

SpatialDataSnapshot is the primary analysis-state and public result object:

~~~text
SpatialDataSnapshot
|-- images: selected raw views and derived/registered images
|-- labels: 2D or 3D segmentation masks
|-- points: decoded transcripts with full per-molecule metadata
|-- shapes: cell boundaries, nuclei, tissue regions, and review ROIs
|-- tables: AnnData cell-by-gene matrices and annotations
+-- coordinate systems and transformations
~~~

SpatialData is preferred over AnnData as the top-level result because it keeps
images, masks, points, geometries, tables, and coordinate systems together.
AnnData remains essential as the table element and as an H5AD compatibility
export; it is not a competing whole-experiment representation.

SpatialData alone is not the provenance ledger. Its current model also does
not explicitly encode every producer-consumer relationship between elements.
Those relationships remain in the study ledger and artifact graph.

Each baseline or trial produces a new immutable logical snapshot or snapshot
delta. Large unchanged arrays may be content-addressed and reused internally.
A consolidated SpatialData Zarr store is generated only for an accepted
release or explicit interoperability test.

### 4.3 StudyLedger

StudyLedger is the operational and scientific memory:

~~~text
ISTStudy
|-- scientific_objective
|-- acquisition_bundle
|-- baseline_run
|-- hypotheses[]
|-- trials[]
|-- spatialdata_snapshots[]
|-- review_bundles[]
|-- decisions[]
+-- promoted_release
~~~

It records code commits, patches, environments, model weights, parameters,
seeds, resources, scheduler jobs, artifacts, metrics, renders, reviews,
decisions, and parent-child attempt relationships. Publication exports should
map this ledger to a Provenance Run Crate from the Workflow Run RO-Crate
profile where practical.

### 4.4 Canonical storage choices

| Object | Canonical representation | Notes |
|---|---|---|
| Immutable source acquisition | Native image files and required companions plus checksums | Never modified; source format and reader are explicit |
| Chunked acquisition images | Pinned, tested OME-Zarr version | Organized by manifest; do not adopt a release candidate format silently |
| Microscopy metadata | Immutable native metadata plus a validated OME-XML projection and REMBI/LiMi completeness profile | Preserve field-level origin and report missing fields without invention |
| Cyclic assay and codebook semantics | Valid SpaceTx view where lossless | Use official schemas and validators; report incompatibilities rather than forking the format |
| Study and multiplexed-tissue reporting | EMBL-EBI ST recommendations plus REMBI/MITI profile | Reporting requirements are not confused with array serialization |
| Annotation relationships | MIFA profile plus standard artifact identifiers | Links masks, shapes, points, and truth data to source images and methods |
| Decoded molecules | SpatialData Points backed by Parquet | Retain observed barcode, confidence, correction state, controls, and producer stage |
| Raster masks | SpatialData Labels / OME-Zarr labels | Integer instance labels |
| Cell and ROI geometry | SpatialData Shapes | Preserve source mask and algorithm identity in ledger |
| Cell-by-gene counts | AnnData inside SpatialData | Raw integer counts are canonical; H5AD is an export |
| Whole accepted result | SpatialData Zarr | Must pass independent read/reload checks |
| Run provenance | StudyLedger plus Workflow Run RO-Crate export | Conversation history is not required for reconstruction |

## 5. Adaptive Trial Model

The center of the system is the Trial, not a static pipeline plan.

~~~yaml
trial_id: trial-017
parent_run: baseline-001
hypothesis:
  statement: Round-dependent background causes excessive corrected barcodes.
  evidence_refs: [evidence-031, evidence-034]
  predicted_effect: Round-aware correction will reduce blank calls without losing exact calls.
intervention:
  type: algorithm_swap
  stage: background_correction
  baseline_method: states_filter_v1
  candidate_method: generated_rolling_ball_v1
evaluation:
  development_units: [fov_1, fov_2]
  held_out_units: [fov_4]
  primary_metrics: [blank_fdr, exact_decode_recall]
  guardrail_metrics: [registration_rmse_um, transcript_yield]
  review_protocol: decode-review-v1
budget:
  max_attempts: 3
  max_gpu_hours: 4
code_identity:
  git_commit: "..."
environment_identity:
  digest: "sha256:..."
decision: pending
~~~

### 5.1 Intervention classes

- **parameter_patch:** change typed parameters within declared or justified
  bounds;
- **algorithm_swap:** replace one compatible stage implementation;
- **code_patch:** repair or extend an existing implementation;
- **new_method:** implement a new candidate that satisfies a stage contract;
- **environment_repair:** change dependency resolution, runtime, or container
  without silently changing scientific parameters;
- **manifest_correction:** repair acquisition semantics only when supported by
  evidence and, for consequential ambiguity, human confirmation; and
- **diagnostic_only:** collect additional evidence without changing the
  scientific pipeline.

### 5.2 Promotion sequence

~~~text
Frozen baseline
    -> deterministic review bundle
    -> falsifiable diagnosis and prediction
    -> frozen TrialSpec and evaluation criteria
    -> isolated code/environment build
    -> contract, unit, and synthetic tests
    -> development FOV execution
    -> blinded numeric and visual review
    -> held-out FOV confirmation
    -> promote | reject | inconclusive | human_review
~~~

A candidate that improves one target metric but violates a protected metric is
not promoted. Rejected trials remain in the ledger as negative evidence.

### 5.3 Progressive opening of traditional pipelines

Traditional pipelines are first treated as coarse adapters. The agent opens a
pipeline only as far as the evidence requires:

1. execute the pipeline unchanged as the baseline;
2. collect stage-level artifacts and QC where available;
3. localize a failure to a stage;
4. use a supported override point when one exists;
5. otherwise write an adapter or replacement stage that consumes the frozen
   upstream artifact and satisfies the downstream contract; and
6. compare the candidate branch without rewriting or overwriting the original
   pipeline.

This allows useful work before every legacy pipeline has been decomposed into
fine-grained operators.

## 6. Method and Metric Registry

The registry contains four product classes:

1. coarse pipeline adapters;
2. fine-grained scientific methods/operators;
3. metrics and QC policies; and
4. deterministic renderers and evidence samplers.

A MethodRecord links existing discovery, execution, artifact, environment, and
qualification contracts. It does not duplicate a native CWL or Fractal
argument schema. It declares at minimum:

~~~text
identity and version
scientific stage
supported assays and dimensionality
input and output standard artifact profiles
coordinate-system and unit requirements
native executable contract and parameter schema, plus scientific safe bounds
environment and model-weight identity
resource estimator
determinism and seed behavior
QC hooks
known limitations
license and citation
validation status
~~~

A coarse adapter should expose a stable contract similar to:

~~~text
probe(input) -> CompatibilityReport
materialize_inputs(acquisition, config) -> AdapterInputs
plan(inputs, objective) -> RunPlan
build(environment_policy) -> BuildReceipt
run(plan) -> RunReference
status(run) -> RunState
collect(run) -> ArtifactDelta
to_spatialdata(artifacts) -> SpatialDataSnapshot
review_inputs(artifacts) -> EvidenceInputs
~~~

Generated methods must satisfy the same contracts as registered methods before
they can enter a real-data trial.

## 7. Evidence and Reviewer Architecture

### 7.1 ReviewBundle

~~~text
ReviewBundle
|-- metrics.parquet
|-- metric-specs/
|-- panels/
|-- panel-manifest.json
|-- sampling-manifest.json
|-- artifact-digests.json
|-- hidden A/B identity map
+-- reviewer-reports/
~~~

The evidence builder is deterministic. It selects review regions by a frozen
sampling policy rather than allowing the builder or reviewer to cherry-pick
favorable examples. A typical bundle includes:

- fixed anchor ROIs;
- median-quality cases;
- worst-decile cases for declared metrics;
- boundary and high-density cases; and
- seeded random cases.

Baseline and candidate use identical crops, z projections, channel mappings,
contrast windows, colors, overlay styles, and scale bars.

### 7.2 Stage-specific review panels

| Stage | Required evidence candidates |
|---|---|
| Inventory/raw QC | Expected-versus-observed acquisition grid, shapes, axes, focus, saturation, background, and round/channel distributions |
| Registration | Checkerboard, difference image, fiducial overlay, displacement field, local residual map, matched fraction, and RMSE |
| Spot detection | Raw crops with calls, threshold-response curves, SNR, density, localization residuals, and dense-region strata |
| Decoding | Bit-use heatmaps, exact/corrected/ambiguous fractions, blank/control behavior, barcode-distance distributions, and spatial density |
| Segmentation | Image/transcript/boundary overlays, touching-cell and sparse-cell crops, size distributions, nuclei-per-cell, fragmentation, and boundary assignment |
| Assignment | Assigned fraction, probability, boundary distance, extracellular patterns, and gene-specific spatial anomalies |
| Experiment level | Tissue integrity, dropped-image signatures, transcript-density gradients, FOV effects, TPC/TPA/TPN/FTC, FDR, SNR, MECR, and count concordance |

No single universal threshold is assumed. Thresholds can come from synthetic
truth, controls, assay-specific distributions, matched replicates, a frozen
laboratory baseline, or a preregistered benchmark policy.

### 7.3 Metric lifecycle

The agent may propose and implement new metrics, but metric discovery and
candidate acceptance are separate:

1. **Exploratory metric:** may guide diagnosis and the next experiment;
2. **Validated metric:** calibrated on synthetic truth, known injected faults,
   controls, or adjudicated annotations; and
3. **Frozen acceptance metric:** versioned and locked before it evaluates a
   held-out candidate.

Each MetricSpec records the scientific question, required inputs and units,
implementation identity, scope and strata, direction and interpretation,
reference distribution, acceptance policy, known gaming modes, and validation
status.

A metric invented after viewing a candidate cannot retrospectively establish
that candidate's success.

### 7.4 Reviewer roles

- **Visual Reviewer:** read-only and preferably A/B blinded; identifies visible
  failure patterns and requests additional evidence but does not invent
  numerical values.
- **Quantitative Reviewer:** applies frozen multi-metric criteria and reports
  improvement, degradation, equivalence, or insufficient evidence.
- **Reproducibility Auditor:** verifies that code, environment, inputs,
  parameters, artifacts, and evidence form a complete trace.
- **Human Reviewer:** resolves consequential experiment-semantic ambiguity,
  novel biology-dependent tradeoffs, exhausted retry budgets, and claims not
  supported by validated metrics.

## 8. Agent Roles and Permission Boundaries

The roles below are logical contracts. Magenta may realize them through the
main agent, restricted child agents, workflow workers, or external agent
backends.

| Role | Responsibility | Key restrictions |
|---|---|---|
| Investigator | Understand objective, interpret evidence, generate hypotheses, choose the next minimal experiment | Cannot manufacture results or bypass frozen gates |
| Data Curator | Build and validate the AcquisitionBundle and coordinate semantics | Cannot guess consequential missing facts silently |
| Method Developer | Write adapters, diagnostics, patches, or candidate methods in an isolated worktree | No write access to raw data or the frozen baseline |
| Environment Builder | Resolve, lock, build, and fingerprint runtimes | Does not make hidden scientific parameter changes |
| Executor | Submit, monitor, resume, cancel, and collect local or Slurm runs | Executes only validated TrialSpecs and records scheduler identity |
| Evidence Builder | Compute metrics and render standardized panels | Deterministic; cannot issue the final scientific decision |
| Reviewer | Perform blinded numeric and visual review | Read-only; cannot edit the candidate it reviews |
| Auditor | Verify provenance and release completeness | Fails closed on missing identities or artifacts |

The Magenta process-level tool allowlist is not a host security sandbox.
Generated-code execution therefore requires external isolation: a dedicated
worktree or workspace, read-only raw-data mounts, explicit output mounts,
resource quotas, controlled network access, and an environment or container
identified by a lock or digest.

## 9. Magenta Product Design

Magenta remains the sole high-level agent loop. The iST product is an HCP
package that adds domain knowledge, typed scientific tools, permission
profiles, and package-local launchers without copying HCP or creating a second
agent framework.

HCP is the Magenta assembly and product-exposure architecture. It is not an
iST data model, workflow language, or provenance schema. HCP products consume
and return references to the standard artifacts and profiles defined in the
standards policy rather than translating them into an HCP-specific scientific
format.

### 9.1 Proposed package layout

~~~text
MagentaPackages/iST/
|-- package.toml
|-- system-prompt/
|-- skills/
|   |-- ist-data-semantics/
|   |-- assay-and-codebook-reasoning/
|   |-- adaptive-workflow-design/
|   |-- image-qc-review/
|   |-- metric-design-and-validation/
|   +-- reproducible-method-development/
|-- tools/
|   |-- ist-data/
|   |-- ist-method-registry/
|   |-- ist-trial/
|   |-- ist-evidence/
|   +-- ist-environment/
+-- profiles/
    |-- operator/
    |-- developer/
    |-- reviewer/
    +-- benchmark/
~~~

The actual schema-v2 package must follow the HCP-isomorphic MagentaPackages
layout, with one HcpServer.ts per module and one HcpMagnet.ts per selected
source. All paths must be relocatable and resolved relative to package content.

### 9.2 Tool surfaces

| Tool | Core actions |
|---|---|
| ist_data | inspect, ingest, validate, query, crop, render, export |
| ist_method_registry | list, describe, compatibility, validate_spec, register_candidate |
| ist_trial | create, build, submit, status, collect, compare, promote, reject |
| ist_evidence | compute_metrics, render_bundle, blind_bundle, apply_policy, export_review |
| ist_environment | preflight, resolve, build, verify, fingerprint |

Long-running work must be asynchronous: submission returns a run identifier,
and later calls retrieve status and evidence. HCP tools expose the stable
surface; Slurm scripts, partitions, paths, and environment locations remain
site policy outside the relocatable package.

### 9.3 Coding-agent backends

Magenta already supplies repository-aware coding tools and multi-agent
workflows, so the first implementation should use Magenta as the default
coding backend instead of nesting another coding product unnecessarily.
The long-term interface may support:

~~~text
CodingBackend
|-- MagentaBackend
|-- ClaudeCodeBackend
|-- CodexBackend
+-- LocalAgentBackend
~~~

Every backend receives the same bounded DevelopmentTask, workspace policy,
tests, resource budget, and output contract. Backend identity, model, prompt,
tool policy, and generated patch are part of the trial record.

### 9.4 Profiles

- **operator:** validated methods only; no generated-code promotion;
- **developer:** isolated code and environment construction plus trial creation;
- **reviewer:** read-only evidence access with blinded candidate identity; and
- **benchmark:** frozen subject and tools, hidden labels, explicit budget, and
  benchmark-owned verification.

## 10. Environment, Execution, and Provenance

Each tool family may use a different locked runtime. A single shared Python
environment is not a design goal.

An EnvironmentSpec and resulting EnvironmentReceipt record:

- source manifest and lockfile;
- platform and architecture;
- language runtimes and system-library versions;
- CUDA and model-weight requirements;
- package source and build commit;
- container or environment digest;
- build logs and verification commands; and
- whether the runtime is development-only or promotion-approved.

Supported implementations may include Pixi, UV, conda-lock/micromamba, and OCI
images converted to Apptainer SIF according to site policy. Production runs use
an immutable or verified environment. Environment creation occurs in an
explicit build action, never as an undocumented side effect of a scientific
run.

The execution layer supports local tiny fixtures and asynchronous Slurm jobs.
Resource preflight estimates memory, GPU, scratch, and wall time before
submission. Job lifecycle and scientific outcome are distinct: a completed job
can still produce a rejected scientific result.

## 11. Existing Domain Resources

The system should reuse the field rather than rebuild it. Integration depth is
earned by a concrete use case; not every resource becomes a hard dependency.

| Layer | Candidate resources | Intended use |
|---|---|---|
| Reporting and metadata | EMBL-EBI ST guidance, REMBI, MITI, MIFA, OME-XML, QUAREP-LiMi | Study, sample, acquisition, annotation, calibration, and deposition profiles |
| Acquisition and raw decoding | SpaceTx/starfish, PIPEFISH, STARfinder, laboratory STATES pipeline | Manifest concepts, coarse adapters, official/reference baselines, and raw-to-transcript methods |
| Spatial representation and import | SpatialData, spatialdata-io | Primary derived-data model and technology readers |
| Generic OME-Zarr image tasks | Fractal, Big-FISH | Conversion, preprocessing, registration, spot-detection primitives, and task-contract examples |
| Portable bioimage models | BioImage.IO specification and Model Zoo | Model and weight identity, axes, preprocessing/postprocessing, test tensors, and portable inference contracts |
| Segmentation and assignment | Sopa, SPArrOW, Cellpose, StarDist, Baysor, ComSeg, Proseg | Candidate adapters, patching/merging, transcript aggregation, and algorithm replacement |
| Experiment-level QC | PIPEFISH QC, MerQuaCo, SpatialQM, SpatialQC, MultiQC | Metric implementations, failure signatures, reference distributions, and reports |
| Visualization | napari-spatialdata, spatialdata-plot, Vitessce, Sopa exporters | Interactive exploration, deterministic renders, and shareable review artifacts |
| Provenance and reproducibility | Workflow Run RO-Crate, Pixi/UV, Apptainer | Run packaging, locks, environment identity, and HPC portability |

Important resource boundaries:

- SpaceTx is an acquisition-semantics and compatibility source; it is not the
  sole internal data store and its official schemas must not be silently
  forked.
- REMBI and MITI are reporting requirements rather than pixel-storage formats;
  MIFA describes annotations and their source relationships.
- SpatialData is the primary derived spatial object; it is not by itself the
  trial or provenance database.
- Sopa and SPArrOW start primarily from images plus decoded transcripts; they
  complement rather than replace raw cyclic decoding pipelines.
- Fractal offers useful OME-Zarr tasks and task-design patterns; adopting the
  entire Fractal platform is optional.
- BioImage.IO can describe a model and its executable tensor contract; it does
  not establish assay suitability or replace iST qualification evidence.
- SpatialQM and MerQuaCo metrics are evidence sources, not universal fixed
  thresholds for every assay and tissue.

## 12. Disposition of Existing Work

Existing work is evidence and implementation material, not a constraint on the
new architecture.

### 12.1 Laboratory STATES pipeline

- First coarse MethodAdapter and expert-configured baseline.
- First real end-to-end acceptance dataset.
- Source of assay semantics, stage boundaries, known failure modes, and
  expected laboratory outputs.
- Not the definition of the generic agent.

### 12.2 StarLoom

Potentially reusable assets include artifact identity, digests, validation,
task lifecycle, dependency resolution, execution receipts, and provenance
primitives. Its current API, registry, planner, and directory structure are
replaceable if they do not serve the trial-centered design.

StarLoom's locally implemented registration, detection, and decoding routes are
valuable candidate methods and test cases. They must compete against baselines
through the same evidence gates; being locally written does not make them the
default production route.

### 12.3 cellseg-benchmark

This becomes a **SegmentationTrialSuite**, not a separate general agent. It can
contribute:

- segmentation and assignment method adapters;
- compatible public and laboratory datasets;
- reference, synthetic, and reference-free metrics;
- standardized visual review panels;
- held-out algorithm-selection tasks; and
- calibration evidence for promoting a segmentation metric or method.

Ordinary processing should not run a full benchmark unless QC or the user goal
justifies a method comparison.

### 12.4 Existing outputs and exploratory probes

Historical five-FOV outputs, old routes, and attic probes can serve as
regression fixtures, failure-corpus examples, diagnostic signatures,
ReviewBundle fixtures, and benchmark adaptation tasks.

They do not prove completion or quality of a newer formal route. Every claimed
result must be tied to its actual acquisition, algorithm, configuration,
environment, and artifact identity.

### 12.5 MERFISH mouse-liver data asset

The public MERFISH mouse-liver study is the selected second-assay asset. Its
native raw mirror, publisher-derived MERlin outputs, normalized silver
reference, and physical benchmark package are separate data layers with one
declared lineage. They must not be conflated or counted as independent
cohorts.

It contributes three distinct forms of evidence:

- unorganized DAX acquisitions and native metadata for inventory,
  semantics-reconstruction, OME projection, and SpaceTx adapter tests;
- a published MERlin configuration as the frozen traditional baseline; and
- 526 labeled FOVs with buffered spatial splits for silver-reference
  evaluation, subject to the documented label and single-specimen limits.

The normalized package contains automated 2D cell boundaries and
MERlin-derived transcripts and assignments. It is not manual or true 3D cell
ground truth. The authoritative layer definitions, current site resolutions,
lineage confidence, and leakage policy are recorded in
[Dataset Roles and MERFISH Liver Lineage](DATASET_STRATEGY.md).

### 12.6 Magenta references

- Cardiomni provides useful patterns for locked environments, read-only visual
  inspection, structured evidence, and gold-blind evaluation.
- AutOmicScience provides useful patterns for code discipline,
  reproducibility, and publication-figure review.
- MagentaBenchmark provides the frozen subject/backend/budget/evidence
  protocol for evaluating the eventual agent.
- Magenta remains the agent loop; the iST package supplies domain behavior.

## 13. First Complete Vertical Slice

The first implementation milestone must demonstrate the whole adaptive loop on
a narrow scientific scope, not merely expose many tools.

### 13.1 STATES MVP

1. Build a validated AcquisitionBundle from a STATES dataset.
2. Execute the traditional STATES pipeline through a coarse adapter.
3. Convert the baseline result to a SpatialDataSnapshot.
4. Generate deterministic registration, detection, decoding, segmentation,
   assignment, and experiment-level ReviewBundles.
5. Complete one bounded parameter-adaptation task.
6. Complete one generated-code or code-repair task.
7. Complete one segmentation algorithm-replacement task using the
   SegmentationTrialSuite.
8. Use an independent blinded reviewer and held-out FOV for promotion.
9. Export accepted SpatialData, raw AnnData counts, QC, Methods, and provenance.
10. Demonstrate explicit abstention on at least one underdetermined case.

### 13.2 MERFISH pressure test

Use a development-only MERFISH raw FOV during the initial standards crosswalk
so acquisition contracts are not silently specialized to STATES. After the
STATES loop closes, execute the selected mouse-liver run through a justified
MERlin, SpaceTx/starfish, or other reference adapter and produce the same
accepted output and evidence classes as the STATES route.

The full route must test native DAX ingest, semantics reconstruction,
registration, preprocessing, decoding, segmentation, assignment, SpatialData
export, and independent review. It must compare against the frozen MERlin
baseline and use the buffered spatial split without exposing protected test
labels to the builder. Its purpose is to reveal which contracts are genuinely
shared and which were STATES-only assumptions. Cross-assay claims require both
complete routes; broad assay-independence claims require later evidence beyond
this one MERFISH lineage.

## 14. Evaluation and Publication Design

### 14.1 Proposed paper position

> **An evidence-gated coding agent for adaptive upstream processing of
> imaging-based spatial transcriptomics**

The central contribution is not a new spot detector and not an LLM that emits
shell commands. It is a reproducible system in which an agent can reuse,
compose, modify, and implement methods, yet code and algorithm changes enter a
scientific result only through isolated trials, independent evidence, held-out
review, and explicit promotion.

### 14.2 Benchmark unit: AdaptationTask

An AdaptationTask contains:

~~~text
frozen starting workspace
dataset or fixture
scientific objective
hidden fault or domain shift when applicable
allowed resources and budget
protected metrics
acceptable outcomes, including abstention
benchmark-owned verifier
~~~

Task families include acquisition/schema interpretation, parameter adaptation,
algorithm selection or replacement, code diagnosis and repair, environment
construction and repair, scientific silent-failure detection, visual evidence
interpretation, and justified stopping or abstention.

### 14.3 Experimental conditions

1. frozen expert pipeline;
2. general coding agent without the iST package;
3. iST agent without an independent reviewer;
4. full evidence-gated iST agent; and
5. human expert or expert-assisted reference where the study design supports
   it.

### 14.4 Primary endpoints

- valid promoted-solution rate;
- false-promotion and false-repair rate;
- protected scientific metric degradation;
- held-out FOV and assay generalization;
- known-fault detection and diagnosis accuracy;
- stop and abstention compliance;
- provenance and evidence completeness; and
- reproducibility of accepted artifacts.

Secondary endpoints include wall time, peak memory, GPU hours, storage, model
tokens, monetary cost, retry count, and active human intervention. Claims of
human-time reduction require an independently designed user study and must not
be inferred from the system author's experience.

## 15. Implementation Sequence

1. Complete the standards matrix and field-level crosswalks for one small
   STATES acquisition and one development-only MERFISH raw acquisition;
   classify every mapping as adopt, profile, adapt, extend, or defer.
2. Pin candidate versions and implement compatibility probes for native-source
   ingest, OME projection, SpaceTx, OME-Zarr, SpatialData, AnnData, metadata
   completeness, tool invocation, and Provenance Run RO-Crate.
3. Define only the profile constraints and agent-specific Trial, Metric,
   Review, EnvironmentReceipt, and PromotionDecision fields that remain
   uncovered by those standards.
4. Define eight to twelve STATES adaptation scenarios with acceptance criteria
   and held-out units.
5. Implement minimal AcquisitionBundle composition and SpatialDataSnapshot
   profile validation.
6. Create a minimal loadable Magenta iST package with operator, developer, and
   reviewer profiles.
7. Wrap the traditional STATES route as the first coarse adapter.
8. Implement deterministic evidence generation for the first required stages.
9. Close baseline execution and accepted SpatialData export.
10. Add isolated code/environment trials and independent review.
11. Convert cellseg-benchmark into the SegmentationTrialSuite interface.
12. Run parameter, code, algorithm, environment, and abstention tasks through
    the complete loop.
13. Close the MERFISH raw-to-SpatialData route and pressure-test shared
    abstractions against its frozen MERlin baseline and silver reference.
14. Evaluate the frozen agent through MagentaBenchmark.
15. Only then decide which StarLoom components should be retained, rewritten,
    split into a public runtime, or retired.

## 16. Non-Negotiable Promotion Guards

- Raw acquisition assets are read-only.
- A baseline artifact is never overwritten by a retry or candidate.
- Every candidate has a code and environment identity.
- A scientific run starts only from a validated TrialSpec.
- Success criteria and protected metrics are frozen before held-out execution.
- Development and held-out units cannot silently overlap.
- The reviewer cannot edit the candidate under review.
- Visual review uses deterministic sampling and render manifests.
- The agent cannot relax a guard solely to increase transcript or cell yield.
- Newly invented metrics cannot retrospectively validate the candidate that
  motivated them.
- Infrastructure success and scientific acceptance are separate states.
- Missing units, ambiguous transforms, inconsistent codebooks, or incomplete
  provenance fail closed.
- Retry and compute budgets are finite and persisted.
- Reject, inconclusive, human review, and unsupported remain legitimate
  terminal outcomes.

## 17. Open Design Decisions

These questions remain intentionally unresolved until the first vertical slice
provides evidence:

1. Whether the deterministic runtime should remain a renamed/refactored
   StarLoom repository, become a smaller new public engine, or be split into
   libraries and package-local launchers.
2. Which workflow backend should be preferred for newly generated fine-grained
   workflows; adapters must remain backend-neutral initially.
3. Whether OME-Zarr assets should be consolidated per experiment, per FOV, or
   per immutable stage for the first production-scale dataset.
4. Which SpatialData and OME-NGFF versions provide the required independent
   reader compatibility on the target cluster.
5. Which content-addressed subset of the MERFISH buffered training FOVs should
   become the public standards and continuous-integration fixture.
6. Which metrics can be promoted from exploratory to acceptance status for
   each assay and tissue.
7. Which actions may be automatically promoted in an operator profile and
   which always require a human scientific gate.
8. Which exact standard and library versions pass the required cross-reader
   probes, and which fields remain genuinely unrepresentable without an iST
   profile extension.

These are open decisions, not invitations to hide assumptions. Each should be
closed by an explicit design record backed by a fixture, experiment, or
compatibility test.

## 18. Durable Summary

The product center is an **ISTStudy governed by an evidence-gated trial loop**.
An AcquisitionBundle composes OME, SpaceTx, REMBI/MITI/MIFA, and archive
profiles instead of inventing a monolithic experiment format; SpatialData is
the primary derived spatial object with AnnData as its count table;
traditional pipelines are callable baselines; Magenta and restricted coding
workers may create parameter, algorithm, code, and environment candidates;
deterministic evidence builders and independent blinded reviewers decide
whether a held-out trial is promoted; and every accepted result is released
with Workflow Run RO-Crate-compatible executable provenance plus the minimal
iST trial extension.

## 19. Primary Resource Links

- [Standards-first architecture and adapter policy](STANDARDS_AND_ADAPTERS.md)
- [Dataset roles and MERFISH liver lineage](DATASET_STRATEGY.md)
- [EMBL-EBI spatial transcriptomics metadata](https://www.ebi.ac.uk/spatial-transcriptomics/metadata)
- [BioImage Archive ST submission guidance](https://www.ebi.ac.uk/bioimage-archive/help-submit-ST/)
- [REMBI](https://www.nature.com/articles/s41592-021-01166-8)
- [MITI](https://www.miti-consortium.org/)
- [MIFA model reference](https://www.ebi.ac.uk/bioimage-archive/mifa-model-reference/)
- [OME Data Model and OME-XML](https://ome-model.readthedocs.io/en/latest/)
- [SpatialData documentation](https://spatialdata.scverse.org/)
- [SpatialData design document](https://spatialdata.scverse.org/en/stable/design_doc.html)
- [spatialdata-io](https://spatialdata.scverse.org/projects/io/en/stable/)
- [napari-spatialdata](https://spatialdata.scverse.org/projects/napari/en/stable/)
- [OME-NGFF specification](https://ngff-spec.readthedocs.io/en/latest/)
- [SpaceTx format](https://spacetx-starfish.readthedocs.io/en/latest/help_and_reference/spacetx-format/SpaceTxFormat/index.html)
- [SpaceTx JSON Schema validation](https://spacetx-starfish.readthedocs.io/en/latest/help_and_reference/spacetx-format/Validation/index.html)
- [starfish](https://github.com/spacetx/starfish)
- [PIPEFISH paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC10504669/)
- [Sopa paper](https://www.nature.com/articles/s41467-024-48981-z)
- [SPArrOW documentation](https://sparrow-pipeline.readthedocs.io/en/latest/)
- [Fractal Analytics Platform](https://fractal-analytics-platform.github.io/)
- [BioImage.IO specification](https://bioimage-io.github.io/spec-bioimage-io/latest/)
- [CWL specification](https://www.commonwl.org/specification/)
- [Bioschemas profiles](https://bioschemas.org/profiles/)
- [MerQuaCo](https://merquaco.readthedocs.io/en/latest/)
- [SpatialQM study](https://pmc.ncbi.nlm.nih.gov/articles/PMC13368583/)
- [Workflow Run RO-Crate](https://www.researchobject.org/workflow-run-crate/)
- [Apptainer](https://apptainer.org/)
