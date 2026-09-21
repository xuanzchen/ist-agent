# Scientific references

Retrieve the relevant assay variant and laboratory SOP for each task. These
references guide interpretation; [evidence](../evidence/README.md) records tested
coverage. Read effective tool parameters in the [analysis skill](../packages/iST/skills/ist-analysis/iST/SKILL.md)
and [method contracts](../packages/iST/methods/).

## Assays

| Assay | Essential distinction | Sources |
|---|---|---|
| STARmap / PLUS | Amplified 3D in situ sequencing; retain SNAIL/SEDAL probe and barcode chemistry for the chosen variant | [STARmap](https://pubmed.ncbi.nlm.nih.gov/29930089/), [PLUS](https://pmc.ncbi.nlm.nih.gov/articles/PMC11332722/), [lab protocols](https://www.wangxiaolab.org/data-portal-1) |
| STATES | Transcriptome and translatome readouts have distinct molecular identities; tri-barcode/terminal mapping depends on method vintage | [Author dataset](https://zenodo.org/records/19249738), [analysis source](https://github.com/ZenghuPKU/STATES_analysis) |
| MERFISH | Combinatorial binary hybridization codes; retain bit/channel mapping, blanks and error assumptions | [Methods](https://pmc.ncbi.nlm.nih.gov/articles/PMC5023431/), [lab resources](https://zhuang.harvard.edu/merfish.html), [design/analysis source](https://github.com/ZhuangLab/MERFISH_analysis) |

Do not transfer probe grammar, tissue preparation or decoder mappings between
assays. Probe design requires computed sequences, specificity and codebook QC;
protocols require sourced conditions and calculated quantities. Record actual
bench observations separately from plans. The full STATES SOP still needs
reconciliation with the laboratory version.

Other candidates, not implemented coverage:

| Family | Additional work / source |
|---|---|
| seqFISH / seqFISH+ | Readout/pseudocolor mapping and crowding: [study](https://www.nature.com/articles/s41586-019-1049-y) |
| ISS / HybISS | Variant-specific padlock/RCA sequencing or hybridization: [HybISS](https://academic.oup.com/nar/article/48/19/e112/5912821) |
| smFISH / osmFISH | Direct gene-to-round/channel counting: [osmFISH](https://www.nature.com/articles/s41592-018-0175-z) |
| RIBOmap | Ribosome-bound RNA has different molecular/probe semantics: [study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11146668/) |
| EASI-FISH | Expanded 3D tissue, light-sheet geometry and deformation: [raw example](https://janelia.figshare.com/articles/dataset/EASI-FISH_example_data_multi-round_FISH_round_4_/21163315), [multifish](https://github.com/JaneliaSciComp/multifish) |
| ExSeq / FISSEQ | Additional sequence interpretation and reference design: [ExSeq](https://pmc.ncbi.nlm.nih.gov/articles/PMC7900882/), [FISSEQ](https://pmc.ncbi.nlm.nih.gov/articles/PMC4327781/) |
| MERSCOPE / Xenium / CosMx | Accessible images and acquisition cycles vary by release; decoded outputs do not imply raw re-decoding support: [Xenium output example](https://www.10xgenomics.com/support/software/xenium-onboard-analysis/3.1/analysis/xoa-output-understanding-outputs) |

## Image inputs

[Bio-Formats](https://bio-formats.readthedocs.io/en/latest/supported-formats.html)
and [OME fixtures](https://downloads.openmicroscopy.org/images/) are starting
points. Reader availability does not qualify every microscope/software variant.

| Input families | Preserve and verify |
|---|---|
| Olympus/Evident OIR, OIF/OIB, VSI; Leica LIF; Zeiss CZI/LSM; Nikon ND2 | Native companions, series, axes, representative pixels, scales and stage metadata |
| CellVoyager; Operetta/Opera Phenix; MetaMorph/MetaXpress | TIFF/STK plus measurement/XML/index files; well/site/channel associations |
| Micro-Manager/custom systems; Hamamatsu DCIMG; Andor SIF | Acquisition records supplying round, channel and geometry semantics beyond the camera container |
| TIFF/OME-TIFF, OME-Zarr; MERFISH DAX | Axes, dtype, transformations; DAX INF/XML and frame/data-organization mapping |

Acquired zero bits, missing frames, controls and auxiliary stains are distinct.
Unknown geometry cannot support a fabricated mosaic. Imaging mode is independent
of assay and vendor.

[Collection settings](../config/data/test-data.json) pin inputs and checksums;
[input provenance](../evidence/README.md#available-inputs) identifies retained datasets.
PIPEFISH's [ISS/MERFISH/seqFISH examples](https://zenodo.org/records/7647746)
are author-reformatted; ISS and MERFISH were collected. Native reader fixtures
are unrelated specimens. Additional sources: [osmFISH](https://linnarssonlab.org/osmFISH/availability/)
and [MEGA-FISH](https://megafish.readthedocs.io/en/stable/getting_started.html).
A directory called `raw` does not establish processing history.

## Qualified-method limits

- MERFISH U2-OS: the blank ratio is an exploratory control proxy, not calibrated
  FDR. Independent round-registration landmarks and reference cells are absent.
  Native scaling depends on the magnitude threshold; pixel bands motivate trials
  but cannot replace native candidate runs. Decoder replay must match the parent.
  Calibration acceptance does not establish independent validation success.
- STARmap PLUS: [author tutorial](https://github.com/wanglab-broad/starfinder) and
  [brain input](https://zenodo.org/records/11176779) (`sample-dataset/tissue-2D`);
  the separate culture example is TEMPOmap. TIFFs were CMLE-deconvolved, with
  Leica provenance; this does not qualify a LIF reader. Preserve native orientation
  and crop offsets. Reverse the five-base code, derive adjacent SOLiD colors,
  use zero-based channels and CC anchors. All 64 words are genes: rejection is
  not blank-control FDR. PI watershed plus expansion gives estimated territories.
  Metadata-derived scale and this 3D ROI do not reproduce the tutorial's rotated
  2D projection or independently establish registration/cell-boundary accuracy.
- ClusterMap: [pinned contract](../packages/iST/methods/segmentation.toml) covers
  one-based XYZ spots, YXZ staining, native group 0 and known z-neighbor/origin
  limitations. Outputs are molecule groups without membrane masks; license is
  GPL-3.0. More assignments or agreement with inferred territories is not accuracy.
- Model image reads do not establish calibrated visual judgment. Nuclear
  staining is not a membrane reference; unassigned molecules do not measure
  missed detection; round-0 raw intensity is not decoder magnitude.

## Development references

[Reference checkouts](../config/external-repositories.tsv) include PyStar,
Auto-starFinder, starFinder, MERlin, STATES and Magenta. Executed revisions are
bound in site settings and receipts. Agent advantages over existing automation
must be measured, not assumed.

- [Auto_starFinder source review](../evidence/references/auto-starfinder-54a2da3.md):
  September 16 execution refactor, native method/file map and integration limits.
  Distinguish 3D FOV registration, 2D mosaic translation, 2D Cellpose nuclei and
  ClusterMap molecule groups; preserve STATES RNA identity through grouping.
- [StarLoom](https://github.com/xuanzchen/starloom/tree/f116cdb7f903485324250538980e01ec2111498f):
  borrow adapter, artifact and diagnostic ideas; early custom kernels were retired.
- [cellseg-benchmark](https://github.com/xuanzchen/cellseg-benchmark/tree/8303108d7a03440c3bb9447354be640f8c6217f6):
  borrow coordinate, Cellpose, ROI and metric patterns; its documented case is 2D
  with a vendor silver standard, not qualified native 3D.
- [Bio-Babel toolkit](https://github.com/Bio-Babel/bio-babel-toolkit/tree/755339bcf41e612ae93b8364ec013164d2ddbc90):
  write-side supervision and shared scripts; r2py has steps 0–12, with model calls
  possible beyond implementation step 8. [MCP](https://github.com/Bio-Babel/bio-babel-MCP/tree/2148b035ad3794ba760f62918c3abb50ecefbc34)
  supplies read contracts; [Monocle2-python](https://github.com/Bio-Babel/Monocle2-python/tree/0f38c8a2e1a179e8224b68d7fe2586cebf05907b)
  supplies numerical execution. Reuse useful boundaries rather than whole engines.
- [Bio-Babel annotator](https://github.com/Bio-Babel/bio-babel-annotator/tree/131f3501ae39ce460a89701d694af1a567fc8b89):
  isolated annotation sessions per package invocation, same-session continuation
  from machine gaps, source-derived coverage, layered acceptance and bounded repair.
  See the [round-state source comparison](../evidence/references/biobabel-round-state.md).
  Source reviewed locally; private development reference,
  not an iST runtime dependency. Static acceptance does not prove semantic correctness.
