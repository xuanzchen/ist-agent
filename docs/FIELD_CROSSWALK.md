# Field-Level Standards Crosswalk: STATES and MERFISH

> **Status:** Evidence-backed input crosswalk with bounded executable
> compatibility evidence; unresolved scientific and publication metadata gaps
> remain explicit
>
> **Recorded:** 2026-08-14
>
> **Fixtures:** STATES mouse brain 2025-01-14 and MERFISH mouse liver
> `MsLiver_Cellbound_VZG116_V1_JH_09-18-2021`

This document maps observed source facts to existing community standards. It
does not define a replacement experiment schema. A mapping is accepted only
when source evidence and an executable round trip agree.

## 1. Evidence and Precedence Rules

Facts use the following evidence states:

- **measured:** obtained directly from bytes, native metadata, or deterministic
  inventory;
- **declared:** supplied by the laboratory, publisher, or acquisition
  configuration;
- **inferred:** derived from multiple facts by an explicit rule;
- **unresolved:** missing, conflicting, or not safely recoverable; and
- **incompatible:** known not to fit a target standard without a lossy or
  structural change.

When sources disagree, the precedence order is:

1. immutable native acquisition files and metadata;
2. contemporaneous acquisition configuration and codebook;
3. publisher or laboratory processing configuration and outputs;
4. normalized reference packages and their receipts; and
5. legacy project declarations and exploratory documentation.

A lower-precedence record may explain a conflict but cannot silently overwrite
a higher-precedence fact. Every projection retains a source pointer and its
evidence state.

## 2. Fixture Summary

| Property | STATES development acquisition | MERFISH development acquisition |
|---|---|---|
| Logical source | `states-mouse-brain-20250114/raw-source` | `merfish-mouse-liver/raw-mirror` |
| Native image assets | Per-round, per-FOV, per-channel TIFF volumes plus one OME-XML document per round | Per-round DAX containers plus `.inf`, `.xml`, `.off`, and `.power` companions; separate morphology DAX; mosaics |
| Source scope | 252 FOVs | 809 tiles in the source run; silver-reference v1 selects 526 labeled FOVs |
| Primary rounds | 10 three-channel sequencing rounds plus one transcriptome/translatome round | Eight sequencing rounds |
| Primary channel grid | Rounds 1-10: `ch01`-`ch03`; round 11: `ch01`-`ch02` | 546, 638, and 749 nm in every round; 477 nm fiducial |
| Auxiliary images | DAPI `ch00`, in-place for rounds 1 and 11 and in companion directories for rounds 2-10 | DAPI, polyT, Cellbound1, Cellbound2, Cellbound3, and fiducial frames |
| Source image shape | 42 x 3072 x 3072, uint8 | Seven z planes x 2048 x 2048, little-endian uint16 for each readout channel |
| Physical sampling | 0.09463529794855095 micrometers XY; 0.37289 micrometers z | 0.108 micrometers XY; z positions 1.5-10.5 micrometers at 1.5-micrometer intervals |
| Native codebook | 6,038 gene/barcode rows; 14-base strings transformed into 11 one-hot round calls | 385 codewords x 22 binary readouts; 307 genes and 78 blanks; four active bits per codeword |
| Standard negative controls | No blank codewords | 78 blank codewords plus two imaged but unused round/channel cells |
| Reference status | Laboratory pipeline outputs for selected FOVs; not independent truth | MERlin-derived filtered transcripts and automated 2D cell/assignment silver reference |

The source-scope distinction is mandatory for MERFISH: 809 raw tiles and 526
labeled FOVs are not interchangeable cardinalities.

## 3. Field Ownership and Mapping

