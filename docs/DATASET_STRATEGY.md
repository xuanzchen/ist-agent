# Dataset Roles and MERFISH Liver Lineage

> **Status:** Dataset architecture decision and local evidence inventory
>
> **Recorded:** 2026-08-14
>
> **Scope:** Dataset identity, lineage, benchmark roles, leakage controls, and
> the current MERFISH mouse-liver development asset

This document is the durable dataset strategy for iST Agent. It distinguishes
measurement sources from processed releases, normalized reference data, and
benchmark copies. These layers must not be merged into one vaguely named
"dataset," and duplicated files must not be counted as independent evidence.

The paths below describe the current development site. Runtime code and
portable configuration must use logical dataset identifiers resolved through a
site registry; it must not embed these absolute paths.

## 1. Dataset Layer Model

Every data asset used by iST Agent receives one of the following roles:

| Layer | Meaning | Mutation policy | Scientific role |
|---|---|---|---|
| S0 remote record | Publisher or archive identifiers, URLs, versions, sizes, and checksums where available | Append-only inventory | Establish origin and support reacquisition |
| S1 source mirror | Byte-preserving local mirror of native acquisition files and original metadata | Read-only | Ingest, semantics reconstruction, conversion, and raw-to-result execution |
| S2 producer/expert reference | Results, configuration, codebook, or provenance released by a publisher or laboratory expert | Read-only | Frozen traditional baseline and comparison reference |
| S3 normalized silver reference | Locally normalized labels, indexes, coordinates, and splits derived from S1/S2 | Immutable per version | Controlled development and quantitative evaluation |
| S4 physical benchmark package | Physical copy of a declared subset of S1 and S3, with a copy manifest | Read-only | Production-scale benchmark execution on the target storage system |
| S5 tiny fixture | Content-addressed subset derived only from development units | Immutable and versioned | Unit tests, standards probes, and scheduler-safe continuous integration |

An S3 or S4 asset is not a raw source. A publisher-derived or automated
reference is not automatically biological ground truth. A physical copy of an
existing reference is not a second dataset.

## 2. Current MERFISH Mouse-Liver Asset

The second-assay asset is the public MERFISH mouse-liver comparison study. Its
current site-local resolutions are:

| Logical handle | Current development-site location | Role |
|---|---|---|
| `merfish-mouse-liver/source-study` | `/scratch/users/xzchen/CycLENS-model/data/external/merfish_mouse_comparison` | S0-S2 study root |
| `merfish-mouse-liver/raw-mirror` | `source-study/aws_raw/spatial-transcriptomics/MERFISH-data` | S1 native acquisition mirror |
| `merfish-mouse-liver/publisher-results` | `source-study/figshare_processed` | S2 publisher-derived archives, extracted runs, metadata, and codebook |
| `merfish-mouse-liver/silver-v1-source` | `/scratch/users/xzchen/CycLENS-model/data/processed/merfish_mouse_liver_gt/v1` | S3 normalized silver-reference source |
| `merfish-mouse-liver/benchmark-v1` | `/scratch/users/xzchen/CycLENS/01_data/MERFISH_liver` | S4 physical benchmark package |
| `merfish-mouse-liver/fixture-v1` | Not yet created | Planned S5 standards and CI fixture |

The directory `/scratch/users/xzchen/CycLENS-model/data` is therefore the
broader original project data area, but only its `external/.../aws_raw` branch
is the native raw mirror. Its `processed/...` branch is already derived data.

The phase-one representative source selection is registered separately in
[`config/source-audit.toml`](../config/source-audit.toml) and frozen by content
identity in
[`evidence/phase-1/source-selection-manifest.json`](../evidence/phase-1/source-selection-manifest.json).
That read-only audit selection is not an S5 fixture: no source bytes were copied,
no redistribution decision was made, and it must not be used as evaluation
evidence.

### 2.1 Remote records and native mirror

The source-study manifests retain Amazon S3 object and Figshare file records
with remote paths, URLs, identifiers, sizes, timestamps, and MD5 or ETag
fields where supplied. The raw mirror contains five liver acquisition runs
plus mosaic images:

- `MsLiver_Cellbound_VZG116_V1_JH_09-18-2021`;
- `Msliver_VZG116_021121`;
- `Msliver_VZG116_021221`;
- `Msliver_VZG116_021621`; and
- `Msliver_VZG116_021721`.

