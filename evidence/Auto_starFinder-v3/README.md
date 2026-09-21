# Published Auto_starFinder v3 result — unvalidated

These eight YAML files are byte-for-byte copies of the completed 2026-09-21
annotation, including its defects. They are not the later proposed simplified
schema. The user rejected that redesign proposal; see [handoff](../../docs/HANDOFF.md).

Source revision: `514ce35ed1f4e461deee40989e8266a27893d5e7`.
Bundle SHA-256: `4ef611a3c83448758a3cf1772bb2395c4ae39dde0cfdfddabc0034e50305a5b7`.

- [pipeline.yaml](pipeline.yaml): metadata, root artifacts, four workflows, six-module
  export index and coverage records.
- [execution.yaml](execution.yaml): shared source/config bindings, controller tasks
  and lifecycle.
- [contracts](contracts/): utilities, starfinder-core, spot-decoding, fov-integration,
  segmentation and cell-integration.

Native code is not vendored in this snapshot. Paths inside contracts refer to the
native checkout at the pinned revision, not this directory. To inspect source
anchors, use the original local workspace named in the handoff, or pair these
eight files with an exact native checkout. Keep this evidence directory intact.

Read the [independent semantic review](../autostarfinder-v3-review-20260921.md)
before relying on any contract. Its verdict is **needs changes before semantic
acceptance**. Publication and structural checks passed, but no native scientific
pipeline run or end-to-end processing qualification was performed.

The [run and cost record](../annotation-v3-20260920.md) describes the diagnostic
history. Machine-readable extracts are under `audit/`:

| File | Contents |
|---|---|
| `publication.json` | Source and document hashes, publication status and all 23 retained warning findings; local root/task paths omitted. |
| `cost.json` | Selected reconciled usage totals and module aggregates; no transcript bodies. |
| `structure.json` | Independent source-preservation and workflow-edge inspection. |
| `probes.json` | Six source-level behavioral counterexamples and the explicitly skipped Shapely probe. |
| `layout.json` | File sizes, fields, step/task IDs and repetition statistics. |
| `handoff-verification.json` | Fresh focused tests and snapshot identity verification before GitHub handoff. |

`checks/` preserves the original local audit programs for inspection. They assume
the original `.local/checks/` location and retained local workspaces/environments;
copy them back to that location to reproduce them on this machine. Some also
require the retained transcripts, which are not included in Git. Run Python through
Slurm. The scripts are evidence of how the audit was performed, not a portable
zero-setup benchmark. Original audit logs and working copies remain local.
