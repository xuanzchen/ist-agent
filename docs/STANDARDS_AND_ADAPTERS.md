# Standards-First Architecture and Adapter Policy

> **Status:** Architecture decision and implementation gate
>
> **Recorded:** 2026-08-14
>
> **Scope:** Data standards, metadata profiles, executable tool contracts,
> provenance, and the minimum agent-specific extensions required by iST Agent

## 1. Decision

iST Agent will not define a monolithic proprietary experiment schema. It will
compose existing community standards at their native boundaries and add a
small, versioned extension only for adaptive-trial semantics that the domain
standards do not represent.

`AcquisitionBundle`, `SpatialDataSnapshot`, and `StudyLedger` are logical
product objects. They are not new storage formats:

- an `AcquisitionBundle` is a standards-backed assembly of immutable source
  files, microscopy metadata, cyclic-assay semantics, working image assets,
  and an import receipt;
- a `SpatialDataSnapshot` is a constrained SpatialData object with explicit
  iST conformance rules; and
- a `StudyLedger` is an operational database whose portable release form is a
  Workflow Run RO-Crate profile plus a minimal iST trial extension.

The first implementation milestone is therefore a standards crosswalk and a
set of executable compatibility probes. Custom schemas are allowed only after
the probes demonstrate a real uncovered requirement.

## 2. Why One Schema Is the Wrong Abstraction

The word "schema" refers to several different contracts in this system:

1. **Reporting requirements** specify which scientific metadata must be
   supplied, but may not define a serialization. REMBI and MITI belong here.
2. **File and array schemas** specify how pixels, labels, tables, and metadata
   are encoded. OME-XML, OME-NGFF, AnnData, and Parquet belong here.
3. **Spatial object models** specify how images, labels, points, shapes,
   tables, coordinate systems, and transforms are assembled. SpatialData
   belongs here.
4. **Executable contracts** specify how software inputs, outputs, parameters,
   resources, and runtimes are invoked. CWL and Fractal task manifests belong
   here.
5. **Provenance and decision contracts** specify what ran, what it consumed
   and produced, and why a candidate was accepted or rejected. Workflow Run
   RO-Crate covers execution provenance; adaptive scientific decisions require
   a small extension.

Combining these layers into one manifest would duplicate mature standards,
lose their validators and readers, and make every external tool require a
custom adapter.

## 3. Disposition Vocabulary

Every candidate standard receives one of these dispositions:

- **Adopt:** read and write the native standard and use its official validator
  where one exists.
- **Profile:** use the standard with additional required fields or invariants,
  without forking its syntax.
- **Adapt:** preserve an import/export view because the standard is valuable
  for interoperability but is not the canonical internal representation.
- **Extend:** define only the concepts not represented by an adopted standard;
  link extension fields to the standard entities they qualify.
- **Defer:** keep out of the first vertical slice until a concrete use case
  justifies the dependency.

## 4. Standards Matrix

