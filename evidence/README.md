# Validation scope

Retain concise, reproducible evidence here rather than job logs or model transcripts.
Old runs, annotation rounds and model transcripts were removed at the user's
request through 2026-09-19. Original inputs, source pins, environments, tests and
the final Auto_starFinder contracts remain. Pruned runs are not reproducible
benchmark bundles.

The retained annotation pair is [pipeline.yaml](Auto_starFinder/pipeline.yaml)
and [execution.yaml](Auto_starFinder/execution.yaml); v1 remains in Git commit
`3d041484007a7f03128a4b8bfd7025e0351c44e6`. Paths inside these snapshots refer to
native Auto_starFinder source at `514ce35ed1f4e461deee40989e8266a27893d5e7`, not
this evidence directory. Keep the pair beside that checkout when inspecting it.
These are unchanged agent outputs, not processing-approved contracts. Source
spot checks found omitted registration methods/settings, incorrect voxel-window
and intensity-filter descriptions, and incomplete output paths. The declared
standalone detection-to-decoding route also overlooks a five-versus-six-column
spot-cache mismatch; this failure path is inferred from source, not reproduced
in MATLAB. Passing schema checks and model review did not establish semantic
completeness. Resolve these gaps before using the pair for native processing.

For source-backed skill and orchestration comparisons, see the
[scientific-agent and Magenta package review](references/scientific-agent-harness.md).
This is code inspection, not an agent benchmark.

## Available inputs

Collection recipes and provenance are in [config/data](../config/data/). Local
inputs are ignored under `data/raw-tests/` and `data/examples/`:

- Vendor OIR/OIB/VSI/LIF/CZI/ND2 fixtures and author-provided OME-TIFF companions.
- PIPEFISH MERFISH U2-OS and ISS mouse-brain archives plus reusable extracted inputs.
- STARmap PLUS source TIFF stacks, codebook/metadata and a separately identified
  3D ROI. The author already deconvolved these images; they are not camera-raw data.

## Coverage and limits

The [v3 source-annotation acceptance record](annotation-v3-20260920.md) covers the
new bundle format, isolated module sessions and multi-pipeline test entry. The
earlier v2 results and budgets below describe their original runs.

The exact completed v3 Auto_starFinder output is retained separately in
[Auto_starFinder-v3](Auto_starFinder-v3/README.md), with machine-readable audit
extracts. The [independent semantic review](autostarfinder-v3-review-20260921.md)
requires changes before semantic acceptance. See [handoff](../docs/HANDOFF.md)
for the user's rejection of the later proposed schema redesign.

2026-09-20: all 110 regression tests passed in Slurm job 3771006 using the four
existing environments specified in [operations](../docs/OPERATIONS.md#development-and-data).
Shell syntax, 17 TypeScript syntax checks and all three production Magenta role
assemblies passed. The final annotation pair passed native-source inspection and
matched the published snapshots byte for byte. These checks made no model requests.

Annotation coverage includes strict schemas, Python/notebook inventory, local
parameters, workflow/task references, source anchors, typed handoffs and source
integrity. Production coordinator fault tests cover partial publication, checkpoint
recovery, bounded transport retries, persistent outages, refusal, budgets and cleanup.
A saved accepted review remains authoritative if the final stream fails. Interrupted
calls consume budget without being counted as unsuccessful semantic repairs.
Earlier diagnostic checks in job 3764999 covered seven error-classification cases
and a local HTTP body interruption without retaining sensitive request content.
Final contract provenance cannot depend on disposable logs.

The real source-only attempt used a clean checkout at
514ce35ed1f4e461deee40989e8266a27893d5e7 in
`.local/workspaces/autostarfinder-source-only/Auto_starFinder/`, with no existing
contracts or resumed conversation at initialization. Magenta/GPT-5.6-sol high with
a 272,000-token window produced scientific v2 and execution v1 contracts covering
26 scientific steps, 12 workflows and 26 native tasks. Review findings decreased
12 → 7 → 3 → 0. Publication completed in Slurm job 3764967; job 3764987 independently
inspected the pair, verified all 206 source files unchanged and confirmed trace cleanup.
The retained v1 contract in `.local/workspaces/autostarfinder/` is unchanged.

This attempt required manual transport recovery and a budget extension: ten role
invocations (two interrupted), 325 tool calls and about 57 active minutes. Later
telemetry observed connection resets and connect timeouts; the first two
`terminated` errors did not retain their underlying causes. New automatic task
recovery is fault-tested, not yet validated by a fresh unattended real-model run.
Default annotation budgets are now 12 invocations, 400 tool calls and 75 minutes
inside an 80-minute allocation. Both contracts remain scientifically `unvalidated`;
no real GBM pipeline was run.

Preparation tests reproduce the native multi-sample count/offset defect and check
single-JOB configurations retaining the full sample registry. Earlier Magenta SDK
checks covered role tool isolation, resource/task inspection and session resumption;
their discarded transcripts do not establish native child-job recovery or scientific QC.

All 223 retained input/metadata files remain available; their SHA-256 values were
verified against the originals during the preceding data relocation. This is
software/preservation validation, not a fresh full real-data pipeline benchmark.

Regression tests cover input semantics, counts, run identity, recovery, diagnostics,
candidate comparisons and delivery. MERFISH has three example FOVs with prior
development exposure. STARmap has one ROI and no independent validation FOV.
ClusterMap outputs molecule groups without a reference membrane segmentation.
Image-reading support does not establish diagnostic accuracy. See
[scientific limits](../docs/KNOWLEDGE.md#qualified-method-limits).

The [Auto_starFinder review](references/auto-starfinder-54a2da3.md) records source
interfaces and limitations at a fixed commit, not real-data execution qualification.
This verifies software boundaries and native contract inspection. No model-driven
scientific development, new real-data analysis or Auto_starFinder Slurm graph was
executed in this refactor; those need separate end-to-end validation.

## Processing design source check

On 2026-09-17, Slurm job 3742179 loaded the native generator at Auto_starFinder
commit 514ce35ed1f4e461deee40989e8266a27893d5e7 and rendered a synthetic config only.
Starting from that revision's batch_config.upstream.ini, replace JOB sections with
JOB_001/sample_a and JOB_002/sample_b; set samples to {sample_a: 2, sample_b: 5},
enable only global_reg and prepare_tile_config, and set gr_array_tasks=1,
gr_chunk_tasks=100, gr_parallel_tasks=2. Native load_config reports FOV counts 2/5
and position offsets 0/2; render_submission_script generates task counts 5/5 and
tile position offsets 2/2. Its rendering loop retains the last sample from the
preceding validation loop. The mismatch was reproduced without submitting the
generated shell or executing numerical methods. Upstream sources were not modified.
The temporary probe was removed; [the processing design](../docs/PROCESSING.md)
uses this case as a required pre-submission check and records the supported scope.
