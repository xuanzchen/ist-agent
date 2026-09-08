# STATES Baseline Entry-Point Audit

Recorded: 2026-09-06. Status: source inspection; numerical baseline not selected.

Executable follow-up: Position1 source/interface preflight passed in job
`42308947`; see [the preserved evidence](../evidence/phase-2/README.md).
This confirms the native PyStar loader/schema contract, not numerical parity
or execution of the processing stages.

## Source identities and reuse decisions

| Source | Pinned commit | Contract and role | Reuse boundary |
|---|---|---|---|
| [STATES_analysis](https://github.com/ZenghuPKU/STATES_analysis) | `80fdac6e3e78bffea7b6e073c9f9c8eb533cf52b` | `tissue_upstream/core_matlab.m`; published MATLAB reference | Call as an external method after input qualification; do not copy the pipeline |
| [PyStar](https://github.com/1508324011/Pystar) | `6c4681e0af87771f6e4fa10d31715308fc813044` | `scripts/batch_pystar.py --config ... --task_id ...`; laboratory Python port | Native schema/loader preflight now; numerical baseline remains a separate decision |
| [Auto_starFinder](https://github.com/SunWenhao98/Auto_starFinder) | `4b6ce9b2b9e9f2fed57ad3197dd0e734f918c099` | Leica chemistry and Max3D configuration reference | Source evidence; no independent run claimed |
| Laboratory source snapshot | File-level digests in `config/states-pilot.toml` | `provenance/deconvolution/decon_mod.py`, `config_level2.ini`, and `codebook/genes.csv` | User-supplied local method inputs; no redistribution of this unlicensed snapshot is inferred |

The three Git checkouts contain MIT license files. Their exact license and
entry-point file digests are captured by executable preflight, together with a
clean-worktree and pinned-commit gate. This is a local source audit, not a claim
that these revisions are the latest upstream versions. PyStar configuration
values are projected at runtime under its native schema; attribution is retained
in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Published MATLAB input incompatibility

The published `new_STARMapDataset_zf.LoadRawImages` calls
`test_LoadImageStacks_zf`. That loader:

1. enumerates `round*` directories;
2. sorts matching TIFF channel filenames;
3. unconditionally reads `Nchannel = 3` files per round.

The transferred acquisition instead has separate `round2dapi` through
`round10dapi` directories, co-located DAPI in rounds 1 and 11, and only two
sequencing channels in round 11. The MATLAB launch examples also use padded
Position IDs and a source-site `addpath`. Direct invocation on the transferred
root is therefore not an acceptable baseline: directory sorting, auxiliary
channels, and the absent final readout must first be represented explicitly.

Removing DAPI from the input view leaves only two final-round files. Retaining
DAPI to satisfy a three-file loader would substitute a nuclear image for a
sequencing channel. Neither silent substitution nor fabricated raw images is
allowed. A documented adapter/provider choice is needed.

This finding is from source inspection; no MATLAB runtime or license checkout
was attempted in this preflight. A future MATLAB method requires a separate
scheduler-backed environment/license test using the site's module system.

## Native PyStar contract

The worker maps `--task_id` to the **one-based index in `fov_list`**, not the
literal FOV number. For a singleton list `[225]`, the task ID is still `1`.

Its native `ImageLoader` supports variable per-round channels using
`round_structure`. Internally it constructs a rectangular lazy tensor and a
`valid_channels_map`; a channel declared absent receives a virtual zero volume.
This internal representation is not a newly acquired image and must not erase
the absent-readout annotation in acquisition or decoding evidence.

The preflight checks the upstream schema, imports the five native stages, and
constructs the lazy input with dimensions `(round, channel, z, y, x)`. It does
not call preprocessing, registration, spot finding, extraction, or decoding.
Physical scale comes from the validated source OME metadata, converted from
micrometers to the native PyStar nanometer interface.

PyStar is not proven numerically equivalent to published MATLAB by these checks.
The MATLAB reference and the native port remain different method identities.

## Historical route and evidence drift

Read-only inspection of the surrounding workspace found:

- `starloom-work/qc/states_five_final_verification.json` describes an
  acquisition-to-PyStar/Spotiflow-to-ClusterMap route and explicitly records
  `deconvolution: false`.
- The later `starloom/pystar_configs/states_five.yaml` instead describes
  sparse-deconvolution input, native Max3D, and a different output directory.
- The configured `starloom-work/states-sparse-deconv` input directory was absent
  at this audit. Configuration-fidelity checks are not evidence that those
  deconvolved volumes or their downstream results exist.
- The old summary and newer configuration have different recorded hashes.
  They cannot be combined into the provenance of a single execution.

Consequently, historical outputs can supply regression/diagnostic fixtures but
cannot close the new baseline execution checkpoint. A new run must identify
its actual source input stage, native method, configuration, environment, and
outputs. Missing sparse input must never fall back to raw acquisition silently.

## Chemistry and result vintage

The currently pinned published STATES encoder and Auto_starFinder Leica encoder
both use terminal `GC -> 1`, `GT -> 2`. Historical Auto_starFinder evidence
records an earlier opposite assignment. Current agreement between source files
does not establish the production vintage of old reference results. Any
RNA-subtype discrepancy must retain its method/codebook identities; post hoc
label swapping to improve reference concordance is not validation.

The frozen STATES codebook has no blank targets. A blank-based FDR acceptance
policy is therefore unsupported. Existing laboratory outputs are method
references, not biological ground truth.

## Next decision

Choose which implementation is the first numerical baseline: the explicitly
named native PyStar port, or an adapter-qualified published MATLAB route.
Whichever is selected, preserve the other as a separate method/reference and
freeze the full preprocessing chain before execution. The current code can
prepare the source index and qualify the PyStar input contract without resolving
that scientific choice.
