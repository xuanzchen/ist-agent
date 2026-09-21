# Independent review of the published Auto_starFinder v3 annotation

Review date: 2026-09-21. Verdict: **needs changes before semantic acceptance**.
The bundle is a useful source-reference draft, but its workflow dependencies and
several scientific statements are not reliable enough to guide processing without
additional source inspection. Successful publication establishes completion of
the annotation protocol, not correctness of the resulting scientific contract.

The reviewed output and selected machine-readable audit records are also available
in the [GitHub handoff snapshot](Auto_starFinder-v3/README.md).

The reviewed native root is
`.local/workspaces/autostarfinder-v3-clean-20260920T074758Z/Auto_starFinder`
at source revision `514ce35ed1f4e461deee40989e8266a27893d5e7`.
Paths below beginning with `contracts/`, `pipeline.yaml`, `execution.yaml`, or
`01_upstream_pipeline/` are relative to that root. The published bundle SHA-256 is
`4ef611a3c83448758a3cf1772bb2395c4ae39dde0cfdfddabc0034e50305a5b7`.

This review inspected the eight-file bundle structure, its declared workflows,
the 23 retained reviewer warnings, and selected source claims with counterexamples.
It is not an exhaustive verification of all 47 scientific steps or 53 execution
tasks. No annotation model sessions or full scientific pipeline runs were launched.
The original sources and published contracts were not edited.

**Prioritized findings.** P1 below means a dependency gap blocks using the affected
route as a complete processing plan. P2 means an incorrect or incomplete statement
needs correction, with the triggering domain and existing mitigations stated.

1. **P1: the three intended main workflows have no step-to-step input bindings.**
   The machine-readable inputs of every step in
   `registration_decode_gene_summary`, `physical_tiles_to_fiji_mosaic`, and
   `clustermap_tile_integration_to_h5ad` bind only to external workflow inputs.
   This is not merely a missing execution adapter. Known producer/consumer
   relationships are absent from the scientific graph itself.

   A decisive example is `pipeline.yaml:375-379,422-458`: the prose explicitly says
   that the count input is the CSV emitted by integration, yet models it as an
   external input because the modules use different unit phrases. Native
   `01_upstream_pipeline/04_CellReadsIntegration/01_segResultsStitch.sh:89-93` and
   `02_csv2CountMatrix.sh:51-54,85-87` construct and consume the same
   `remain_reads_${PROJECT_NAME}_${SEG_METHOD}_${OUTPUT_SUFFIX}.csv` path.
   Compatibility checks must still hold, but that does not erase the dependency.
   Likewise, the physical-layout/Fiji workflow externalizes its generated tile
   configuration (`pipeline.yaml:295-370`). The registration/decode workflow
   omits preprocessing, detection, extraction, and decode/filter steps while
   requiring their products as external inputs (`pipeline.yaml:179-294`).

   Required correction: connect source-supported compatible outputs to downstream
   ports, reconcile equivalent units, and explicitly represent missing adapters or
   unavailable stages. Keep truly independent supplied artifacts external. The
   fourth workflow contains alternative Baysor/ComSeg branches; zero edges between
   those alternatives is not itself an error. This graph finding is additional to
   the 23 previously retained warnings.

2. **P1 for the configured Ashlar branch: a required configuration has no producer.**
   `01_upstream_pipeline/batch_config.upstream.ini:396-402` configures the sole
   moving-image preparation to write `TileConfiguration.IF.moving.Fiji.txt`,
   whereas line 425 makes Ashlar consume `TileConfiguration.IF.moving.Ashlar.txt`.
   `generator_upstream_pipeline.py:81-87,284-295` supplies one preparation step
   per enabled JOB chain; the supplied JOB sections do not override these paths.
   Ordering the jobs does not produce the other file.

   `contracts/fov-integration.yaml:1029-1048` describes preparation and Ashlar
   tasks but does not identify this concrete missing producer. This is an existing
   native configuration gap that the annotation should expose, not a bug introduced
   into native code by the annotator. Require a separately qualified configuration
   or an explicit backend-specific preparation before admitting this branch.
   The finding does not imply that the default Fiji branch fails.