| Concern | Standard or ecosystem contract | Disposition | iST Agent use | Important boundary |
|---|---|---|---|---|
| Spatial-transcriptomics deposition | EMBL-EBI spatial-transcriptomics metadata recommendations and BioImage Archive submission model | Profile and external acceptance target | Required sample, slide, assay, analysis, image, transcript, segmentation, panel, and source-annotation metadata | EMBL-EBI states that a shared ST metadata standard is still being established; these recommendations are not yet a frozen universal schema |
| Cross-omics study structure | ISA Abstract Model and ISA-JSON | Adapt/defer for the first vertical slice | Investigation, Study, Assay, protocol, sample-to-data, ontology, and cross-modality interchange when a source repository or project already uses ISA | Do not introduce a second mandatory study graph before the REMBI/BioImage Archive crosswalk proves that it adds information or interoperability |
| Biological-image reporting | REMBI | Profile | Study, biological material, specimen, image acquisition, image data, and analyzed-data completeness | REMBI specifies information content and explicitly distinguishes it from a serialization model |
| Highly multiplexed tissue imaging | MITI | Profile | Multiplexed-image, specimen, channel, antibody/probe, processing, and derived-data reporting requirements where applicable | It complements cyclic transcript assay semantics; it does not replace SpaceTx or OME |
| Bioimage annotations | MIFA | Adopt/profile | Annotation type, method, criteria, coverage, confidence, source image, transforms, authorship, and versioning for masks, polygons, points, and benchmark truth | It describes reusable annotations, not the pixel encoding itself |
| Microscope and image-acquisition metadata | OME Data Model, OME-XML, and OME-TIFF | Adopt for native OME input; adapt as a validated projection for other native formats | Parse native metadata, retain the original acquisition and companions, and expose dimensions, physical sizes, channels, instruments, settings, and ROIs through OME where representable | OME projection does not replace DAX, vendor metadata, or other native sources; never rewrite the only raw copy or invent missing instrument metadata |
| Light-microscopy calibration and QC metadata | QUAREP-LiMi / LiMi-Model | Profile when available | Instrument-performance and calibration facts relevant to registration, focus, illumination, and resolution | Not all laboratory acquisitions will contain these measurements; absence remains explicit |
| Cyclic iST experiment and codebook semantics | SpaceTx JSON schemas and starfish validation | Adopt for native SpaceTx input; adapt as a lossless interoperability view otherwise | Experiment, FOV, round, channel, z-plane, tile coordinates, auxiliary images, codebook, and control semantics | Do not fork the SpaceTx schemas or hide unrelated agent state in `extras`; semantics that cannot round-trip are reported as a capability gap |
| Chunked image and label storage | Pinned stable OME-NGFF/OME-Zarr | Adopt | Multiscale arrays, named axes, physical units, coordinate transforms, and integer label images | Version support is tested; release candidates are not silently promoted; raw cyclic rounds are not flattened into channels merely to fit a reader |
| Derived spatial result | SpatialData on-disk and in-memory model | Adopt/profile | Images, labels, transcript points, cell shapes, AnnData tables, coordinate systems, and transformations | Current SpatialData images support `cyx` and `czyx`, not a native round axis, and elements are not all linked by explicit producer/source relationships |
| Cell-by-gene and annotation tables | AnnData on-disk specification | Adopt/profile | Tables within SpatialData plus H5AD compatibility export | The iST profile additionally requires preserved raw integer counts, stable observation/feature identifiers, and explicit normalization provenance |
| Large point and geometry tables | Parquet and the formats selected by SpatialData | Adopt through SpatialData | Decoded molecules, per-point attributes, cell boundaries, and ROIs | Column meanings, units, coordinate systems, and categorical domains still require an iST profile |
| Command-line scientific tools | CWL CommandLineTool | Adapt/support | Portable invocation contract for CLI pipelines and compatible generated tools; direct reuse of CWL-native resources such as PIPEFISH | CWL describes execution, not scientific validity, review policy, or promotion authority |
| OME-Zarr processing tasks | Fractal task manifest and task API | Adapt/support | Reuse compatible image-conversion, registration, preprocessing, and segmentation tasks and their generated argument schemas | Fractal is optimized for OME-Zarr tasks; adopting the full platform is not required |
| Portable bioimage models | BioImage.IO resource description specification | Adopt/profile when a model can conform | Model identity, version, weights, inputs, outputs, axes, preprocessing, postprocessing, test tensors, license, and citation | A model description is not evidence that the model is suitable for a particular assay; iST qualification and held-out review remain separate |
| Tool discovery and publication metadata | Bioschemas ComputationalTool, ComputationalWorkflow, and FormalParameter | Export/profile | Machine-readable software identity, citation, license, operations, inputs, and outputs | Discovery metadata does not replace an executable wrapper |
| Workflow and process provenance | RO-Crate plus Workflow Run and Provenance Run profiles | Adopt/profile | Inputs, outputs, tool and step executions, intermediate artifacts, code, configuration, and runtime environment | Trial hypotheses, blinded reviews, metric lifecycle, and promotion decisions require a linked iST extension |
| Runtime identity | Lockfiles, OCI image digests, and Apptainer SIF fingerprints | Adopt | Rebuildable environments and content-addressed promotion identities | A mutable tag or environment name is not an identity |
| iST scientific QC | PIPEFISH, MerQuaCo, SpatialQM, QUAREP-LiMi, and assay controls | Reuse definitions; extend representation | Metric implementations, definitions, units, directions, failure signatures, and reference policies | There is no single mature machine-readable schema or universal threshold set for all iST assays and tissues |
| Magenta tool exposure | Harness Component Protocol | Adopt as host architecture only | Assemble iST skills, tools, resources, profiles, and runtimes into the Magenta session | HCP is not a scientific data schema, workflow provenance format, or replacement for the standards above |

