# Contract format v4 — draft for discussion

Not approved, not implemented. This revises the *format and the writing process*,
not the three-role product design in [PLAN.md](../PLAN.md) or the task/budget/review
machinery in [PROCESSING.md](../PROCESSING.md#general-source-annotation-v3), which stay.

Three worked instances accompany this draft, chosen for structural distance:

| Instance | Shape |
|---|---|
| [Auto_starFinder](instances/auto-starfinder.pipeline.yaml) | MATLAB + shell + Slurm, a generated controller, an INI registry |
| [ClusterMap](instances/clustermap.pipeline.yaml) | Python library driven by a notebook; no scheduler, no config file, no task registry |
| [PIPEFISH](instances/pipefish.pipeline.yaml) | CWL v1.2 workflow engine owning the DAG, conditionals, scatter and all output locations |

## What v3 measured

From the published v3 Auto_starFinder bundle (699,423 bytes, 7,480 lines, 8 files) and
its audit extracts:

| Observation | Measurement |
|---|---|
| Text that states an algorithm | `algorithms` = 53,794 chars of 542,945 total (10%) |
| Text that states a caveat | `mapping` 40,726 + `completion` 29,621 + `constraints` 21,579 |
| Verbatim duplication | 206 repeated strings, 69,993 wasted chars (13%) |
| Source bookkeeping inside the contract | 181 `coverage` records, >50% of `pipeline.yaml` lines |
| Steps reachable from any workflow | 12 of 47; **35 orphans** |
| Prose fragments in list fields | 227 of 562 items are sentence fragments |
| Cost | 209,246,071 tokens, 92 invocations, 8 h 09 min |

These are format properties, not Auto_starFinder properties. Three of them follow
directly from the schema:

1. `step.inputs` / `step.outputs` are **inline artifact maps per step**
   (`pipeline.schema.json#/$defs/artifacts`). Nothing links the artifact one step
   writes to the artifact another step reads, so paths are restated (669 `path`
   strings), the data graph cannot be derived, and orphan steps pass validation.
2. `step.algorithms` is `array of text, minItems 1`. A paragraph forced into a list
   gets split at commas — hence the 227 fragments.
3. `coverage` and per-record `evidence`/`unknowns` are **required inside the
   contract**, so audit bookkeeping is charged to every reader and every rewrite.

No field in any schema has a length bound.

## Five rules

**R1 — one definition per fact.** Artifacts, parameters and path roots are declared
once at bundle scope. Steps reference them by id. A path string appears exactly once
in the bundle.

**R2 — every id is native-traceable.** Each stage, step, artifact and parameter id
either equals a native identifier (a config key, a function name, a script name, a
notebook heading) or carries `derived: <reason>`. This replaces free module invention
and answers the unexplained-generated-ID problem without imposing a method taxonomy,
which [PROCESSING.md](../PROCESSING.md#general-source-annotation-v3) rules out.

**R3 — what code can compute, a model must not write.** The data graph, the pipeline's
input and terminal-output sets, and every cross-reference check are computed from the
artifact producer/consumer relations the steps already declare. A writer cannot produce
them, so it cannot get them wrong or spend tokens on them. The converse also holds, and
was learned the hard way: where a fact requires reading code for meaning, code must not
try to extract it either, because a reader and a writer producing the same fact leaves no
arbiter when they disagree. Code's remaining job on that side is to reject a wrong answer,
not to supply one.

**R4 — publish only what helps an agent use the pipeline.** The deliverable is one
file, `pipeline.yaml`. Everything else is either folded into it or is annotation
process state that lives in `.ist/tasks/` and is pruned on success.

| v3 content | Where it goes | Why |
|---|---|---|
| defects and caveats | folded into `params[].choices`, `artifacts[].constraint`, `steps[].requires`, `order.control.constraints` | a defect that changes what you may pass, what you may feed in, or what the output means *is* usage information; one that changes none of those is deletable |
| `evidence` anchors | deleted | `steps[].runs` / `calls` / `params[].native` already locate the code |
| `coverage` | annotation task state, never published | tells the annotator it looked everywhere; tells a user nothing |
| bundle membership, member hashes, guarded publication | deleted | one file needs no index and no guard; an atomic write suffices |
| publication provenance | two fields: `pipeline.source.{revision, digest}` | an agent must detect that the contract describes a different checkout |
| root `inputs` / `outputs`, `workflows`, module index, data graph | computed on read | second place for the same fact to be wrong |

Worked through on Auto_starFinder: of ten recorded defects, four were already inside
`steps[].algorithm` and six became `choices`, `constraint` or `requires` entries. No
fact was lost and no file was added.

**R5 — every prose field has a budget, enforced by schema.**

| Field | Type | Max |
|---|---|---|
| `algorithm` | single block string | 1200 chars |
| `note` / `description` | single line | 200 chars |
| `title` | single line | 80 chars |
| `param.note` | single line | 200 chars |

Budgets are the only mechanism that survives a review loop. v3's review rounds
(12 → 7 → 3 → 0 findings) could only add text.

## Shape

One file next to the untouched native repository:

```yaml
pipeline:   {name, assay, source{revision, digest}, entry, config?, unit_of_work}
params:     {<id>: {native, type, unit?, default?, choices?, role, note?}}
paths:      {<id>: "<template using params>"}
artifacts:  {<id>: {kind, path?|held_in?, format, columns?|axes?, frame?, scope,
                    constraint?, note?}}
steps:      [{id, stage?, title, runs, calls?, unit, in[], out[],
              algorithm, params{}, requires?, qc?}]
order:      {control: {kind, rule, sequence?, constraints?}, data: <computed on read>}
execution:  {entrypoints[], tasks[], lifecycle{}}   # absent when there is no execution layer
```

There is no `stages:` list: the stage set is derived from `steps[].stage`, and its order
is already `order.control.sequence`. The first draft carried both, which broke R1.

Two records are optional and appear only where the source needs them:

- `paths:` is **absent entirely** when a runtime owns output locations. PIPEFISH has no
  path templates at all; every artifact is addressed by its producing port.
- a step input may be a runtime selection instead of a fixed artifact:
  `{select: first_available, from: [processed_experiment, spacetx_experiment, external_experiment]}`.
  PIPEFISH uses CWL `pickValue: first_non_null` chains for its main image handoff, so a
  skipped step falls through to the previous one. Both members still have to be declared
  artifacts, so the graph stays closed.
- `pipeline.parameter_precedence` states the resolution order once when a pipeline has
  one. PIPEFISH resolves nearly every input through a four-level first-non-null chain
  (`parameter_json` -> parsed stage outputs -> derived defaults -> direct input), which
  means reading the input yml alone does not tell you what a run used.

**`id` is not `stage`.** A step is one scientific operation; a stage is one native
invocation unit. Auto_starFinder's `gr` stage is three steps (normalize, register,
split) because they consume and produce different artifacts and can be described
inside the budget separately; forcing them into one record is what pushed the first
draft over the `algorithm` budget. This is the existing rule that a native task may
span scientific steps, made explicit in the record instead of left to the writer.

`artifacts[].kind` is what makes this work outside file-based pipelines:

| kind | Addressed by | Example |
|---|---|---|
| `file` | `path` template | Auto_starFinder `goodPoints_*.csv` |
| `memory` | `held_in` object attribute | ClusterMap `model.spots` |
| `managed` | `port`, because a runtime owns the location | PIPEFISH `starfishRunner/decoded` |
| `stream` | neither; produced and consumed without materialising | a piped intermediate |

`kind` is storage only. Whether an artifact is a pipeline input is *derived*: an
artifact that no step lists in `out` is an external input, and one that no step lists
in `in` is a terminal output. Writing that by hand, as v3's separate root
`inputs`/`outputs` maps do, is a second place for the same fact to be wrong.

A `memory` artifact uses `held_in: <object.attribute>` instead of `path`. This is the
only change needed to describe a notebook/library pipeline with the same records, and
it keeps the producer/consumer graph derivable there too.

## Degradation by repository shape

Nothing below is required. A field that a repository does not have is absent, not
empty and not invented.

| Repository has | Contract has | Contract omits |
|---|---|---|
| Scheduler + generated controller (Auto_starFinder) | `order.control.kind: scheduler-chain`, `execution:` with tasks and lifecycle | — |
| Notebook driving a library (ClusterMap) | `order.control.kind: notebook-order` with cell indices | the whole `execution:` section |
| Workflow engine (PIPEFISH) | `order.control.kind: workflow-engine`, `execution.tasks: []` | `paths`, hand-written ordering, any task list |
| A single script (clustermap-metrics) | `pipeline`, `artifacts`, one or two `steps` | `order.control`, `execution:` |
| No config file | `params[].native` points at a CLI flag, a default in code, or a literal | config bindings |

`order.control` is source-backed description of *how invocation is sequenced*.
`order.data` is derived. Keeping them separate is not cosmetic: in Auto_starFinder
they genuinely differ — the generator chains whatever stages are enabled in
`STEP_ORDER` with `afterok`, which is not the data dependency, and that mismatch is
the mechanism behind finding `F5-egc-target-unbound`.

## Effect on the writing process

The role structure, isolated module sessions, independent review, budgets, resumable task
state and guarded publication in
[annotate-v3.md](../../packages/iST/agents/processing/skills/process-dataset/references/annotate-v3.md)
are unchanged. What changes is what a writer invocation is asked to produce, and where
reliability comes from.

**Reliability comes from checking the model's output, not from extracting around it.**
A prototype reader for CWL, INI and notebook standards was built and then deleted. It was
measured first, by classifying every field of the two hand-written contracts as `code`
(supplied by a standard reader that actually ran on that pipeline), `parseable`
(machine-readable in the source but with no standard to read it against) or `model`:

| | Auto_starFinder (INI only) | PIPEFISH (CWL) |
|---|---|---|
| `code` | 3% | 24% |
| `parseable` | 28% | 7% |
| `model` | **67%** | **68%** |

Two findings survive the deletion:

1. **The model's share is two thirds either way.** Algorithms, units, coordinate frames and
   parameter meanings are the work, and no parser reaches them.
2. **The `code` share is decided by whether the upstream used a standard**, not by parser
   effort: 24% for a CWL workflow against 3% for a hand-written launcher. Writing a reader
   for the launcher would close that gap, and is exactly the dedicated-parser-per-pipeline
   that [PROCESSING.md](../PROCESSING.md#general-source-annotation-v3) forbids.

So extraction is not a phase. A writer reads the source, including whatever standard files it
contains, and writes the contract; code then rejects what is wrong:

| Stage | Who | Output |
|---|---|---|
| 1 artifact pass | model, one session | `artifacts`, `paths`, `params`, `scopes` |
| 2 step pass | model, per stage group | `steps`, referencing artifact ids only |
| 3 check | code | schema and budgets, reference closure, closed vocabulary, derived data graph |
| 4 hazard pass | model, separate session | `m1.yaml` only; the contract is not touched |
| 5 gate compilation | code | executable preflight gates from memory |

Stage 1 must precede stage 2: with the artifact table already fixed, a step has nothing left
to restate, so one-definition-per-fact holds by construction rather than by review.

Stage 4 must be a separate session: the ablation needs memory removable, the reading is
adversarial rather than descriptive, and a newly found hazard can be added without rewriting
the contract.

Stage 3 is what makes this work. During this draft the checks rejected the author's own
contracts seven times — three budget violations, one stage missing from a control sequence,
and three unquoted commas that silently turned prose into extra record keys. Each was a
model error caught by code, and that mechanism is generic in a way a parser is not. Note the
distinction from reading configuration *at run time*: a gate must compare against the value a
run will actually use, which is why `contract.py` still reads the native config. That is
verification, not extraction.

## Expected size

Measured on the two hand-written instances:

| | Auto_starFinder | ClusterMap | PIPEFISH |
|---|---|---|---|
| Written | 9 steps over 5 of 26 stages | 9 steps, **complete** | 8 steps, **complete** |
| Bytes | 23,051 | 14,584 | 17,718 |
| Bytes per step | ~1,075 | ~1,100 | ~1,100 |
| Projected at full coverage | **~65 KB** | 14,584 | 17,718 |

Two complete, usable contracts for real pipelines are 14.6 KB and 17.7 KB. Against
699,423 bytes for the published v3 Auto_starFinder bundle the projection is **~10.7x
smaller**, and the per-step cost is the same across a MATLAB/Slurm pipeline, a notebook
one and a CWL one.

Token cost is not predicted here. Less writable surface and a review that cannot
rewrite the contract should reduce it; that must be measured on a bounded case, as
[HANDOFF.md](../HANDOFF.md) requires, not asserted.

## What is already checked

`.local/checks/check-v4-shape-20260921.py` runs all three instances through the same
checks and passes under Slurm. It verifies that:

- all three use the same top-level sections and the same field vocabulary for
  `params`, `artifacts` and `steps` — divergences are only shape-specific
  (`held_in`, `port`/`published_as`, `condition`);
- no record carries a key outside a closed vocabulary;
- every `in`/`out`, including every member of a `select` list, resolves to a declared
  artifact, so orphan steps and dangling producers are rejected;
- every step has a unique id and a declared stage, and any control sequence covers them;
- every prose field is within budget.

It *derives* what v3 asks a model to write. Pipeline inputs came out as
`raw_tiles, codebook`; `dapi_image, raw_spots`; and
`raw_tiffs, codebook, external_experiment, external_roi_masks, external_labeled_masks`
— no hand-written `inputs:` map anywhere.

The check caught three real errors in my own drafts, which is the point of having it:

1. three `algorithm`/`note` budget violations in Auto_starFinder, which is how the
   `id` / `stage` split was found;
2. a stage (`tissue`) missing from ClusterMap's notebook sequence;
3. an unquoted comma in a PIPEFISH flow mapping that silently turned four decoder names
   into extra record keys — **the same failure class as v3's 227 comma-split prose
   fragments**, which is why the closed-vocabulary guard is now part of the check
   rather than a style rule.

## Resolved against the v3 design

| v3 mechanism | v4 |
|---|---|
| `contracts/*.yaml` modules and the module index | dropped; ~65 KB fits one file |
| bundle membership and guarded multi-file publication | dropped with the modules |
| `findings` as a deliverable | dropped; the facts are constraints inside the contract |
| root `coverage`, per-record `evidence` | dropped from the deliverable |
| `bindings` array (546 records on Auto_starFinder) | dropped; `params[].native` carries it |
| separate `pipeline.yaml` + `execution.yaml` roots | one file; `execution:` is a section |

Module-scoped review identity and interface invalidation lose their unit. Review still
runs per stage group; what it binds to needs to be re-specified against
[annotate-v3.md](../../packages/iST/agents/processing/skills/process-dataset/references/annotate-v3.md).
That is the one open item this simplification creates.