3. **P2: integer image conversion is described with the wrong mathematical rule.**
   `contracts/fov-integration.yaml:115,338,424` describes full integer-class-range
   scaling. Native `p21_prepare_noRef_layout.py:79-102`,
   `p23_prepare_moveImages_tileconfig.py:144-162`, and
   `p24_ashlar_stitch_mosaic.py:79-97` under `01_upstream_pipeline/02_FovIntegration/`
   divide by the source integer maximum and clip negative values to zero; they do
   not subtract the source minimum. All three extracted native functions converted
   int16 `[-32768,-1,0,32767]` to uint8 `[0,0,0,255]` in the probe. Scaling the full
   signed class range would instead produce `[0,127,127,255]` with truncation.
   Describe the actual formula or explicitly restrict the asserted rule to unsigned
   inputs. This changes intensity interpretation, not just wording.

4. **P2: important molecule-selection and missing-value transformations are omitted.**
   `contracts/cell-integration.yaml:144` uses generic non-noise wording. Native
   `01_upstream_pipeline/04_CellReadsIntegration/segResultsStitch_v1_20260112.py:442-455`
   requires `is_noise == 0` for assigned reads but permits `is_noise != -1` for
   unassigned/process reads. With `is_noise=1`, the probe drops the assigned read
   and retains the otherwise qualified process read. Declare the exact predicates
   or constrain inputs to the intended `{-1,0}` domain.

   The legacy simple merge is described as integer casting at
   `contracts/cell-integration.yaml:182`, but
   `segResultsStitch_v2_simple.py:131-133` first applies `fillna(0)` to available
   coordinate/label fields. A synthetic missing coordinate and missing barcode
   both became literal zero. Existing contract checks at lines 198-225 already
   reject this legacy merge for cell-zero conflation and cross-tile label collisions;
   the omission therefore concerns an already restricted path, not a newly unsafe
   approved main route.

   A related denominator omission occurs in `contracts/spot-decoding.yaml:7,68-74`:
   the extractor increments the suffix counter before skipping empty gene labels
   (`01_upstream_pipeline/01_spotDecoding/p05_extract_gene_counts.py:123-129`).
   Four input rows containing two empty labels yielded `rows_total=4`,
   `rows_used=2`, gene-count sum 2, and suffix `EMPTY=2`. The suffix and gene
   summaries therefore do not share a denominator.

5. **P2: transform input identity is overstated as content-exact.**
   `contracts/fov-integration.yaml:455` correctly enumerates the metadata fields,
   but lines 524, 1055, and 1074 use stronger exact-identity wording. Native
   `01_upstream_pipeline/02_FovIntegration/p29_apply_mosaic_transform.py:25-32,86-120`
   checks canonical path, dimensions, dtype, byte size, and whole-second mtime.
   It does not check image contents. A synthetic TIFF with changed pixels, the
   same size, and restored timestamp passed the native validator despite a
   different SHA-256. Describe this as metadata matching and state its limit;
   any content guarantee requires an additional digest or independently enforced
   input immutability. The fields are already documented, so this is an overclaim
   in completion/provenance semantics rather than entirely absent provenance.

6. **P2: generated resource bindings point to evidence that does not support them.**
   `contracts/segmentation.yaml:370,380,395` attributes partition, CPUs, array
   counts, parallelism, and chunking to `segmentation_generator_steps`, whose
   range is `generator_upstream_pipeline.py:81-197`. The effective defaults are
   in `batch_config.upstream.ini:269-312`, and resource consumption/chunking is in
   the generator's submission functions around lines 836-895. Appropriate config
   and submission locations already exist at contract lines 359 and 363; the
   bindings need to use them.

   The shared `execution.yaml:419-426` location stops at INI line 420, omitting
   late-stage controls at 422-507 and JOB sections at 509-555. Also, the accepted
   FOV review's TIFF-backend warning cites MATLAB lines 245-255, which implement
   correlation preparation; the actual page-count check is at 227-234. A valid
   line range is not proof that the cited lines support the claim. This last
   evidence-anchor defect was found during the independent review.

