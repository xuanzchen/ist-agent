---
name: ist-analysis
description: Shared iST assay, coordinate, provenance and QC rules for building, optimizing and processing native pipelines.
---

Magenta owns the model/session loop. The selected agent's instructions define
its role. Use its private skill for the task; the five scientific tools and
numerical implementations are shared.

- `ist_inspect`: inspect a workspace/run, or use `pipeline_path` to read a native
  repository's required `pipeline.yaml` and check its code references.
- `ist_submit`: persistent Slurm execution for the qualified example routes.
  Processing can only advance a released example or publish its report.
- `ist_status`: recover recorded jobs; `wait_seconds` is at most 20.
  Resolve uncertain submissions before retrying.
- `ist_collect`: verify completed artifacts and return QC and image paths.
- `ist_compare`: the bounded example comparisons, not arbitrary method evaluation.

For native pipeline development, preserve source layout and entry points. Use
the [contract format](pipeline-contract.md) to describe code, algorithms, inputs,
outputs and history. Inspection is not general native execution.

Changed code, inputs or parameters require a new run identity. Keep raw data,
codebooks, coordinates/units, crop origins and molecule/cell identities intact.
Retain original source, local changes and evidence. Execution success is not
scientific validation, and published status is separate from local qualification.

Read images with Magenta's `read` tool only when the selected model supports
image input. Distinguish an actual image read from rendering a panel and from
accurate interpretation. Cite the panel/ROI, verify against computed metrics,
and distinguish observations from causal hypotheses.

## Supported routes

- `merfish-pipefish`: U2-OS FOVs 0/1/2, eight rounds, two channels, one z plane.
  Baseline `magnitude_threshold=0.01`; the native cutoff is this fraction times
  65536, not raw-image intensity. Native rescaling depends on the threshold, then
  pixels are combined and filtered by area. Filtering a saved table is not a trial.
  Blanks, zero bits and missing frames differ. Blank ratio is not calibrated FDR.
  Supplied unit geometry and the single nuclei image cannot validate registration.
- `starmap-pystar`: one STARmap PLUS 30×512×512 ZYX ROI, four rounds/four
  sequencing channels and separate round-1 PI. Inputs are author-deconvolved.
  Native PyStar runs normalization, histogram matching, phase correlation, 3D
  Demons, Max3D, signal extraction and decoding. PI watershed plus 2-µm expansion
  yields estimated territories. `spot_threshold=0.1`, decoder quality gate 0.5;
  Max3D ignores `min_distance`/`exclude_border`. There is no magnitude threshold,
  upstream-parent reuse, independent FOV validation or automatic method promotion.

STARmap codewords use reversed five-base sequences, adjacent SOLiD colors,
zero-based channels and CC anchors. All 64 valid words are genes; rejection is
not blank-control FDR. Preserve native orientation, physical scale and crop origin.


ClusterMap preserves source molecule identities. Native group 0 is valid;
export maps -1 to unassigned 0 and other labels to native+1. Groups are not
membrane masks. Read the method contract before comparison; additional assignments
do not establish accuracy. Nuclear staining is not membrane truth, unassigned
molecules do not measure missed detection, and rejected pixels are hypotheses.