| Scientific fact or object | Standard owner | STATES source and state | MERFISH source and state | Disposition and current gap |
|---|---|---|---|---|
| Study, assay, people, and publication identity | REMBI/BioImage Archive profile; ISA import/export only if useful | Partial laboratory snapshot; study identifiers and publication link are incomplete (**unresolved**) | Amazon S3 and Figshare inventories identify remote collections and releases; complete study/sample metadata are not yet normalized (**declared/partial**) | **Profile.** Emit a completeness report; do not invent missing study or person records |
| Biosample, organism, tissue, section, slide, preparation | REMBI/MITI/EMBL-EBI iST recommendations | `mousebrain` and batch token occur in filenames; detailed specimen and slide records are absent from the raw root (**declared/partial**) | Mouse liver and source-run identity are declared; specimen/slide relationships require publisher metadata crosswalk (**declared/partial**) | **Profile.** Required publication fields remain an explicit metadata work item |
| Immutable source identity | Native files plus RO-Crate data entities | TIFF and OME-XML file identities (**measured**) | DAX, companions, configuration, mosaics, and remote inventory records (**measured**) | **Adopt/profile.** Compute content identities without changing source mtimes or paths |
| Pixel encoding | Native format; OME projection for interoperability | TIFF, uint8 (**measured**) | Little-endian DAX uint16 with INF/XML companions (**measured**) | **Adopt** native TIFF for STATES; **adapt** DAX through a source-preserving OME projection |
| Array dimensions | OME-XML or validated native projection | `z=42, y=3072, x=3072`; OME and observed TIFF layout agree (**measured**) | DAX frame dimensions 2048 x 2048; frame grouping comes from `dataorganization.csv` and companions (**measured**) | **Adopt/profile.** Raw, cropped, registered, and mosaic shapes must remain distinct |
| Physical pixel/voxel size | OME-XML and OME-NGFF | OME-XML reports XY and z sampling listed above (**measured**) | Per-acquisition XML and normalized reference report XY; `dataorganization.csv` supplies physical z positions (**measured**) | **Adopt/profile.** Cross-source conflicts fail closed |
| Instrument, objective, detector, illumination, exposure | Native metadata projected to OME; LiMi profile when available | Large Leica OME-XML records contain instrument and objective metadata (**measured, mapping pending**) | Per-acquisition XML contains stage, camera, illumination, exposure, focus-lock, objective, and pixel-size facts (**measured, mapping pending**) | **Adapt/profile.** Preserve native XML field pointers; OME projection is not a new authority |
| FOV identity | SpaceTx view plus stable artifact identifiers | `Position1` through `Position252` repeat across rounds (**measured**) | Source tile identifiers; silver v1 uses FOV 000-525 as a selected reference view (**measured**) | **Adapt.** Stable assay-qualified IDs prevent collisions between source tiles and selected reference FOVs |
| Imaging round | SpaceTx round axis | Round directories 1-11; series names SeqD1-5, SeqF1-5, SeqE1 (**measured**) | Rounds 0-7 in `dataorganization.csv` and DAX filenames (**measured**) | **Adapt.** Preserve native zero/one-based conventions in the import receipt; standard view uses an explicit normalized index |
| Assay channel | SpaceTx channel axis plus OME channel metadata | `ch01`-`ch03` for sequencing; round 11 uses two assay channels (**measured**) | Wavelength-qualified 546/638/749 readouts and 477 fiducial (**measured**) | **Adapt/profile.** Channel identifiers must remain in one stable value domain across pixels, codebook, and transcript evidence |
| z-plane and frame addressing | SpaceTx tiles plus OME coordinates | One TIFF volume contains the z stack; order and size come from OME/TIFF (**measured**) | One DAX contains interleaved channel/z frames; some colors reverse frame order; physical order comes from `dataorganization.csv`/frame map (**measured**) | **Adapt.** File naming alone is insufficient; the MERFISH frame map is required |
| Auxiliary-image role | SpaceTx auxiliary images and OME channel metadata | DAPI location differs between rounds; it must not be treated as a sequencing channel (**declared/measured**) | DAPI, polyT, three cell-boundary channels, and a registration-only fiducial share the morphology container (**measured**) | **Adapt/profile.** Physical wavelength and scientific role are separate fields |
| Codebook and target panel | SpaceTx codebook plus EMBL-EBI panel requirements | Raw 14-base strings require a declared reversal, D/F/E segmentation, and chemistry lookup to produce 11 one-hot calls (**declared/inferred**) | Native 22-column binary matrix; target and blank roles are explicit (**measured**) | **Adapt/profile.** Preserve native codebook, transformation receipt, target IDs, controls, and full grid semantics |
| Explicit zero, unused, or forbidden codebook cell | Full long-form codebook profile | Round 5/ch03 is imaged but unused by every codeword (**measured**) | Round 6/638 and round 7/749 are imaged but absent from every codeword (**measured**) | **Extend narrowly.** SpaceTx codewords describe expected nonzero values and do not distinguish explicit zero from missing; the import receipt must retain the full grid and control role |
| Blank and negative controls | Panel metadata plus iST QC profile | No blank targets (**measured**) | 78 blanks and two unused readout cells (**measured**) | **Profile.** FDR policies are assay-conditioned; standard blank FDR is unsupported for STATES |
| Global stage position | OME planes/ROIs and OME-NGFF/SpatialData transforms | OME contains only 57 unique XY pairs for 252 FOVs and repeated parking sentinels; authoritative Leica `.maf` is absent (**unresolved**) | Tile positions and processed local/global transforms are available but require source-to-result lineage validation (**measured/partial**) | **Fail closed.** STATES may expose FOV-local coordinates but cannot claim a validated global layout |
| Registration and coordinate transforms | OME-NGFF/SpatialData transformations plus producer provenance | Image-based inter-round and later stitching routes exist; transform producer and uncertainty are not yet normalized (**declared/partial**) | Raw rounds are unregistered; MERlin-derived registration/global alignment configuration exists (**declared/partial**) | **Profile.** Every transform is an immutable produced artifact with source/target frames, implementation, and validation evidence |
| Decoded transcript point | SpatialData Points backed by Parquet | Selected pipeline outputs exist; native source has no transcript table (**derived**) | Silver v1 has 3D MERlin-derived filtered transcript points (**derived silver**) | **Adopt/profile.** Required point columns include target, observed code, correction/control state, units, coordinate system, and producer |
| Segmentation mask or polygon | SpatialData Labels/Shapes, OME-NGFF labels, MIFA relationship | ClusterMap outputs for selected FOVs are method results, not truth (**derived**) | Automated 2D StarDist/MERlin polygons; no manual or true 3D boundary truth (**derived silver**) | **Adopt/profile.** Annotation method, source image, transform, confidence, and dimensional limitation are mandatory |
| Transcript-to-cell assignment | SpatialData table/point linkage plus provenance | Selected pipeline assignment exists (**derived**) | Reconciled 2D polygon assignment with five recorded overrides (**derived silver**) | **Profile.** Overrides remain explicit provenance, not silent edits |
| Raw cell-by-gene count table | AnnData table within SpatialData | Selected pipeline counts exist; full-dataset accepted table not established (**derived/partial**) | 83,410 x 307 integer reference matrix (**derived silver**) | **Adopt/profile.** Preserve integer counts, cell/feature IDs, assignment producer, and normalization state |
| Tool invocation | CWL, Fractal task contract, CLI/package adapter | Traditional STATES/Pystar/MATLAB route needs a coarse adapter (**declared**) | MERlin 35-task analysis configuration is the frozen baseline (**declared**) | **Adapt.** Native contracts remain authoritative; agent qualification adds stage, bounds, resources, and evidence hooks |
| Run provenance | Provenance Run RO-Crate | Source scripts and selected execution evidence exist but are not one portable crate (**partial**) | Remote inventories, MERlin configuration, normalized receipts, and copy manifest exist but are not one verified chain (**partial**) | **Profile.** Export standard execution entities and link only the adaptive decision delta |
| Dataset-layer lineage | Logical catalog plus RO-Crate relationships | Raw source to laboratory reference is declared; per-artifact lineage remains incomplete (**partial**) | Remote/raw/publisher/silver/physical-copy layers are declared and partly checksum-validated (**partial**) | **Extend operationally.** The local registry owns only logical handle and path binding; RO-Crate owns portable artifact relationships |