### 4.1 Field-Ownership Crosswalk

The profile must assign one primary owner to each fact. Other representations
reference that owner or provide a validated projection; they do not create a
second independent value.

| Scientific fact or object | Primary owner | iST profile delta |
|---|---|---|
| Investigation, study, people, publications, and assay grouping | REMBI/BioImage Archive profile; ISA-JSON import/export when needed | Stable identifiers and explicit links between repository records |
| Biosample, specimen, tissue section, slide, treatment, and preparation | REMBI/MITI/EMBL-EBI profile | Required/conditional fields for imaging-based ST and controlled-vocabulary policy |
| Microscope, objective, detector, illumination, acquisition settings, and original channel metadata | Immutable native metadata; OME-XML is the normalized projection; LiMi-Model applies where available | Field-level source pointer, projection status, and completeness state for missing or inferred facts |
| Source pixels and planes | Immutable native acquisition assets, including required companions | Checksum, media type, source URI, reader identity, grouping rule, and read-only policy |
| FOV, imaging round, assay channel, z-plane, tile index, and codebook | SpaceTx view | Lossless-conversion status and links to OME image assets |
| Probe panel, barcode, targets, blanks, and controls | SpaceTx codebook plus EMBL-EBI panel requirements | Probe sequence and control-role constraints only where the upstream standard lacks them |
| Pixel/voxel size, physical units, multiscales, and array-to-physical transform | OME-XML and OME-NGFF | Cross-source agreement checks and an explicit conflict state |
| Inter-image registration and named analysis coordinate systems | SpatialData/OME-NGFF transformations | Transform producer, uncertainty, landmark set, and validation evidence in the ledger |
| Source-image-to-mask, polygon, point, or truth relationship | MIFA plus OME-NGFF label source where applicable | Standard artifact identifiers and producer execution reference |
| Decoded transcript location and attributes | SpatialData Points | Required columns for target, observed code, confidence, correction/control state, units, and producer artifact |
| Nuclear/cell instance mask | SpatialData Labels and OME-NGFF labels | Region type, instance-ID rules, background value, and source/producer references |
| Cell boundary, tissue region, and review ROI | SpatialData Shapes | Region type, stable instance ID, and raster/vector consistency evidence |
| Raw cell-by-gene matrix and cell annotations | AnnData table within SpatialData | Integer-count invariant, stable cell/feature IDs, assignment method, and normalization state |
| CLI or image-task parameters and outputs | CWL or Fractal native contract | Scientific stage, supported assay, safe bounds, and artifact-profile qualification |
| Learned model tensor contract and weights | BioImage.IO description | Assay qualification, immutable trial identity, and held-out evidence reference |
| Tool and step execution, inputs, outputs, code, and runtime | Provenance Run RO-Crate | Cluster job identity and links to content-addressed artifacts |
| Hypothesis, intervention, metric policy, blind, review, budget, and decision | iST TrialCrate extension | Entire record is custom but references the standard entities above |

## 5. Canonical Composition

### 5.1 AcquisitionBundle

An AcquisitionBundle is a logical profile with independently valid parts:

~~~text
AcquisitionBundle
|-- immutable source files and checksums
|   +-- DAX plus companions, TIFF, OME-TIFF, or another qualified native format
|-- source microscopy metadata
|   +-- native metadata plus a validated OME-XML projection and completeness mapping
|-- cyclic-assay view
|   +-- valid SpaceTx experiment, manifests, FOVs, tiles, and codebook when lossless
|-- working image assets
|   +-- pinned OME-Zarr groups organized without erasing round identity
|-- dataset and file relationships
|   +-- RO-Crate-compatible identifiers and MIFA source/annotation links
+-- import receipt
    +-- validators, versions, inferred facts, unresolved facts, and compatibility gaps
~~~

