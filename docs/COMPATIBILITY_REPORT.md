# Phase-One Standards Compatibility Report

> **Status:** Passed: 9 of 9 declared probes and 46 of 46 assertions
>
> **Recorded:** 2026-08-14
>
> **Scope:** Bounded interoperability fixtures and representative source
> evidence; not an end-to-end pipeline or a scientific performance claim

Phase one tests whether the proposed standards layer can be executed with
pinned software before it becomes an agent contract. Each passing claim is
limited to the fixture and package versions in its immutable JSON receipt.
Failures encountered while selecting the model environment remain negative
evidence rather than being erased.

## Passing Gates

| Probe | Assertions | Slurm job | Bounded claim |
|---|---:|---:|---|
| `native-ome` | 6/6 | `39060507` | Native DAX companions and generated OME-TIFF metadata can be inspected without source mutation |
| `spacetx` | 4/4 | `39060374` | A small cyclic acquisition validates against the official schema and loads through starfish |
| `ome-zarr` | 6/6 | `39060507` | OME-NGFF 0.5 images, labels, multiscales, and transformations round-trip across independent readers |
| `spatialdata` | 6/6 | `39060507` | Images, labels, points, shapes, tables, coordinate systems, and transformations survive a SpatialData snapshot |
| `count-integrity` | 8/8 | `39060507` | Integer counts, identifiers, and normalization state survive H5AD and Zarr round trips and storage inspection |
| `metadata-crosswalk` | 4/4 | `39060507` | Partial assay metadata produces evidence states and missing-field output without invented values |
| `tool-contract` | 4/4 | `39060507` | A deterministic native CLI and CWL adapter agree on inputs, outputs, parameters, and exit semantics |
| `bioimageio-model` | 4/4 | `39068787` | A declared model projection preserves digests and reproduces the official test tensors |
| `provenance` | 4/4 | `39060507` | A baseline and child trial validate as an RO-Crate and retain execution, review, environment, and decision links |

The aggregate report was produced by Slurm job `39069806` from the exact nine
receipt paths and was configured to fail unless every catalogued probe passed.
The separate representative source audit passed 9 of 9 assertions in job
`39059825`; its findings are reported in
[`SOURCE_AUDIT.md`](SOURCE_AUDIT.md).

## Validated Runtime Identities

The formats receipt group records AnnData 0.12.19, h5py 3.16.0, numpy 2.4.6,
OME types 0.6.3, ome-zarr 0.15.0, pandas 2.3.3, PyArrow 24.0.0,
SpatialData 0.7.3, tensorstore 0.1.84, tifffile 2026.3.3, and Zarr 3.1.6.
The relevant contract and provenance consumers are cwltool
3.2.20260413085819, rocrate 0.15.1, and roc-validator 0.11.3. The SpaceTx
receipt uses starfish 0.4.0 and slicedimage 4.1.1.

The accepted BioImage.IO fixture is `affable-shark/1.2`, format 0.5.7, using
its declared TorchScript weights with SHA-256
`8410950508655a300793b389c815dc30b1334062fc1dadb1e15e55a93cbb99a0`.
It passed with BioImage.IO Core 0.10.4, BioImage.IO Spec 0.5.10.2, numpy
1.26.4, PyTorch 1.13.1 CPU, and MKL 2024.0. The environment definitions and
the exact Linux conda URL exports are under [`environments/`](../environments/).

## Model Selection Evidence

The first official candidate, `efficient-raccoon/0.1.0`, required a large
Python architecture environment. After its dependencies were made importable,
the official expected output still failed at the model-declared tolerance on
both CPU and GPU. The CPU trial disagreed in 3,360 of 131,072 values with a
maximum absolute difference of 0.00099379; the GPU trial disagreed in 3,362
values with a maximum absolute difference of 0.00099435. The tolerance was not
relaxed.

The accepted technical candidate instead exposes a model-declared TorchScript
projection for its model-declared PyTorch generation. The full trial chain,
including dependency, ABI, remote-service, and unsupported-weight failures, is
retained in
[`model-environment-trials.json`](../evidence/phase-1/model-environment-trials.json).
Technical interoperability does not qualify this generic fluorescence nuclei
model for any STATES or MERFISH processing stage. Its iST scientific status is
`unqualified`.

## Known Limitations

- The probes use deliberately small generated fixtures. They do not establish
  full-pipeline correctness, biological accuracy, scalability, or
  generalization across instruments, tissues, or assays.
- The SpatialData 0.7.3 reload emits the classified
  `ome-zarr-label-parent-unresolved` warning even though arrays and the element
  inventory reload correctly. The claim is not warning-free label-link
  interoperability.
- The published SpaceTx FOV schema limits x and y to 3,000 pixels, whereas a
  STATES frame is 3,072 x 3,072. The small probe passes, but a lossless full-FOV
  strategy is unresolved. SpaceTx also does not distinguish an explicit zero
  codebook cell from an omitted cell without an additional full-grid record.
- The metadata fixture resolves 11 of 19 profiled fields and reports the other
  eight as unresolved. No single official validator covers the composed REMBI,
  MITI, MIFA, and EMBL-EBI reporting profiles.
- The BioImage.IO candidate is a technical serialization fixture, not an
  accepted segmentation algorithm for either development assay.
- The iST provenance vocabulary exercised by the RO-Crate probe is a narrow
  project extension. It is not a new community standard.
- The source audit is representative rather than exhaustive. It does not
  create the planned S5 fixture or validate every raw-to-silver relationship.
- Source immutability is currently contractual and checked by before/after
  identities; filesystem write bits show that storage does not yet enforce it.
- Study, sample, specimen, slide, preparation, contributor, and publication
  metadata still require scientific input that cannot be recovered safely
  from filenames.
- Explicit locks record the validated Linux conda packages. Direct PyPI pins
  remain in their environment YAML files, and full transitive hash locks and
  multi-platform locks are future release work.

## Reproduction and Durable Index

The commands and scheduler contract are documented in the repository
[`README.md`](../README.md). Detailed fixtures and receipts remain under the
ignored `.artifacts/` tree because they can include generated arrays. The
checked-in [`run-index.json`](../evidence/phase-1/run-index.json) binds their
relative locators and SHA-256 digests to the scheduler jobs, environment
definitions, explicit locks, source manifest, and aggregate result.
