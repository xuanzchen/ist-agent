# Evidence

Short, reproducible evidence only; no job logs or model transcripts.
Everything removed on 2026-10-01 (v2/v3 generated contracts, their audits and
reviews) is kept in Git tag `archive/before-cleanup-20261001`.

## Available inputs

Local inputs are under `.local/data/raw-tests/` and `.local/data/examples/` (moved from `data/`
on 2026-11-02, out of the sessions' view); their collection
recipes (`config/data`, `scripts/collect-*.py`) are in Git tag `archive/before-restructure-20261010`:

- Vendor OIR/OIB/VSI/LIF/CZI/ND2 fixtures and author-provided OME-TIFF companions.
- PIPEFISH MERFISH U2-OS and ISS mouse-brain archives plus reusable extracted inputs.
- STARmap PLUS source TIFF stacks, codebook/metadata and a separately identified
  3D ROI. The author already deconvolved these images; they are not camera-raw data.

Real Auto_starFinder GBM inputs and earlier lab outputs are outside the repository,
under `/dfs/share/zenghuLab/2401111558/01_project/08_projGBM/01_Data/`.

## Lessons from automatic contract generation (v3, 2026-09-20)

On Auto_starFinder: 92 model invocations, 209 million tokens (mostly repeated
history), about 8 hours, 8 files / 700 KB. 35 of 47 steps belonged to no workflow,
and no step's output was linked to another step's input. Acceptance was "the
reviewing model reports zero errors", which never flagged this. These results
motivate the generation design in [DESIGN.md](../docs/DESIGN.md).

## Example limits

The earlier bounded example tools and their regression tests (input semantics, counts, run
identity, recovery, diagnostics, candidate comparisons, delivery) are in Git tag
`archive/before-restructure-20261010`. MERFISH has three example
FOVs with prior development exposure. STARmap has one ROI and no independent
validation FOV. ClusterMap outputs molecule groups without a reference membrane
segmentation. See [scientific limits](../docs/KNOWLEDGE.md#qualified-method-limits).
The [Auto_starFinder contract](../contracts/auto_starfinder/) records source
interfaces at a fixed commit (514ce35), not real-data execution.

## Auto_starFinder multi-sample defect

On 2026-09-17, Slurm job 3742179 loaded the native generator at Auto_starFinder
commit 514ce35ed1f4e461deee40989e8266a27893d5e7 and rendered a synthetic config
with JOB_001/sample_a (2 FOVs) and JOB_002/sample_b (5 FOVs). `load_config`
reports FOV counts 2/5 and offsets 0/2, but `render_submission_script` generates
task counts 5/5 and offsets 2/2: its rendering loop keeps the last sample from the
preceding validation loop. Nothing was submitted and upstream sources were unchanged.
The shipped `batch_config.upstream.ini` has 8 `[JOB_*]` sections, so this defect
applies to it. On 2026-10-01 and again on 2026-10-06 the pre-run check
(now `check_run` in `packages/iST/mcp/checks.py`) blocked that config with memory and passed it
without memory.