No file is declared canonical merely because the agent generated it. Source
facts retain one of four states: `measured`, `declared`, `inferred`, or
`unresolved`. The state and its evidence belong in the import receipt or
ledger, not in a silent extension of OME or SpaceTx.

A SpaceTx view is required when the source is natively SpaceTx or when the
conversion is lossless. If an acquisition uses semantics that SpaceTx cannot
represent without distortion, the original metadata remain authoritative and
the incompatibility is explicit. The project may later propose a narrowly
scoped SpaceTx extension, but only with concrete fixtures and an upstream
interoperability discussion.

### 5.2 SpatialDataSnapshot

The derived result is a SpatialData profile, not a parallel custom object
format:

~~~text
SpatialDataSnapshot
|-- images: selected source views and derived registered images
|-- labels: nuclear and cell instance masks
|-- points: decoded transcripts with required iST columns
|-- shapes: cell boundaries, tissue regions, and review ROIs
|-- tables: AnnData raw count matrices and annotations
+-- coordinate systems and transformations
~~~

The initial iST profile will specify only constraints missing from SpatialData,
such as required transcript columns, stable identifiers, physical units,
control and correction state, source artifact references, raw-count
invariants, and release-level validation. It will not redefine SpatialData's
on-disk layout.

Raw cyclic acquisitions remain outside this snapshot unless represented as a
collection of separate, semantically named image elements. A round axis must
not be encoded as ordinary channels simply to satisfy SpatialData's current
image-axis restrictions.

### 5.3 TrialCrate and StudyLedger

Each baseline and child trial produces a portable `TrialCrate` conforming as
far as possible to Provenance Run RO-Crate. Standard entities identify the
workflow or tools, executions, inputs, outputs, intermediate artifacts,
configuration, code, and environment.

The following concepts are genuine iST Agent extensions because existing data
and workflow standards do not define their scientific decision semantics:

- falsifiable hypothesis and predicted effect;
- parent baseline or trial and intervention class;
- development and held-out evaluation units;
- primary, guardrail, exploratory, and protected metrics;
- deterministic visual sampling and render protocol;
- blinded reviewer assignment and report;
- retry and compute budget;
- promotion, rejection, inconclusive, human-review, or unsupported decision;
  and
- the evidence references and policy version that justify the decision.

These extension records reference standard artifact and execution identifiers.
They do not copy pixel metadata, codebooks, tool arguments, or environment
descriptions already represented elsewhere.

## 6. Tool Contract Policy

`MethodRecord` replaces the idea that every method needs a new all-purpose
`MethodSpec` schema. It is an index that links existing contracts:

~~~text
MethodRecord
|-- discovery metadata: Bioschemas / citation / license
|-- executable contract: CWL, Fractal manifest entry, package API, or CLI adapter
|-- artifact profiles: accepted standard input and output profiles
|-- model contract: BioImage.IO description and immutable weight identity when applicable
|-- environment identity: lockfile and/or immutable image digest
|-- scientific qualification: stage, supported assays, dimensionality, limits
+-- evidence hooks: deterministic metrics and render protocols
~~~

For a CWL- or Fractal-native tool, argument types and defaults come from the
native contract. iST Agent adds only stage qualification, scientific bounds,
artifact-profile requirements, resource policy, and validation status. For a
legacy pipeline without a machine-readable interface, the adapter may define a
small generated JSON Schema, but it must be treated as adapter metadata rather
than a new community data standard.

HCP exposes these capabilities to Magenta. It does not wrap every scientific
program into a new HCP-specific data representation.

## 7. Required Compatibility Probes

Architecture claims become implementation facts only after the following
small, scheduler-safe probes pass:

1. **Native-source and OME projection probe:** read one tiny DAX acquisition
   with its required companions and one tiny OME-TIFF; preserve source
   checksums, create or retain an OME metadata view with field provenance, and
   report missing fields without invention.
2. **SpaceTx probe:** validate a synthetic cyclic acquisition with the
   official SpaceTx JSON schemas and load it through starfish.
3. **OME-Zarr probe:** write a pinned-version multiscale image, transforms,
   and label image; read and verify it with at least two independent consumers.
4. **SpatialData probe:** build images, labels, points, shapes, and an AnnData
   table; write, reload, and inspect the underlying standard components with an
   independent reader where possible.
