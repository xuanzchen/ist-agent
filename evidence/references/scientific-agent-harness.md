# Scientific agent and Magenta package source review

2026-09-17. Source inspection, not a runtime or scientific benchmark. SpatialAgent,
Biomni and Orion were shallow/sparse-cloned under `.local/references/`; selected
implementation directories were fetched without installing or running their agents.
Existing references, Magenta packages and iST runtime behavior were preserved.

## Inspected revisions

| Source | Actual checkout |
|---|---|
| SpatialAgent | `e51ec0f6b1e5c8ddbc52dae846031fbc04d3c9d6` |
| Biomni upstream | `400c1f366b96a35ca253e13c9b06c5076af41d65` |
| Orion | `e7b0a190de2b69649701186541707d2413efb04c` |
| Bio-Babel-toolkit | `755339bcf41e612ae93b8364ec013164d2ddbc90` |
| Magenta | `e00f693d409042ff807f1b4c3f8858ef4d21e9ad` |
| MagentaPackages | `46d2e31426bd59d12ebd5e6ac07d1d24724ff769` |

The reference catalog records these inspected snapshots. Checkout contents were
not modified by the review; the catalog was synchronized on 2026-09-20.

## Scientific agents

- **SpatialAgent:** [method skill](https://github.com/Genentech/SpatialAgent/blob/e51ec0f6b1e5c8ddbc52dae846031fbc04d3c9d6/spatialagent/skill/spatial_domain_detection.md)
  specifies prerequisites, method choices, parameters, calls and expected files.
  [Skill selection](https://github.com/Genentech/SpatialAgent/blob/e51ec0f6b1e5c8ddbc52dae846031fbc04d3c9d6/spatialagent/agent/skills.py)
  retrieves Markdown guidance. The [agent](https://github.com/Genentech/SpatialAgent/blob/e51ec0f6b1e5c8ddbc52dae846031fbc04d3c9d6/spatialagent/agent/spatialagent.py)
  then includes referenced tools in context, executes generated Python/Bash and feeds
  observations back through a small plan/act graph. Figure interpretation can enrich
  observations. Tool retrieval is context selection, not execution isolation.
- **Biomni upstream:** [A1](https://github.com/snap-stanford/Biomni/blob/400c1f366b96a35ca253e13c9b06c5076af41d65/biomni/agent/a1.py)
  combines resource selection with a generate/execute loop and optional bounded
  self-critique. [Retrieval](https://github.com/snap-stanford/Biomni/blob/400c1f366b96a35ca253e13c9b06c5076af41d65/biomni/model/retriever.py)
  considers tools, data, software and know-how; configuration also loads available
  know-how into the prompt. [The sgRNA guide](https://github.com/snap-stanford/Biomni/blob/400c1f366b96a35ca253e13c9b06c5076af41d65/biomni/know_how/sgRNA_design_guide.md)
  gives a conditional search/design procedure with concrete data fields and calls.
  Self-critique uses the same LLM; it is not independent experimental validation.
- **Orion:** [task configuration](https://github.com/Genentech/Orion/blob/e7b0a190de2b69649701186541707d2413efb04c/config/vmware_cell.yaml)
  combines image-processing guidance, tool/subagent bundles, step limits and workflow
  memory settings. [Agent code](https://github.com/Genentech/Orion/blob/e7b0a190de2b69649701186541707d2413efb04c/sweagent/agent/orionagents.py)
  connects CLI/desktop execution with optional GUI workers and workflow extraction.
  [Viewer guidance](https://github.com/Genentech/Orion/blob/e7b0a190de2b69649701186541707d2413efb04c/subagents/image_viewer/prompt.py)
  describes actual zoom/pan operations. This supports inspecting intermediates and
  modifying analysis workflows; it does not by itself establish iST comparability.
- **Bio-Babel-toolkit:** [skill](https://github.com/Bio-Babel/bio-babel-toolkit/blob/755339bcf41e612ae93b8364ec013164d2ddbc90/skills/r2py-skills/SKILL.md)
  connects domain references to concrete scripts and parity checks. The
  [supervisor](https://github.com/Bio-Babel/bio-babel-toolkit/blob/755339bcf41e612ae93b8364ec013164d2ddbc90/supervisor/loop.py)
  reads state, checks artifacts and resumes sessions with bounds/stall detection.
  Optional implementation fan-out and adversarial review are specific facilities;
  the numbered steps are not a chain of thirteen independent agents.

## Magenta packages and host orchestration

Links below identify the inspected revisions, not claims about a later release.

- **AutOmicScience:** [package.toml](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/AutOmicScience/package.toml)
  registers skills, tools, system prompt and runtime components; profiles select
  domain families. [omics-shared](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/AutOmicScience/skills/omics-shared/AutOmicScience/SKILL.md)
  routes methods and distinguishes executable, dependency-gated and recipe-only paths.
  [Spatial QC guidance](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/AutOmicScience/skills/spatial/AutOmicScience/assets/references/spatial_qc.md)
  contains specific API calls, panel/coordinate caveats and diagnostic outputs.
  `omics_compute` dispatches implemented subcommands into declared environments;
  other recipes use agent-written code. The [system prompt](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/AutOmicScience/system-prompt/AutOmicScience/SYSTEM.md)
  requests the host research-orchestration skill for complex work. Its evidence
  helper explicitly notes that automatic evidence harvesting is not connected;
  currently the agent reads reports printed to stdout.
- **ClaudeScience:** the [scvi-tools skill](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/ClaudeScience/skills/scvi-tools/ClaudeScience/SKILL.md)
  contains concrete usage/version guidance. Its `kernel.py` is a small data-writing
  compatibility helper, not an embedded agent or model-training engine. HcpMagnet
  registers the skill resource; the host agent writes and executes analysis code.
- **Biomni package:** [manifest](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/Biomni/package.toml)
  registers three skills; Python functions and guides accompany them. It imports
  selected upstream capabilities, not upstream A1's separate LangGraph agent loop.
  Bundled Python functions are not automatically distinct HCP tool registrations.
- **PantheonOS:** [segmentation skill](https://github.com/Minions-Land/MagentaPackages/blob/46d2e31426bd59d12ebd5e6ac07d1d24724ff769/PantheonOS/skills/cell-segmentation/PantheonOS/SKILL.md)
  routes to per-method instructions and environments. Its example counts/timings
  and qualitative rankings should not be inherited as iST validation evidence.
- **Host orchestration:** [research-orchestration](https://github.com/Minions-Land/Magenta/blob/e00f693d409042ff807f1b4c3f8858ef4d21e9ad/HarnessComponentProtocol/skills/research-orchestration/pi/SKILL.md)
  uses session Todo for planning and chooses optional workers/workflows. The
  [workflow runtime](https://github.com/Minions-Land/Magenta/blob/e00f693d409042ff807f1b4c3f8858ef4d21e9ad/HarnessComponentProtocol/tools/sub-agent/magenta/workflow/orchestrator.ts)
  has executable presets, worker results/events, timeouts and persisted artifacts.
  `adversarial_verify` computes verifier agreement; `generate_and_filter` ranks
  evaluator scores. Neither agreement nor LLM scoring is a scientific accuracy metric.

## Implications for iST

Source inspection informed the following boundaries. Role-loading status was
updated on 2026-09-20; native execution integration remains unfinished.

- Current [role assembly](../../scripts/magenta-paths.mts) loads each role's skill,
  shared iST knowledge and Magenta's research-orchestration skill. All roles have
  read/write/edit/bash/Todo plus five iST interfaces; source annotation restricts
  tools to the five host tools. toolSearch/teammates/experiment remain disabled.
  Three role folders are separate session profiles; annotation explicitly coordinates
  writer and reviewer sessions without a general multi-agent workflow.
- Processing now ties preparation and annotation guidance to native files,
  deterministic checks and reviewed artifacts. Native submission/recovery and
  scientific QC procedures still need integration and real-data qualification.
- Reuse Magenta's planning/code/optional review facilities through a deliberately
  tested profile. Keep measurement-policy restrictions at relevant mutation points;
  tool visibility alone is not filesystem/process isolation.
- Separate agent orchestration (hypotheses, implementation, review) from native
  compute orchestration (FOV arrays, stage dependencies, Slurm recovery). A FOV is
  normally a compute task, not an LLM worker. Todo owns the agent plan; job records
  own observed execution state, without duplicating the plan in another ledger.
- Keep the three role entry points and native pipeline layouts. Next prove one real
  Auto_starFinder diagnose/modify/execute/recheck case with unchanged measurement
  policy, then broaden capability. Reuse a host worker for independent review only
  when the task benefits; a new package-level supervisor is not established as necessary.