7. **P2: additional native parameter limitations remain unqualified.**
   `contracts/fov-integration.yaml:971-978` does not restrict
   `nuclei_reg_array_tasks` to one, although the wrapper maps every array index
   directly to one Position and rejects out-of-range indices
   (`01_upstream_pipeline/02_FovIntegration/11_nuclei_registration.sh:119-125`).
   The wrapper checks the raw output tag's log while MATLAB sanitizes that tag
   (`core_programs/core_matlab_new.m:1020-1021`). The core contract already records
   sanitization, but neither that fact nor a nonblank constraint establishes
   equality with the wrapper's expected filename.

   Separately, the tile-grid contract acknowledges physical-index parity but
   does not qualify its requested-direction claim. Native
   `02_FovIntegration/generate_tile_position.py:32-75` produced grid
   `[[4,5,6],[3,2,1]]` for a 2-by-3 snake scan requesting primary right and
   secondary up: the first move goes left. Record the parity limitation and
   verify actual mapping for affected settings. This is a standalone utility
   boundary condition, not evidence that every default scan is wrong.

8. **P2: cell/nucleus containment is not strict interior containment or unique pairing.**
   `contracts/cell-integration.yaml:324` says boundary-touching nuclei do not
   qualify under Shapely `contains`. The API permits a contained polygon to share
   boundary points when its interior is inside; `contains_properly` provides the
   no-common-boundary relation. This conclusion follows from the
   [official predicate definition](https://shapely.readthedocs.io/en/stable/reference/shapely.contains.html),
   not a local Shapely execution.

   Native `01_upstream_pipeline/04_CellReadsIntegration/mask2zarr.py:143-147`
   also rescans the same nuclei for every cell without consuming a matched
   nucleus. Overlapping input cells can select the same nucleus twice. Declare
   the matching/overlap limitation and require a qualified one-to-one pairing
   where downstream labels assume it. This branch already has documented
   coordinate-indexing and threaded-TIFF defects; those existing restrictions
   remain relevant. The boundary-predicate overclaim is additional to the prior
   warning about nonunique pairing.

**Disposition of the 23 retained warnings.** The previous publication audit stores
their complete messages, codes, and evidence. This table adjudicates them without
treating every warning as an independent critical bug. Module-local short names
below identify the corresponding full finding codes in that audit.

| Module | Warning topic | Independent disposition |
|---|---|---|
| cell-integration | asymmetric noise predicates | Confirmed; source-level probe, finding 4. |
| cell-integration | simple-merge null-to-zero | Confirmed; probe, already restricted legacy path, finding 4. |
| cell-integration | integration's generated afterok parent | Confirmed documentation gap: previous enabled stage in the same JOB chain, not a guaranteed artifact identity. |
| cell-integration | figure colours | Confirmed minor description error: raw-barcode categorical reads, red centers, viridis tile ordering. |
| cell-integration | nonunique nucleus pairing | Confirmed by source; geometry probe skipped, finding 8. |
| cell-integration | AnnData unknown excludes count task | Confirmed scope gap: count serialization also depends on unpinned pandas/AnnData; no serialization failure was demonstrated. |
| fov-integration | nuclei log/array restrictions | Confirmed cross-module constraint gap; core already mentions sanitization, finding 7. |
| fov-integration | integer range scaling | Confirmed for signed input in all three functions, finding 3. |
| fov-integration | missing Ashlar config producer | Confirmed for the supplied settings when that branch is enabled, finding 2. |
| fov-integration | snake parity | Confirmed for a reversed-secondary even-grid example, finding 7. |
| fov-integration | weak input identity | Confirmed by TIFF counterexample; actual fields are already listed, finding 5. |
| fov-integration | Python/MATLAB TIFF acceptance | Confirmed source difference: Python selects series 0; MATLAB rejects multiple pages. A shared preflight restriction is legitimate if distinguished from native behavior. Warning's MATLAB evidence range is wrong, finding 6. |
| segmentation | outer-stitch relative runner/unused input_dir | Confirmed: bare relative Python filename depends on working directory; parsed input_dir is ineffective. |
| segmentation | Cellpose device/ClusterMap no-ops | Confirmed operational omissions: CUDA availability selects actual device; sqrt_pieces and runner ref_round are ineffective. |
| segmentation | generated resource evidence | Confirmed incorrect bindings, finding 6. |
| segmentation | round/symlink/Position identity | Partly covered by existing canonical-Position and identity checks. Decimal round normalization, resolved source containment, and unique resolved-parent mapping still need explicit qualification. |
| segmentation | distributed CLI no-ops | Confirmed for the inventoried candidate; attribution to deployed code remains conditional on the already documented external runner identity. |
| segmentation | Baysor shared executable chmod | Confirmed native side effect when the configured binary lacks execute permission; should be declared and require an already qualified executable. No permissions were changed by this review. |
| spot-decoding | fixed dependency settings | Partly covered: core already gives tif, fsize=[5,5,3], fsigma=1, q_score_thers=0.5, and do_reverse=true. Wrapper-specific effective bindings need improvement; these facts are not wholly missing from the bundle. |
| spot-decoding | stitch ref_round placeholder | Confirmed unnecessary scientific restriction: positional syntax is required but the stitch branch does not use this value. |
| spot-decoding | EMPTY suffix denominator | Confirmed by source-level probe, finding 4. |
| overview | generic environment provenance | Confirmed incomplete specificity: module/environment names are source-visible; installed versions and content identities remain unknown. |
| overview | truncated shared INI locations | Confirmed evidence gap, finding 6. |

**What the annotation gets right.** It preserves all 206 inventoried native files,
separates six module contracts, retains explicit unknown external implementations,
and distinguishes controller completion from child scientific completion. It
correctly identifies several consequential native issues, including the active
local-registration parser mismatch, incompatible spot-cache columns, and simple
merge cell-label collisions. These are valuable source findings. Both root
contracts remain explicitly `unvalidated`, and native execution is unsupported.

**Why the current gate accepted this result.**
`packages/iST/agents/processing/skills/process-dataset/scripts/annotation_v3.py:652-659`
requires structural validity and current reviews with no `error` findings.
It permits the retained `warning` findings. That policy explains publication;
it does not independently establish that warning severity was appropriate or
that all important claims were checked. In particular, the known dependency gap
and incorrect numerical description survived publication, and the disconnected
workflow graph was not among the retained warnings.

For semantic acceptance, prioritize source-supported dataflow, correct numerical
and row-selection rules, and evidence that supports the bound claim. Native bugs
can remain in source when accurately described and the affected route is explicitly
blocked or qualified. Re-running long review conversations or raising their round
limits does not itself address these acceptance failures. The token audit and
these findings support an unfavorable cost/quality assessment for this run; this
review does not estimate an overall annotation accuracy percentage or a benchmark
score.

**Verification record and limits.**

- Slurm job **3785514** completed the structural audit: unchanged publication
  hash, all 206 native files unchanged, seven current accepted reviews, 47 steps,
  and 53 tasks. All four workflows had zero step-to-step input bindings; the three
  intended chains are the relevant finding. The subsequent probe phase failed an
  audit-fixture assertion: a one-column whitespace CSV row was skipped by pandas.
  Adding an ordinary coordinate column fixed the fixture without changing native
  code. This job is recorded as failed, not as a successful full audit.
- Slurm job **3785518** completed with exit 0 in the existing ClusterMap environment
  (Python 3.11.16, NumPy 1.23.5, pandas 1.5.3). Six groups of source-level probes
  confirmed signed conversion, snake direction, null-to-zero conversion, noise
  selection, suffix denominators, and metadata-identity collision.
- The probe extracts exact native function ASTs or bounded native statement blocks
  into isolated namespaces. It does not test the surrounding CLI, scheduler,
  MATLAB runtime, complete TIFF processing, or biological output quality.
- The Shapely probe was skipped because that package was unavailable in the
  selected existing environment; no environment was installed. Geometry findings
  are based on source and the official predicate definition.
- Review implementation:
  `.local/checks/review-autostarfinder-v3-20260921T052114Z.py`.
  Structural and probe reports:
  `.local/checks/autostarfinder-v3-review-20260921T052114Z-structure.json` and
  `.local/checks/autostarfinder-v3-review-20260921T052114Z-probes.json`.
  Original warning evidence:
  `.local/checks/autostarfinder-v3-publication-20260921T042724Z.json`.

Acceptance should be reconsidered after targeted contract repairs and independent
checks of the affected claims. This review makes no assertion that the complete
Auto_starFinder scientific pipeline has run successfully.
