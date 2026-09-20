# Auto_starFinder native preparation

Read for `generator_upstream_pipeline.py` revisions with a static STEP_SPECS registry
and generated `submit_when_ready` commands. The older `generate_pipeline3.py` entry
has a different interface. Do not substitute revisions or import pipeline code
during contract inspection.

Keep reviewed algorithm/parameter/file descriptions in the native copy's pipeline.yaml.
Keep INI/CLI bindings, native jobs, Slurm and lifecycle facts in execution.yaml.
This reference covers preparation and checks. Bind `batch_config.upstream.ini` in
the workspace; the default INI contains another user's paths and selected steps.
Review every enabled `run_*` flag, its wrapper, scientific parameters and expected
inputs before adapting paths. `samples` is an ordered JSON map of names to FOV
counts. JOB_* project_name must reference that map. Position offsets are cumulative
across the registry; array task counts may exceed FOV counts (`*_array_tasks`).

Generate, without submission, using the selected interpreter inside an allocation:

```bash
python Auto_starFinder/01_upstream_pipeline/generator_upstream_pipeline.py \
  --config batch.ini --output jobs.sh
```

Use new output names when config changes. Inspect the result through:

```json
{"subcommand":"inspect","pipeline_path":"Auto_starFinder","native_config":"batch.ini","generated_script":"jobs.sh"}
```

`native_tasks` compares ordered contexts, enabled stages, array chunks, task offsets,
position offsets, dependencies and native arguments. It fingerprints source/config/
shell/wrappers and reports explicit issues; no native code or generated shell is
executed. `task_contract_valid` proves only those checks. The helper also runs directly:
`python scripts/inspect_autostarfinder.py --pipeline-root ... --config ... --generated-script ...`
(script path is relative to this skill). Unknown registry/shell formats require
inspection rather than guessed execution. The native generated shell is executable
code; task inspection is not a security audit or comprehensive code identity.

At revision 514ce35, a 2-FOV/5-FOV multi-sample probe renders 5/5 tasks and incorrect
first-sample tile offsets. The validator catches this before submission. It does
not patch upstream. Use separate single-sample native configs when compatible with
the study's tile metadata, or route a reusable generator correction to building.
Never reset registry position offsets to zero merely to make a check pass.

Before numerical execution, reconcile actual rounds/channels/Z, axes/voxel scale,
codebook orientation, stage inputs and output destinations. This helper does not
infer those semantics. Inspect native wrapper SBATCH settings and environment
activation as well as INI resources. A wrapper may select MATLAB, Python, Fiji or
hard-coded environments independently of the generator's Python interpreter.

In 514ce35, `core_programs/starFinder/new_EncodeBases.m` implements three-channel
Olympus/Leica_rj maps. The retained four-channel STARmap PLUS example has a different
encoding table. Matching TIFF geometry does not qualify decoding; use compatible
assay data, or explicitly limit a real-data run to compatible image-processing steps.
