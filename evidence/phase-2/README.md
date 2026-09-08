# Phase-Two Preflight Evidence

This directory records source/method qualification, not numerical processing
or scientific acceptance. The first successful real-source job is `42308947`
on the `xiaojie` CPU partition. It passed 38 tests and qualified the Position1
input/interface scope in [the receipt](preflight-42308947/receipt.json).

## Preserved attempts

| Job | Scheduler outcome | Interpretation |
|---|---|---|
| `42307751` | Failed | All 31 then-existing tests passed; real input resolution rejected the incorrect assumption that companion DAPI directories contained Position subdirectories. The source-layout rule and regression fixture were corrected. |
| `42308069` | Cancelled by the implementation agent | 31 tests and 43 TIFF checks completed. Full-document Python OME object construction approached the 16 GiB allocation. Stopped to replace object materialization with full-source streaming XSD validation. This was not a scientific rejection or an observed OOM termination. |
| `42308771` | Failed | 36 of 37 tests passed. The native validator correctly rejected a negative scale, but the adapter exposed a different exception type than the test expected. The adapter now normalizes that error and closes the streaming file on exceptions. Real input preflight did not start. |
| `42308947` | Completed, exit 0 | 38/38 tests; 43 TIFF identities/layouts; all 11 complete source OME documents validated; three clean pinned method checkouts; native PyStar schema, stage imports, and lazy input construction passed. |

Slurm reported `MaxRSS=16759412K` for the cancelled batch step and
`MaxRSS=2661884K` for the successful batch step. These are whole-job accounting
observations, including environment/test work, not a controlled parser benchmark.
The successful batch elapsed time was 00:03:09.

## Artifact scope

The successful receipt, native source index, method audit, and native PyStar
preflight summary are byte-identical copies of generated records. The first
failure receipt is also retained. `run-index.json` identifies scheduler logs
and the successful receipt by SHA-256.

The runtime configuration, complete environment inventory, implementation
snapshot, build logs, and original logs remain under ignored `.artifacts/`
and are hash-referenced by the successful receipt or run index. This compact
evidence directory is not a self-contained release crate; a future accepted
TrialCrate must package all required identities and reconstruction inputs.

No reserved FOV pixels or processing results were read. Shared source OME
metadata were necessarily traversed during whole-document validation. The
prospective reservation is not a qualified scientific held-out split.

No deconvolution, registration, spot finding, extraction, decoding, segmentation,
assignment, SpatialData export, Magenta execution, or reviewer decision was
performed by these preflight jobs.