5. **Count-integrity probe:** prove that raw integer counts, observation IDs,
   feature IDs, and normalization state survive AnnData H5AD and Zarr
   round-trips.
6. **Metadata crosswalk probe:** map a fixture to the EMBL-EBI imaging-based ST
   requirements, REMBI, MITI where applicable, and MIFA for annotations; emit
   an actionable missing-field report.
7. **Tool probe:** execute one deterministic method through its native contract
   and through the iST adapter, then compare inputs, outputs, parameters, and
   exit semantics.
8. **Model probe:** validate one BioImage.IO-compatible segmentation model,
   verify its test tensors and weight digest, and record its separate iST
   scientific qualification state.
9. **Provenance probe:** export and validate a minimal TrialCrate containing a
   baseline, child trial, step-level provenance, environment identity, review,
   and decision.

The probes use tiny public or synthetic fixtures. Large laboratory data and
full pipeline execution are not prerequisites for settling the contracts.

## 8. Version and Migration Policy

- Every persisted standard records the specification version and the exact
  reader/writer implementation versions used.
- Stable versions are preferred for promoted releases. A release candidate is
  permitted only in an isolated compatibility trial with a documented need.
- Validation includes syntax, semantic invariants, and independent-reader
  checks. Passing one library's round-trip test is insufficient.
- A migration creates a new immutable artifact and a migration receipt; it
  never mutates an accepted source or erases the prior representation.
- Unknown fields are preserved when safe. Unknown semantics fail closed rather
  than being guessed from filenames alone.
- Profiles have independent semantic versions and declare the exact upstream
  standards and versions they constrain.

## 9. Implementation Gate

No broad schema package should be implemented before this sequence is
complete:

1. create a field-level crosswalk for one small STATES acquisition and one
   development-only MERFISH raw acquisition;
2. select and pin candidate standard versions;
3. implement the nine compatibility probes;
4. record conflicts, lossy mappings, and genuinely missing semantics;
5. define only the minimum iST profiles and trial extensions needed to close
   those gaps; and
6. close the full probe set on both fixtures and later repeat it on another
   independent imaging-based assay before claiming broad assay independence.

The expected custom surface is therefore small: profile constraints,
compatibility receipts, adaptive trial and review records, and promotion
policy. Image arrays, masks, points, shapes, count matrices, codebooks, tool
invocation, and run provenance should remain in existing standards wherever
they can be represented faithfully.

## 10. Primary References

- [EMBL-EBI spatial transcriptomics metadata](https://www.ebi.ac.uk/spatial-transcriptomics/metadata)
- [BioImage Archive spatial transcriptomics submission guidance](https://www.ebi.ac.uk/bioimage-archive/help-submit-ST/)
- [ISA Abstract Model](https://isa-specs.readthedocs.io/en/latest/isamodel.html)
- [REMBI](https://www.nature.com/articles/s41592-021-01166-8)
- [MITI](https://www.miti-consortium.org/)
- [MIFA model reference](https://www.ebi.ac.uk/bioimage-archive/mifa-model-reference/)
- [OME Data Model and OME-XML](https://ome-model.readthedocs.io/en/latest/)
- [OME-NGFF 0.5](https://ngff.openmicroscopy.org/0.5/)
- [SpaceTx JSON Schema validation](https://spacetx-starfish.readthedocs.io/en/latest/help_and_reference/spacetx-format/Validation/index.html)
- [SpatialData design document](https://spatialdata.scverse.org/en/stable/design_doc.html)
- [AnnData on-disk format](https://anndata.readthedocs.io/en/stable/fileformat-prose.html)
- [CWL specification](https://www.commonwl.org/specification/)
- [Fractal task development](https://fractal-analytics-platform.github.io/build_your_own_fractal_task/)
- [BioImage.IO specification](https://bioimage-io.github.io/spec-bioimage-io/latest/)
- [Bioschemas profiles](https://bioschemas.org/profiles/)
- [Provenance Run Crate](https://www.researchobject.org/workflow-run-crate/profiles/provenance_run_crate/)
- [OCI Image Specification](https://specs.opencontainers.org/image-spec/)
- [QUAREP-LiMi](https://quarep.org/)