The first run is the source run named by silver reference v1. It contains
native DAX stacks and `.inf`, `.xml`, `.off`, and `.power` companions, as well
as acquisition configuration, a codebook, tile positions, image captures, and
a 35-task MERlin analysis configuration. `Tiles.txt` declares 809 tiles. The
round acquisition contains eight imaging rounds, three readout colors, seven
z positions, and a fiducial channel; auxiliary acquisitions include DAPI,
polyT, and three cell-boundary channels.

This native source is deliberately not treated as OME-TIFF. The importer must
preserve the original files and construct validated OME and SpaceTx views with
field-level provenance.

### 2.2 Released analysis is a frozen baseline

The source run's `analysis.json` is evidence for a traditional MERlin route,
not merely historical clutter. It specifies, among other stages:

- fiducial-correlation warping;
- deconvolution preprocessing with high-pass sigma 2, deconvolution sigma 1.4,
  and filter size 9;
- ten optimization iterations;
- decoding with low-pass sigma 0.6, a 100-pixel crop, distance threshold 0.6,
  and z-duplicate removal;
- adaptive barcode filtering at a 0.05 misidentification rate; and
- DAPI/Cellbound3 segmentation using the StarDist `nuclei_default` model,
  followed by transcript assignment and export.

This becomes a frozen MERlin MethodAdapter baseline. The agent may propose
parameter, implementation, or algorithm changes only as child trials and must
compare them with this baseline under the same evidence protocol.

### 2.3 Silver reference v1

The normalized silver reference is derived from
`MsLiver_Cellbound_VZG116_V1_JH_09-18-2021`. Its recorded scope is:

| Property | Recorded value |
|---|---:|
| Labeled FOVs | 526 |
| Recommended `qc_core` FOVs | 482 |
| Decoded transcripts | 15,873,666 |
| Cell-assigned transcripts | 10,859,603 |
| Cells | 83,410 |
| Genes | 307 |
| Blank control codewords | 78 |
| Buffered train / validation / test / buffer FOVs | 328 / 29 / 67 / 58 |
| XY pixel size | 0.108 micrometers |
| z positions | 1.5 to 10.5 micrometers in 1.5-micrometer steps |

It contains normalized Parquet tables for codewords, frame mapping, FOVs,
cells, per-FOV cell geometry, cell-by-gene counts, transcript partitions, and
five assignment overrides, plus validation and checksum records.

The scientific label is **MERlin-derived silver reference**:

- transcript points are filtered MERlin outputs, not manual calls;
- cell polygons are automated 2D StarDist/MERlin results, not manual or true
  3D boundaries;
- assignment is a reconciled 2D polygon assignment;
- blank-control decodes and candidate confidence/intensity were not exported;
  and
- raw rounds are not registered in the packaged raw stacks.

The spatial split is within one labeled specimen. It measures spatial holdout,
not new-specimen, new-run, or new-laboratory generalization.

### 2.4 Benchmark package is a copy, not new evidence

The organized package under `CycLENS/01_data` is an S4 physical copy containing
the normalized reference, 4,734 selected DAX containers and their companions,
21 mosaics, and copy manifests. Its package manifest records 24,229 files and
approximately 1.089 TB of logical payload, copied with no symlinks or
hardlinks.

The S3 source and S4 copy have byte-identical `dataset.json`,
`validation.json`, and normalized checksum manifests in the current audit.
Consequently, they are one evidence lineage and must never be used as two
independent cohorts.

Some copied documentation and manifests retain obsolete absolute paths from
the build and packaging sites. That is useful failure evidence, not an
acceptable runtime dependency. Relocation repair is an explicit adaptation
task, and release provenance must use logical identifiers, relative crate
paths, and content identities.

## 3. Expected Lineage and Current Confidence

The intended lineage is:

~~~text
remote Amazon S3 and Figshare records
        |
        v
native raw mirror + publisher-derived MERlin release
        |
        | normalization and reconciliation
        v
silver reference v1
        |
        | declared physical subset copy
        v
benchmark package v1
        |
        | development-only deterministic sampling
        v
tiny fixture v1
~~~

This is currently a documented and partially validated lineage, not yet a
release-grade provenance chain. Before it supports publication claims, the
project must record or reconstruct:

1. remote-object-to-local-file verification, distinguishing real checksums
   from multipart S3 ETags;