## 4. Standard-Specific Findings

### 4.1 OME

STATES is native OME-associated TIFF and should retain the original per-round
OME-XML. MERFISH is native DAX and must retain DAX plus all companions while
constructing an OME metadata and pixel projection. In both cases the projection
records source fields individually; generated OME metadata must not be
mislabelled as instrument-measured OME.

### 4.2 SpaceTx

Both assays naturally map to the `(round, channel, z, y, x)` vocabulary and a
codebook. Neither source is natively SpaceTx.

Executable probes confirmed two limitations:

1. the documented SpaceTx FOV schema limits x and y to at most 3000 pixels,
   while a STATES frame is 3072 x 3072; a full-FOV view may require a tiled
   projection and cannot yet be called lossless; and
2. the SpaceTx codebook represents positive expected intensities but cannot by
   itself preserve the distinction between an explicit forbidden zero and an
   unspecified round/channel cell.

The pinned starfish 0.4.0 probe validates and loads a smaller official-schema
fixture, but it does not resolve either limitation. The project will report
these gaps rather than forking SpaceTx or hiding them in unrelated `extras`
fields.

### 4.3 OME-NGFF and SpatialData

OME-NGFF 0.5 is the current released OME-Zarr specification; 0.6 is currently a
release candidate and is not a promotion target. Raw cyclic acquisitions
remain a named collection of round-aware image assets. SpatialData is used for
derived images, labels, points, shapes, tables, coordinate systems, and
transformations, not as the only raw-acquisition or provenance container.

