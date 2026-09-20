# Auto_starFinder source review

Reviewed 2026-09-16 at [54a2da3cfce8893e29cd2f730846bdf4699a687f](https://github.com/SunWenhao98/Auto_starFinder/tree/54a2da3cfce8893e29cd2f730846bdf4699a687f),
committed that day at 18:24 +08:00. The clean review worktree is
`.local/references/Auto_starFinder-54a2da3`; the previous checkout and historical
execution pin `4b6ce9b` remain unchanged. This review does not connect a new runtime.

## Code map

Paths below are relative to `01_upstream_pipeline/`. Shell files bind paths,
environments, array indices and parameters; the named MATLAB/Python files execute
the corresponding methods. These are selectable capabilities, not mandatory phases.

| Source | Responsibility and useful artifacts |
|---|---|
| `batch_config.upstream.ini` | Site, sample, image, algorithm and resource settings; eight sample/reference sections in the supplied file. Only nuclei registration and tile-config preparation are currently enabled. |
| `generator_upstream_pipeline.py` | 24 `StepSpec` entries; enabled steps become sequential `afterok` dependencies per sample, with array chunking, offsets, quota checks and Slurm accounting. Job IDs are shell variables/logs, not a durable experiment ledger. |
| `core_programs/core_matlab_new.m` | Native dispatcher for loading, normalization, registration, subtile assembly, detection, decoding and IF alignment. |
| `core_programs/starFinder/new_STARMapDataset_zf.m` | Scientific object and method dispatch. Helpers named `test_*` and `xxx_LocalRegistration` are used by production entry points; names alone do not establish whether code is obsolete. |
| `01_spotDecoding/01_global_registration.sh` | Load round/Position TIFFs, normalize, optionally match histograms and perform morphological reconstruction, then whole-FOV 3D DFT translation. Saves registered stacks, global shifts and 4x4 overlapping subtiles. |
| `01_spotDecoding/02{a,b}_local_registration.sh` | Same native Demons refinement; `a` schedules each subtile, `b` loops over 16 subtiles per FOV. They are alternative scheduling granularities. |
| `01_spotDecoding/03_local_image_stitch.sh` | Reconstruct a single FOV from locally registered subtiles. This is distinct from stitching different FOVs. |
| `01_spotDecoding/04_global_reads_decoding.sh` | Detection, voxel signal extraction and assay/codebook decoding. Max3D is wired; SpotFlow consumes an external coordinate CSV. LoG has an implementation branch requiring qualification. Exports `allSpots`, `goodPoints`, raw reads, scores and per-round/channel intensities. |
| `core_programs/starFinder/{SpotFindingMax3D,SpotFindingLog3D,ExtractFromLocation3d,new_LoadCodebook_tri,new_EncodeBases_tri,new_FilterReads_tri}.m` | Detection and chemistry-specific operations. Tri decoding separates two five-round sequences and the terminal omics readout; vendor-named color maps encode acquisition-specific channel conventions. Final tri retention uses codebook membership; logged pattern scores are not calibrated FDR. |
| `01_spotDecoding/05_extract_gene_counts.sh`, `p05_extract_gene_counts.py` | Per-FOV/sample gene summaries, with explicit gene column and RNA suffix handling. |
| `01_spotDecoding/06_atlas_correlation.sh`, `07_decode_pairwise_correlation.sh` | Atlas/run comparisons; numerical scripts are configured in a separate repository, not bundled here. Correlation is a plausibility check, not an optimization target or ground truth. |
| `02_FovIntegration/11_nuclei_registration.sh` | Use DAPI to estimate per-FOV IF-to-reference shifts and apply them to the channel panel. |
| `02_FovIntegration/12_prepare_tile_config.sh`, `p12_{leica,vsi}2Stitching_configuration.py`, `p12_check_fiji_fusion_size.py` | Derive initial tile positions from Leica MAF or Olympus VSI metadata and check Fiji fusion size. These are coordinate/layout readers, not general vendor pixel ingestion. |
| `02_FovIntegration/21_prepare_layout.sh`, `23_prepare_moveImages_tileconfig.sh` and their `p21`/`p23` programs | Prepare channel layouts; combine measured per-FOV shifts with tile coordinates. Preserve rotation, axis order, shift sign and reference identity. |
| `02_FovIntegration/{15,16}_fiji_*.sh`, `{22,24}_ashlar_*.sh` and their runners | Estimate reference tile positions, then fuse channels using that geometry. ASHLAR also exports edge acceptance/error/shift diagnostics. Fiji and ASHLAR are alternatives, not a requirement to run both. |
| `02_FovIntegration/p25_register_mosaic_python.py`, `p26_register_mosaic_matlab.m` | Two backends for coarse-to-fine **2D translation** of completed DAPI mosaics, using multiple local ROIs and robust shift consensus. They do not implement arbitrary affine/nonrigid mosaic registration. |
| `02_FovIntegration/p28_compare_mosaic_registration.py`, `p29_apply_mosaic_transform.py` | Compare transforms for the same input identities; validate and replay moving-to-reference translation to tiled image output, with clipping bounds and QC figures. This does not yet transform every molecule or label mask. |
| `03_maskGeneration/01_dapi_cellpose.sh`, `run_cellpose.py` | DAPI Z maximum projection, 2D Cellpose nuclei, area filtering, masks/statistics/overlays. It is not native 3D cell segmentation. |
| `03_maskGeneration/11_cytoSeg_ClusterMap.sh`, `run_clustermap_v2.py` | Stain/spot preprocessing, coordinate rotation, overlapping subtiles, native 3D ClusterMap and local group merging. Exports all/assigned reads, group centers and figures. Current tile execution is sequential. |
| `03_maskGeneration/12_cytoSeg_Baysor.sh`, `create_Baysor_input.py`, `vis_baysor_qc.py` | Optional standalone Baysor route; converts pixel coordinates to micrometers and supplies a 2D nuclear-mask cylinder prior. Not in the new generator registry. |
| `03_maskGeneration/13_cytoSeg_ComSeg.sh`, `run_comseg.py` | Optional standalone ComSeg route using nuclear priors, coexpression graphs, communities and RNA association. Not in the new generator registry. |
| `03_maskGeneration/21_restore_rna_suffix.sh`, `p21_restore_rna_suffix.py` | Recover `_rbRNA`/`_ntRNA` identities after grouping by clean gene and nearest coordinates within a tolerance; not an identity-preserving join. |
| `04_CellReadsIntegration/segResultsStitch_v1_20260112.py` | Spatial merge using tile geometry and overlap ownership; carries groups and molecules into sample coordinates. |
| `04_CellReadsIntegration/segResultsStitch_v2_simple.py` | Concatenate FOVs without spatial stitching; source-FOV identity remains necessary. Its legacy label-offset logic needs qualification before reuse. |
| `04_CellReadsIntegration/csv2CountMatrix.py`, `mask2zarr.py` | Generate total counts plus `rbRNA`/`ntRNA` layers, or convert label outputs to Zarr. Separate from the new generator registry. |
| `00_utils/99_logExtraction/{parse,summarize}_pipeline_logs.py` | Existing global-shift, detection, decoding and nuclear statistics; reuse the metrics after reconciling current wrapper output names. |
| Other `00_utils/`, `zz_old/`, `zz_dumped/`, backups and parameter-sweep copies | Data preparation, maintenance and historical experiments. Inspect only when a concrete task needs them; cleanup/move utilities are not analysis defaults. |

## Integration decisions

Use Auto_starFinder as the laboratory STARmap/STATES execution provider. Keep
native coupled workflows intact; expose stage inputs, outputs, effective settings
and evidence through the existing iST tools. Assay, instrument, algorithm and
provider remain separate. A Python/MATLAB backend comparison is not automatically
a comparison of different scientific models.

Start by importing one completed laboratory run: input mapping, exact config/source
version, FOV coverage, shifts, read/intensity tables, group assignments and RNA layers.
Produce the existing `results/report.html` and verified counts without recomputation.
Then reproduce selected FOVs through native entry points, comparing coordinates,
molecule identities and counts before enabling parameter changes.

Building establishes the reproducible baseline; optimizing runs evidence-based
comparisons and independent validation; processing executes a fixed version and
monitors each FOV. Preserve a shared processing policy across comparable samples.
A dependency exit code does not establish scientific acceptance. Reuse the native
scheduler, persist all submission IDs and reconcile them on resume.

Preserve a stable molecule ID, source gene and RNA class alongside any grouping
gene. Reconcile method-specific origin/axis conventions and retain transformations.
Prefer small, reviewable native changes when a needed parameter or output is missing;
do not copy all algorithms into iST. Existing Magenta code facilities still need
bounded execution/verification wiring before model-authored repairs can be enabled.

## Findings and validation

Historical development checks (2026-09-16; intermediate job records removed):
42 Python files parsed; all 24 registered wrappers passed shell syntax checks.
The supplied configuration generated successfully. Independently enabling each
step generated 23/24 scripts; ClusterMap raises `KeyError: clumap_offset` because
the supplied INI omits that key. A preview-only `clumap_offset=0` correction renders.
The unmodified Python mosaic API recovered synthetic YX shift `[-7, 11]` on a
512x512 image, with exact interior replay. No real acquisition, MATLAB, Fiji,
ASHLAR or segmentation run was performed in this review.

Source observations requiring qualification before execution:

- Log parsers still use `logs004_global_readDecoding` / `logs_dapi_segmentation`
  and a Chinese Position marker; new wrappers emit `logs004_global_reads_decoding`
  / `logs008_dapi_segmentation` and `POSITION_NAME=`. Missing parser rows are not zero counts.
- Native Max3D reuse checks a method/threshold filename, not input/config hashes.
  Different inputs or preprocessing require isolated run directories.
- ClusterMap's tile helper can catch an error and return `None`; the caller logs
  a warning and continues. Its wrapper checks for `cell_center.csv` existence,
  including empty output paths. Coverage and exclusion reasons need separate checks.
- RNA suffix restoration uses nearest-neighbor matching without enforcing a
  one-to-one source identity. Unknown/ambiguous assignments must not silently become
  valid RNA-layer counts.
- Legacy simple merging starts label offset at zero and advances by the previous
  maximum, whereas native ClusterMap allows group zero and count export drops zero.
  This creates possible loss/collision for such labels; it is not a measured error
  in the laboratory's production data.
- `test_LoadImageStacks_zf.m` appends planes while depth differs from the configured
  depth; an input already deeper than expected cannot converge. The LoG branch
  references `p.Results.sigma` although the parser declares `fsigma`. These are
  source-level branch findings, not claims that the default Max3D path failed.
