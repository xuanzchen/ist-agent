# iST Agent

Build the three-agent product in [docs/PLAN.md](docs/PLAN.md): pipeline building,
pipeline optimizing and pipeline processing. Use English in the repository and
the user's language in conversation. Finish the usable agent before memory research.

- Magenta owns the model/session loop; `packages/iST/` supplies scientific capabilities.
- Give each agent its own instructions and skills; reuse existing shared tools.
  Keep new role code local until actual reuse justifies extracting common code.
  Load roles through `scripts/ist`; preserve native pipeline layouts and require
  `pipeline.yaml` for science/provenance and `execution.yaml` for native configuration
  and scheduling. Contract inspection is not native execution.
- Keep source annotation independent of repository-specific configuration and task
  conventions. Generic contracts describe them; optional native checks stay local.
- Use structured observations to drive agent modifications and verify their effects.
  Ground decisions in sources and computed evidence. Preserve assay, codebook,
  coordinates, molecule identities and cell/group semantics.
- Building establishes a baseline; optimizing tests evidence-based changes against
  it. Fix evaluation criteria and independent validation before selecting a release.
- Follow [processing design memory](docs/PROCESSING.md) for processing work.
  Execute the selected pipeline and monitor quality; measurement changes create
  a separate pipeline copy. Preserve comparability across the study's samples.
- Keep raw inputs and source provenance. Preserve uncommitted code and installed
  dependencies. Changed inputs, parameters or code require a new run identity.
- Use Slurm and existing interpreters for execution; no required environment manager.
  Keep local workspaces in `.local/workspaces/`, check logs in `.local/checks/`,
  and credentials, settings, dependencies and runs outside the public source tree.
  Successful source annotation retains native code and the final contracts by
  default; keep unfinished checkpoints for resume and traces only when requested.
