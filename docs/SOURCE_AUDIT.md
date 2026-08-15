# STATES and MERFISH Source Audit

> **Status:** Passed on the registered development site
>
> **Recorded:** 2026-08-14
>
> **Scope:** Representative native-format, metadata, codebook, and lineage
> checks; not whole-dataset validation, biological ground truth, or an S5
> fixture

The source audit connects the standards design to actual STATES and MERFISH
bytes without placing deployment paths in portable configuration. It resolves
logical dataset handles through the private site registry, opens sources only
for reading, writes all outputs to an ignored run directory, and verifies that
source stat identities are unchanged after the audit.

## Registered Evidence

The portable selection is declared in
[`config/source-audit.toml`](../config/source-audit.toml). Its content identities
are frozen in
[`evidence/phase-1/source-selection-manifest.json`](../evidence/phase-1/source-selection-manifest.json).
The latter contains 12 logical asset/relative-path pairs, byte counts, and
SHA-256 digests. It contains no absolute site paths or raw data.

The selection covers:

- one STATES round-1, Position-1, channel-00 TIFF volume;
- the full STATES round-1 OME-XML metadata document;
- the laboratory STATES codebook;
- one MERFISH readout DAX and its INF, XML, offset, and power companions;
- the MERFISH data-organization table and native codebook; and
- the normalized MERFISH silver-reference dataset and FOV metadata records.

These files were selected to exercise format and semantic boundaries. They are
not evaluation units and are not licensed or packaged as a distributable
fixture.

## Executed Checks

| Check | Observed result |
|---|---|
| Frozen source identity | All 12 selections matched their checked-in byte counts and SHA-256 digests |
| STATES TIFF | 42 pages, shape 42 x 3072 x 3072, uint8 |
| STATES OME | Official schema validation passed; 252 images, C=4, Z=42, Y=X=3072, uint8 |
| STATES sampling | XY 0.09463529794855095 micrometers; z 0.37289 micrometers |
| STATES codebook | 6,038 rows with 6,038 unique targets and 6,038 unique 14-base codes |
| MERFISH DAX | 22 x 2048 x 2048, little-endian uint16, 184,549,376 bytes; all companions present |
| MERFISH acquisition grid | 24 primary rows, rounds 0-7, colors 546/638/749 nm, eight descending-z rows |
| MERFISH codebook gap | 385 rows, 22 readouts, 78 blanks; imaged `V0020T8B1` and `V0024T8B1` absent from the codebook |
| MERFISH silver lineage | Source run matched; 526 FOV rows; buffered split counts 328/29/67/58 |
| Read-only execution | Every selected file had identical device, inode, byte count, mode, and mtime before and after reading |

The final executable receipt was produced by Slurm job `39059825` on the
`xiaojie` CPU partition. Its environment used the same pinned formats stack as
the compatibility probes.

## Immutability Interpretation

The catalog and site registry label all source assets read-only, and the audit
performs no source writes or copies. The current filesystem modes nevertheless
contain write bits for every selected file. Therefore immutability is enforced
by the agent contract and verified by before/after identity checks, but it is
not yet enforced physically by storage permissions. A later deployment policy
should add storage-level protection without changing the scientific identity
of the files.

## Limits on Claims

This audit establishes that the standards crosswalk is grounded in actual
source formats and selected metadata. It does not establish:

- complete integrity of all 252 STATES FOVs or 809 MERFISH source tiles;
- complete raw-to-reference lineage for every transcript, polygon, assignment,
  or count;
- scientific correctness of registration, decoding, segmentation, or cell
  assignment;
- independent biological truth for the automated MERlin-derived reference;
- an accepted licensing and redistribution policy; or
- creation of the planned content-addressed S5 fixture.

## Reproduction

On the current cluster, bind the logical catalog through an ignored site
registry and submit:

```bash
sbatch --export=ALL,IST_AGENT_SITE_REGISTRY="$PWD/.local/site-registry.toml" \
  slurm/test-source-audit.sbatch
```

The script selects `xiaojie`, creates or reuses a hash-addressed micromamba
environment with job-local caches, and writes only below `.artifacts/`.
