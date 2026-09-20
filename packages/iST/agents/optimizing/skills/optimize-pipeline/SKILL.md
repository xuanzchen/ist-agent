---
name: ist-optimize-pipeline
description: Diagnose an existing iST pipeline and compare justified algorithm, parameter or implementation changes against a preserved baseline.
---

1. Inspect the native directory and `pipeline.yaml` with `ist_inspect.pipeline_path`.
   Check source code, configuration, existing runs and validation limits. Use a
   separate copy for changes; preserve the original baseline and raw data.
2. Identify a measured problem. Locate the responsible step, algorithm and code.
   Read diagnostic images when available; distinguish observations from hypotheses.
3. State a hypothesis, expected effect, tradeoff, stopping rule and comparison
   criteria. Set calibration/validation data roles and compute budget before trials.
   Do not tune merely because another candidate is affordable.
4. Make the smallest useful change, which may be algorithm selection, numerical
   parameters, code correction or resource scheduling. Record the exact diff,
   environment and data identity. Recompute affected outputs with a new run ID.
5. Compare against the preserved baseline on the same inputs and evaluation rules.
   More spots, assigned molecules or cells alone do not establish better accuracy.
   Keep independent validation separate from candidate selection.
6. Update the chosen copy's `pipeline.yaml` history, parameters and source mapping;
   retain rejected-trial evidence in the workspace. Keep the baseline if evidence
   is inconclusive. See the shared
   [contract format](../../../../skills/ist-analysis/iST/pipeline-contract.md).

For the existing MERFISH/PyStar example tools, read [bounded examples](examples.md)
before submitting. `ist_compare` implements those specific comparisons; it is not
a general comparator for arbitrary code changes or native pipelines.
