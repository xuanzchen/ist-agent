# Handoff to Claude — 2026-09-21

**The user rejected the latest proposed YAML/schema redesign as unclear and
insufficiently generic, then requested that all current work be pushed to GitHub
for handoff. That proposal is not approved and has not been implemented.**

Start with this document, [AGENTS.md](../AGENTS.md), the
[independent output review](../evidence/autostarfinder-v3-review-20260921.md), and the
[actual published v3 bundle](../evidence/Auto_starFinder-v3/README.md).

## Implemented state

- The three product roles remain Building, Optimizing and Processing on Magenta.
- Processing source annotation v3 is implemented: generic inventory, module scope,
  separate writer/reviewer sessions, checked cross-module references, resumable
  task state, budgets, bundle publication and a multi-pipeline suite entry.
- Budget propagation through the launcher/host and transient transport retries
  were extended after interrupted Auto_starFinder runs. These are implemented
  recovery changes, not demonstrated cost optimizations.
- Existing runtime schema versions are pipeline 3, execution 2 and module 1.
  There is no implemented schema-v4 migration, shared-argument-group mechanism,
  new context interpolation language, or simplified replacement contract.
- Bio-Babel-inspired continuation changes are documented proposals only. Current
  v3 still embeds large interface bodies in handoffs and resumes persistent role
  histories. There is no cumulative token cap or verified-progress stop condition.

Important code locations:

| Responsibility | File |
|---|---|
| State machine, scope, reviews, publication | `packages/iST/agents/processing/skills/process-dataset/scripts/annotation_v3.py` |
| Role-session coordination | `packages/iST/agents/processing/annotation.mts` |
| Prompt construction | `packages/iST/agents/processing/annotation-prompts.mts` |
| Contract assembly and inspection | `packages/iST/runtime/ist_runtime/bundle.py` |
| Current schemas | `packages/iST/skills/ist-analysis/iST/{bundle,pipeline,execution}.schema.json` |
| Launch/session/budget handling | `scripts/ist`, `scripts/run-agent-session.mts`, `scripts/annotation-budget.mjs` |
| Multi-pipeline test driver | `scripts/test-annotation-v3.py` |

## What actually happened

The complete Auto_starFinder task finished on 2026-09-21 after 92 role invocations,
3,346 tool calls and about 8 hours 9 minutes of cumulative active time. The final
resumed Slurm job was 3773964. All 206 inventoried native files remained unchanged.
The published eight-file bundle describes six modules, 47 scientific steps, four
workflows and 53 native execution tasks. It is explicitly unvalidated, with
`execution_supported: false`; the native scientific pipeline was not run.

The measured total was **209,246,071 tokens**: 11,129,824 uncached input,
197,102,080 cached input and 1,014,167 output. Cached input is included in that
total. Reported reasoning tokens are part of output, not an additional charge.
77 follow-up invocations consumed 84.35% of the total. Persistent histories,
oversized repeated interface handoffs and repeated broad reviews are documented
contributors; there is no measured saving from the proposed changes.

The independent review verdict is **needs changes before semantic acceptance**.
Examples include missing producer/consumer links in all three intended main
workflows, a missing configured Ashlar input producer, an incorrect signed-integer
conversion description, omitted molecule-selection behavior, overstated input
identity guarantees and unsupported source bindings. Six groups of source-level
counterexamples were checked in Slurm job 3785518. Some retained warnings are
partly covered elsewhere; do not call all 23 warnings equally severe defects.

The current output is 699,423 bytes / 7,480 lines, with 948 descriptions totaling
130,311 characters. `project_root` appears 33 times, mostly in invocations and
paths, without a central reusable definition. Root coverage records account for
181 source candidates and occupy over half of `pipeline.yaml` by line count.

## Latest user direction

The user is dissatisfied with annotation cost, elapsed time, output quality and
unnecessary schema complexity. They requested a direct simplification, specifically
asking about repeated evidence, long descriptions, repeated project-root settings
and unexplained generated IDs. The design must work across pipelines rather than
encode Auto_starFinder/Slurm/INI conventions into the generic core.

The user explicitly asked to reference Bio-Babel's inter-round state transfer.
The [source comparison](../evidence/references/biobabel-round-state.md) distinguishes
the real implementation from proposed adaptations: both pinned Bio-Babel runners
resume the same task session and send targeted gaps; Toolkit also reconstructs
progress from durable reports. They do not reset every round. Short continuation
text does not itself remove accumulated history tokens.

The final proposed schema used two roots plus six modules, module-qualified short
operation names, centralized execution configuration/argument groups, and separate
audit state. **The user rejected that presentation and its generality.** Do not
implement it as an agreed specification or silently promote its examples to a
schema-v4 release. The Bio-Babel findings remain useful reference material; the
next concrete generic design still needs to be worked out with the user.

The user requested handoff, not another model benchmark. Do not launch another
expensive whole-repository annotation merely to reproduce the known problem.

## Artifacts and local state

GitHub-readable evidence is under [evidence/Auto_starFinder-v3](../evidence/Auto_starFinder-v3/README.md):
the exact eight published YAMLs, portable audit extracts and original audit scripts.
The older `evidence/Auto_starFinder/` snapshot remains separate.

Local project root:
`/gpfs/share/home/2300012257/codex/projects/ist-agent`.
The original working copy is
`.local/workspaces/autostarfinder-v3-clean-20260920T074758Z/Auto_starFinder`.
Its retained task is
`.local/workspaces/autostarfinder-v3-clean-20260920T074758Z/.ist/tasks/annotate-auto-starfinder-20260920-529c6052`.
Preserve its logs and checkpoints. The GitHub snapshot does not include native
datasets, installed environments, credentials or full model transcripts.

All Python, tests and numerical work must run through Slurm on this cluster.
Existing interpreters are under `.local/envs/{magenta,pipefish,clustermap,pystar}`.
[Operations](OPERATIONS.md#development-and-data) maps tests to environments.
Historical testing is recorded in [the v3 evidence](../evidence/annotation-v3-20260920.md);
the handoff's fresh focused verification is recorded in
`evidence/Auto_starFinder-v3/audit/handoff-verification.json`.
Slurm job 3788922 passed 83 annotation/contract/preparation tests, checked five
TypeScript files and shell syntax, and verified exact snapshot/publication hashes
and unchanged native sources. It made no model calls and ran no native pipeline.