The pinned OME-NGFF 0.5/Zarr 3 probe preserves multiscale images, label arrays,
and transforms through zarr, ome-zarr 0.15.0, and tensorstore 0.1.84. The pinned
SpatialData 0.7.3 snapshot preserves images, labels, points, shapes, tables, and
coordinate transformations and is independently inspected with zarr and
PyArrow. During SpatialData reload, ome-zarr emits a known unresolved
label-parent association warning even though the arrays and element inventory
reload correctly. This warning is classified in the receipt and prevents a
stronger claim of warning-free label-link interoperability.

### 4.4 AnnData

AnnData is the count-table representation inside SpatialData. The compatibility
probe must demonstrate preservation of integer counts, stable observation and
feature identifiers, and explicit normalization state through H5AD and Zarr
round trips. Library round-trip alone is insufficient; the stored encodings are
also inspected independently.

The pinned AnnData 0.12.19 probe passes H5AD and Zarr round trips and independent
h5py/Zarr inspection for raw integer counts, stable identifiers, and explicit
normalization state.

### 4.5 REMBI, MIFA, and EMBL-EBI deposition metadata

These profiles establish required and conditional reporting content. They do
not serialize acquisition pixels or adaptive trials. Current local assets are
strong in file-level technical metadata and weak in normalized study,
biosample, specimen, slide, preparation, and author records. The first output
is therefore a missing-field report, not fabricated completeness.

### 4.6 Provenance Run RO-Crate

Process, workflow, and step execution use the Workflow Run RO-Crate profile
collection. Trial hypotheses, blinded evidence, metric lifecycle, and promotion
decisions remain the minimal linked iST extension described in the canonical
design.

## 5. Resolved and Open Findings

### Resolved by the two-assay audit

- Native acquisition cannot be restricted to TIFF/OME-TIFF; DAX and required
  companions are first-class immutable sources.
- A codebook requires a sparse round/channel vocabulary plus a full-grid
  control view; a one-string-per-round representation is not general.
- The MERFISH 24-imaged/22-codebook difference is intentional in the available
  mapping: round 6/638 and round 7/749 are measured but non-codebook readouts.
- Duplicated normalized MERFISH packages belong to one evidence lineage and
  cannot be treated as independent cohorts.
- Site paths are deployment bindings, not scientific identities.
- One pinned candidate stack passed the bounded OME, OME-NGFF, SpatialData,
  AnnData, SpaceTx, metadata-profile, CWL, BioImage.IO, and RO-Crate gates. Exact
  versions and limitations are recorded in
  [`COMPATIBILITY_REPORT.md`](COMPATIBILITY_REPORT.md).
- A representative read-only source audit tied the crosswalk to frozen STATES
  and MERFISH content identities; see [`SOURCE_AUDIT.md`](SOURCE_AUDIT.md).

### Still open or probe-gated

- STATES global FOV coordinates and cross-FOV geometry remain unresolved
  without an authoritative `.maf` or independently validated image layout.
- Source-to-silver lineage for every MERFISH transcript, polygon, assignment,
  and count artifact is incomplete.
- The exact lossless SpaceTx strategy for 3072-pixel STATES frames is unproven.
- Full transitive multi-platform environment locking remains separate from the
  pinned direct dependencies and per-run explicit Linux package exports.
- Complete REMBI/MIFA/EMBL-EBI metadata needs scientific and study-level input
  not recoverable from filenames alone.

## 6. Normative External References

- [OME Data Model](https://ome-model.readthedocs.io/en/latest/)
- [OME-NGFF specifications](https://ngff.openmicroscopy.org/specifications/)
- [SpaceTx image format](https://spacetx-starfish.readthedocs.io/en/latest/help_and_reference/spacetx-format/SpaceTxFormat/index.html)
- [SpaceTx validation](https://spacetx-starfish.readthedocs.io/en/latest/api/validation/index.html)
- [SpatialData documentation](https://spatialdata.scverse.org/)
- [AnnData on-disk format](https://anndata.readthedocs.io/en/stable/fileformat-prose.html)
- [EMBL-EBI spatial-transcriptomics metadata](https://www.ebi.ac.uk/spatial-transcriptomics/metadata)
- [BioImage Archive ST submission guidance](https://www.ebi.ac.uk/bioimage-archive/help-submit-ST/)
- [REMBI overview](https://www.ebi.ac.uk/bioimage-archive/rembi-help-overview/)
- [MIFA/annotation model fields](https://www.ebi.ac.uk/bioimage-archive/rembi-model-reference/)
- [Workflow Run RO-Crate profile collection](https://www.researchobject.org/workflow-run-crate/profiles/)