2. exact selection rules from the 809-tile source run to the 526 labeled FOVs;
3. the code commit, environment, command, and parameters that generated S3;
4. per-artifact source relationships between raw planes, mosaics, transcript
   partitions, polygons, assignments, and the expression matrix;
5. the exact equivalence between every S3 artifact and its S4 copy; and
6. a portable RO-Crate-compatible export of these relationships.

Until those checks pass, the agent may use the data for development but must
describe the lineage confidence and must not invent missing provenance.

## 4. Dataset Roles in Agent Development

| Agent question | Required MERFISH layer | Evidence produced |
|---|---|---|
| Can the agent discover an unorganized acquisition safely? | S1 | Immutable inventory, native-format receipt, missing/ambiguous-field report |
| Can native MERlin semantics map to community standards? | S1 plus S2 | Field-level OME/SpaceTx/REMBI crosswalk and loss report |
| Can a traditional pipeline be reproduced? | S1 plus S2 | Frozen baseline run, environment identity, and output comparison |
| Can the agent detect and repair relocation assumptions? | S3/S4 | Portable-path AdaptationTask with benchmark-owned verifier |
| Can parameters or algorithms improve a stage? | S1 development units plus S3 train/validation labels | Isolated child trials and deterministic review evidence |
| Can segmentation and assignment methods be compared? | S1 auxiliary images plus S3 polygons/transcripts/counts | SegmentationTrialSuite evidence with explicit silver-label limitations |
| Can accepted results be represented interoperably? | S1 plus S3 | SpatialData snapshot, raw-count AnnData table, independent reload checks |
| Does a candidate generalize spatially? | S3 hidden buffered test FOVs | Benchmark-owned protected metrics |
| Does it generalize across acquisitions or specimens? | Other qualified runs or future datasets | Separate held-out evidence; not inferred from the v1 spatial split |

The four additional raw liver runs are candidate run-level pressure tests, but
they are not automatically held-out cohorts. Their specimen identities,
acquisition comparability, released outputs, and leakage relationships must be
qualified before assignment to an evaluation split.

## 5. Leakage and Review Policy

- Only buffered `train` FOVs may seed the first public tiny fixture.
- Buffer FOVs are excluded from development and protected evaluation.
- Validation labels may support policy freezing but must not be used to report
  final performance.
- Test labels and protected metrics are accessible only to the benchmark-owned
  verifier during formal evaluation.
- The builder receives development evidence, not protected test diagnostics.
- Review renders use deterministic crops and identical rendering for baseline
  and candidate.
- The source run, normalized reference, and physical package are one lineage;
  no cross-validation split may place duplicated content on opposite sides.
- Metric development performed on this asset is disclosed and validated on a
  separate asset before the metric becomes general acceptance evidence.

## 6. Immediate Compatibility Questions

The MERFISH asset contributes concrete questions to the standards phase:

1. Can DAX pixels and `.inf/.xml` acquisition facts be projected into OME
   without erasing their original source or inventing metadata?
2. Can `dataorganization.csv` map losslessly to SpaceTx FOV, round, channel,
   z-plane, auxiliary-image, and codebook semantics?
3. The acquisition declares 24 bit channels, while the run codebook contains
   22 readout columns and omits `V0020T8B1` and `V0024T8B1`. The available
   frame map identifies these as measured non-codebook cells at round 6/638 and
   round 7/749. The importer must retain their explicit background-control role
   rather than treating them as missing data.
4. Can decreasing frame order for selected colors be preserved while exposing
   canonical physical z order?
5. Can raw-to-mosaic, local-to-global, crop, and registration transforms be
   represented with explicit producers and uncertainty?
6. Can automated polygons, transcript points, and assignment overrides be
   expressed as linked MIFA/SpatialData artifacts without promoting them to
   manual truth?
7. Can relocation be repaired without mutating the source manifests or using
   path text as artifact identity?

These questions make MERFISH useful during the architecture phase, before a
full second-assay pipeline is executed.

## 7. Implementation Decision

STATES remains the first complete adaptive vertical slice because it provides
the laboratory pipeline and expert baseline. MERFISH is used in parallel from
the start as the second acquisition fixture for standards crosswalks and
compatibility probes. After the STATES loop closes, the main MERFISH run
becomes the second complete raw-to-SpatialData route with a frozen MERlin
baseline and silver-reference evaluation.

Cross-assay claims require both routes. Broad iST generality will still require
at least one later assay or dataset that is neither STATES nor this MERFISH
lineage.
