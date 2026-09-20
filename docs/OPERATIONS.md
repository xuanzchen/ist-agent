# Operations

Use Slurm for Python, tests, installation and numerical work on this cluster.

## Setup

- Copy [the site template](../config/site/agent.example.json) to
  `.local/agent-site.json`; bind datasets, pinned sources, numerical interpreters
  and Slurm resources. Override with `IST_AGENT_SITE_FILE`.
- Magenta loads from `.local/references/Magenta` or `MAGENTA_REPO_ROOT`.
  Tested revision: `e00f693d409042ff807f1b4c3f8858ef4d21e9ad`.
  Put Node and Python 3.11+ with PyYAML and jsonschema 4.x on PATH. `IST_MAGENTA_ENV` optionally adds
  an environment's `bin/`; absent Node, this site falls back to its installed host.
- Numerical methods use `numerical_python` directly. No particular environment
  manager is required. See [dependencies and pins](../environments/README.md).
- [Reference repositories](../config/external-repositories.tsv) remain separate
  checkouts; restore needed pins with
  `bash scripts/restore-references.sh .local references/Magenta references/Pystar`.
  Keep references intact and modify native working copies inside a user workspace.

## Use

Put `scripts/ist` on PATH and enter a workspace:

```bash
ist building "Inspect the acquisition and develop a pipeline"
ist optimizing "Inspect Auto_starFinder/pipeline.yaml and review its configuration"
ist processing
ist processing annotate ./Auto_starFinder
ist status
ist report
```

An explicit role selects its instructions, skills, tools and session. Without a
role, `ist` defaults to building (`IST_AGENT_ROLE` can override). Repeating
`ist optimizing`, for example, resumes only that role. Old untyped session pointers
are preserved but not resumed across role boundaries. The entry allocates Slurm
resources when needed. Exit with `/quit`; submitted jobs persist.

`processing annotate` creates one durable task under `.ist/tasks/annotate-NAME-DATE-ID/`.
It scaffolds pipeline.yaml (v2) and execution.yaml (v1), checks their references,
and reviews source before publication. Inventory statically reads Python/notebooks;
Auto_starFinder's registry adds execution checks. Generic semantic coverage still needs review.
Resume with `ist processing annotate ./Auto_starFinder --resume .ist/tasks/TASK_ID`.
While unfinished, the task retains draft/state, numbered handoffs and two separate
role sessions. Writer edits receive lightweight feedback; full checks gate each
new invocation. `IST_ANNOTATION_MAX_ROUNDS` changes the total budget (default 12,
including interrupted calls); resumption does not reset it. The regular Processing
conversation is preserved. Source review is separate from scientific validation.

On successful publication, only native code, `pipeline.yaml` and `execution.yaml`
remain: the host deletes this task's rounds, transcripts and launch cache after
checking both published files and session ownership. Partial publication blocks
inspection until the same task resumes. Failures remain resumable.
Use `--keep-trace` on the completing invocation to retain debugging evidence.
See the [annotation reference](../packages/iST/agents/processing/skills/process-dataset/references/annotate.md)
for the acceptance and review rules.

Use a native pipeline directory plus the two contracts; preserve its original code
layout. `ist_inspect.pipeline_path` checks the
[contract](../packages/iST/skills/ist-analysis/iST/pipeline-contract.md) and referenced
code without requiring example datasets. Add `native_config` and `generated_script`
to compare Auto_starFinder config with its generated tasks, or use `resources=true`
alone for allocation/partition/storage observations. See the
[native preparation reference](../packages/iST/agents/processing/skills/process-dataset/references/autostarfinder.md).
Graph submission, child-job recovery and native output collection remain targets.

The existing example tools accept the collected MERFISH U2-OS and STARmap PLUS
bundles. From building/optimizing, provide the bundle and objective to create a
bounded example attempt. `experiment.yaml` binds its inputs; raw data stay in place.
Changed intent creates a new attempt. Processing can advance a frozen MERFISH
release or publish existing example results; it cannot create, restart or tune.
STARmap currently covers one 3D ROI with optional ClusterMap and no independent
FOV validation or released multi-FOV processing.

`.ist/` holds tasks, sessions, numerical runs and cache. `results/` points to a verified example
delivery; `cp -a results/. /destination/` exports it. An incomplete attempt preserves
the previous complete delivery. Native development copies remain ordinary folders
in the workspace.

The site template uses `openai-codex`, `gpt-5.6-sol`, `high`, and a 272,000-token
context window. Override site `agent` or `IST_MODEL_PROVIDER/ID`, `IST_THINKING_LEVEL`
and `IST_CONTEXT_WINDOW`. `xhigh` changes reasoning effort, not window size.
`agent.context_window` opts into a larger active window up to the selected route's
catalogued maximum; when omitted, Magenta's active default applies. On 2026-09-19,
the installed Codex catalog lists 272,000 active / 872,000 maximum for GPT-5.6 Sol.
This is distinct from the [direct API's documented 1.05M](https://developers.openai.com/api/docs/models/gpt-5.6-sol).
The session receipt records the resolved window and output limit; catalog metadata
alone is not a live long-input acceptance test. Existing Codex login stays outside
the repository (`IST_CODEX_AUTH_FILE` overrides its location); refresh it in Codex.
Other providers use Magenta auth. Compute-node egress can use site
`agent.egress_wrapper/host/port` or `IST_EGRESS_WRAPPER/HOST/PORT`.
`IST_REQUIRE_VISION=1` requires image support and a successful read.
Tool policies are operational boundaries, not OS-level isolation.

## Development and data

Public source lives in `packages/`, `scripts/`, `tests/`, `config/` and `docs/`.
Developer workspaces live in `.local/workspaces/NAME/`; checks/logs in `.local/checks/`.
Old annotation history and the obsolete `work` link were removed at the user's
request. Raw datasets remain in `data/`.
The completed source-only Auto_starFinder annotation keeps both contracts:

```text
.local/workspaces/autostarfinder-source-only/
├── Auto_starFinder/              # Native code + pipeline.yaml + execution.yaml
└── .ist/                         # Hidden working state while a task is unfinished
    ├── tasks/annotate-.../        # Draft pair, state, handoffs; removed after acceptance
    ├── sessions/                 # Task transcripts; removed after acceptance
    └── cache/                    # Disposable launch files
```

Tests are flat files in `tests/`; temporary inputs are generated and removed.
Within Slurm, use the Magenta host environment for `test_pipeline_contract.py`,
`test_processing_annotation.py` and `test_processing_prepare.py`; these need the
host's PyYAML/jsonschema dependencies. Use PIPEFISH for `test_decoder_diagnostics.py`,
ClusterMap for `test_segmentation_chain.py`, and PyStar for the remaining tests.
For example:

```bash
srun -p C64M256G -c 2 --mem=6G --time=00:15:00 .local/envs/magenta/bin/python -m unittest discover -s tests -p test_processing_annotation.py -v
ist building --check /path/to/requests.json
```

The model-free check uses production resource assembly and verifies the selected
role's skill/tool availability. Requests are a JSON list, e.g.
`[{"tool":"ist_inspect","arguments":{"subcommand":"inspect"}}]`.
See the optimizing [example skill](../packages/iST/agents/optimizing/skills/optimize-pipeline/examples.md)
for the bounded controller's tool arguments.

Collection utilities: `collect-test-data.py`, `inspect-test-data.py` and
`collect-starmap.py`; run `--help` within Slurm and use a new output directory.
Retained inputs live in `data/raw-tests/` and `data/examples/`; STARmap source
stacks were already deconvolved. `.local/` holds site settings, sources and environments.
