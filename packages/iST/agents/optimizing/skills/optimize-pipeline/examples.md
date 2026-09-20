# Bounded example operations

These tools retain the qualified example routes; they do not execute arbitrary
native code directories. The sample controller combines calibration and processing.
Use it from building/optimizing until a release exists; processing may then advance
that frozen release and deliver results.

With `IST_WORKSPACE`, create binds `dataset_root` and `goal` in `experiment.yaml`;
IDs are automatic. Set `route=starmap-pystar` on first STARmap creation; later
calls inherit it. Default STARmap codebook is `source/genes.csv`.
Repeated create resumes. Changed `experiment.yaml` or `sample_action=restart`
creates a new attempt. Runs, sessions and reports belong to this workspace.
Use `stage=sample` in a workspace; direct per-FOV stages are development-only.

STARmap sample create/advance runs the fixed baseline. After inspecting it, one
optional `candidate` with `method=clustermap`, a QC-grounded `reason` and JSON-string
`parameters` reuses baseline molecules. Direct `stage=segmentation` additionally
requires `parent_run_id`; omit detection thresholds. Compare its group overlay.
ClusterMap preserves source molecule identities; native group 0 is valid and
export maps -1 to unassigned 0, other labels to native+1. Read its method contract
for coordinate/z-neighbor limits. Groups are not membrane masks, and their outputs
remain separate from primary territories. More assignments do not imply accuracy.

## MERFISH calibration and diagnostics

The existing sample controller combines development and processing; it is not the
future processing-only mode. `sample_action=create` fixes disjoint FOV roles by an
image-only survey. `advance` schedules eligible work. Defaults permit two candidates
and two concurrent jobs; zero candidates is valid. Do not spend budget without
evidence or bypass it with direct per-FOV runs.

Calibration renders diagnostics and verifies native decoder replay before `choose`.
Inspect metrics and panels. Submit a `candidate` with `magnitude_threshold`,
`reason` and a JSON-string `parameters` assessment containing:
`objective` (normalized_blank_ratio or gene_transcripts), `diagnostics` (one ID per
calibration baseline), `evidence` (run_id, metric, exact value), `issue`,
`hypothesis`, `expected_change`, `tradeoff`, `stop_condition`.
Explain parameter direction and magnitude. Cite a magnitude-band metric for each
baseline, e.g. `decoder.upper_band_blank_pixel_fraction`.
These fixed-scale pixel bands are not predicted candidate molecule retention.

Compare, then `select` with `selection=b` or eligible `c1/c2/c3` and `reason`.
Selection freezes before validation. Advance validation/production/export; stop at
`review_required`. Do not retune on validation results. All three example FOVs
have prior development exposure; this is not biological generalization evidence.

For a completed MERFISH parent, `stage=diagnostics` with `parent_run_id` renders
panels in a new run. JSON-string `parameters={"decoder":true}` adds decoder replay.
Omit FOV and threshold overrides. Read decoder distributions, rejections and report.
