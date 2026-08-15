# Phase-One Evidence

This directory contains small, portable evidence records that may be reviewed
without access to the development storage site. It never contains raw pixels,
large derived arrays, credentials, absolute site paths, or protected benchmark
labels.

`source-selection-manifest.json` freezes the logical asset ID, relative path,
byte count, and SHA-256 digest of each representative STATES and MERFISH file
used by the phase-one source audit. The executable audit compares current source
bytes with this record and fails closed on drift.

Detailed per-run receipts and generated fixtures remain under ignored
`.artifacts/` directories. The durable execution index and compatibility report
record their digests, package versions, scheduler job IDs, and scientific scope.

`model-environment-trials.json` retains rejected environment and model
projections as negative evidence. A technically passing model remains
scientifically unqualified for iST until assay-specific evaluation promotes it.

`run-index.json` binds the passing scheduler runs, receipt digests, environment
definitions, explicit Linux locks, source selection, and aggregate report.
