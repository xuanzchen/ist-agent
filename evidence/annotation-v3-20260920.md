# Source annotation v3 acceptance

The v3 implementation annotates native working copies into an explicitly indexed
contract bundle. It does not execute or qualify native scientific pipelines.
The [processing plan](../docs/PROCESSING.md#general-source-annotation-v3) and
[operating instructions](../docs/OPERATIONS.md) describe the implemented scope.
The [2026-09-21 handoff](../docs/HANDOFF.md) records the current user direction;
the actual completed Auto_starFinder output is preserved in
[Auto_starFinder-v3](Auto_starFinder-v3/README.md).

## Deterministic checks

All 134 tests passed using the four existing environments, including the 110
existing tests and 24 v3/suite additions. The relevant final runs are:

| Slurm job | Checks | Log under `.local/checks/` |
|---|---|---|
| 3771955 | 20 v3, 4 suite, 12 contract and 37 legacy annotation tests | `annotation-v3-fixes-20260920.log` |
| 3772055 | 4 suite tests repeated after improving host-failure diagnostics | `annotation-v3-receipt-20260920.log` |
| 3772091 | 4 suite tests repeated with native-source identity checked before skipping completed cases | `annotation-v3-suite-source-20260920.log` |
| 3771499 | 6 native preparation tests, plus earlier annotation/contract checks | `annotation-v3-final-20260920.log` |
| 3771502 | 55 existing numerical and workspace tests | `annotation-v3-numerical-20260920.log` |

Fixtures cover plain Python, notebook cells and MATLAB/shell text with the same
core. Acceptance exercises module writing/review, targeted repairs, invalid and
changed scope, exact source/policy identity, dependency/shared-location review
invalidation, whole-bundle hashes, selected reads, interface mismatches, budgets,
write ownership, scope/index repair routing, task-to-step binding consistency,
partial publication recovery and preservation of native files.
The production TypeScript coordinator is exercised with deterministic model
callbacks, including separate sessions, feedback, tool charging and cleanup.
These callbacks establish control-flow behavior, not model reasoning quality.

Suite tests retain an exhausted pipeline, continue to a successful second pipeline,
resume the first exact task, and skip the unchanged completed result. A changed
native source snapshot invalidates that skip without launching another model. They reject
overlapping or escaping working copies and duplicate case IDs before invocation,
aggregate usage across resumed hosts and report a crashed host's actual failure
instead of displaying its stale task status as active.

Job 3771636 exercised the production Magenta `ist_inspect` tool with `module=b` on
a published three-module fixture. It returned only b and its dependency a, with
`complete_bundle: false`; c was excluded. This check made no model requests.
Shell syntax and `git diff --check` passed.

## Real model tests

The production entry used the configured Magenta/OpenAI Codex GPT-5.6-sol model
with high reasoning and a 272,000-token window. These are diagnostic source-only
runs, not a comparison benchmark or native scientific execution.

Job 3771500 invoked `ist processing annotate-suite` against fresh local clones of
`sparse-deconv-py` and `ClusterMap`. Traces remain in
`.local/workspaces/annotation-v3-live-20260920/`, with the original suite record
under `.ist/annotation-tests/20260920T062141Z-bb195417/`.

| Case | Observed outcome | Recorded cost |
|---|---|---|
| sparse-deconv-py | Scope identified four modules. The preprocessing writer/reviewer reached its local attempt limit with one unresolved axis-description finding; no publication. The suite then started ClusterMap. | 9 invocations, 224 tools, 1,492.775 active seconds |
| ClusterMap | Scope identified seven modules. The first module review found five issues; its repair was interrupted when the job was cancelled to address coordinator problems. No publication. | 4 invocations, 165 tools, 1,293.547 recorded active seconds before cancellation |

The sparse-deconv reviews found incorrect CuPy fallback, mutation, quantization
and stack-axis descriptions; four findings decreased to one, but that does not
establish full coverage. ClusterMap findings included positional versus label
indexing, gene-code constraints, an ineffective public argument, small-input
failure behavior and an omitted label-image input. These are source-review
observations, not defects reproduced by executing native code. The two full
repositories did not complete annotation. Interrupted records retain their last
checkpoint and can still say `active` or `running`; the jobs are no longer running.

A smaller from-source test in job 3771786 used the unmodified `metrics.py` component
from ClusterMap commit `be43a8a29b926b52095e274f43dea4f908c21137`, with its license,
upstream README and an explicit component-scope README. Its task is retained in
`.local/workspaces/annotation-v3-small-20260920/`. It generated one module and both
root drafts. Independent review exposed a coordinator defect: a scope-owned module
description was repaired in the generated index and then overwritten from the
old scope. The job was cancelled after eight invocations (188 tools, 1,073.199
recorded active seconds). The fixed coordinator routes this finding to the scope
owner, rejects changes to generated index fields and invalidates affected reviews;
the regression is covered in job 3771955.

Job 3771998 completed a fresh task under the corrected policy in
`.local/workspaces/annotation-v3-final-live-20260920/`. It reuses those **unvalidated
drafts**, with provenance in `seed.json`, and requires new independent module and
overview reviews. It is not a fresh-from-empty annotation or a full ClusterMap run.
The old policy's checkpoints remain unchanged and cannot be resumed under the new
policy.

The new task published three documents: `pipeline.yaml`, `execution.yaml` and
`contracts/segmentation_metrics.yaml`. They describe one module, two scientific
steps and two workflows, with no native task registry. Both independent reviews
returned no findings. The task consumed four invocations (including one interrupted
scope call), 107 tools and 871.997 active seconds. Retained provider events report
154,431 input tokens, 19,843 output tokens, 1,548,928 cache-read tokens and a peak
input context of 55,371 tokens. This includes review/setup overhead and does not
demonstrate a cost improvement over v2.

Slurm job 3772093 independently verified current review hashes, complete-bundle
inspection, publication identity and unchanged native source snapshots for all four
retained tasks. The component's `metrics.py` also matches the upstream reference
byte for byte. The final bundle SHA-256 is
`9d623a0806617e567df149789f1be6faeb6508ed320c7663201c9b6bd552b10b`.
The machine-readable report is
`.local/checks/annotation-v3-publication-20260920.json`; the corresponding `.log`
records the Slurm check. The published contracts explicitly remain `unvalidated`
with `execution_supported: false`.

## Auto_starFinder clean start and budget extension

Job 3772249 started the complete Auto_starFinder repository at
`514ce35ed1f4e461deee40989e8266a27893d5e7` with no contracts or prior sessions in
`.local/workspaces/autostarfinder-v3-clean-20260920T074758Z/`. It inventoried 206
files and 181 source/configuration candidates, then scoped six modules. After
39 minutes 16 seconds, the task stopped at the utilities module's local limit:
four writes and four reviews, with finding counts 4, 4, 3 and 2. It consumed nine
role invocations, 253 tools and 2,321.156 active seconds. No module was accepted
and no final bundle was published. Native Git status remained clean.

At the user's request, job 3772697 resumed that same task with totals of 256
invocations, 20 invocations per unit/action, 8,000 tools and 43,200 active seconds.
The host guard is 43,800 seconds and the Slurm allocation is 45,000 seconds.
The original state, host index and suite summary were copied to
`budget-extension-20260920T090244Z/` before resumption; usage and scientific-policy
identity were preserved. The task entered invocation ten under the new limits.
This records a resumed run, not a successful completion.

The launcher now resolves CLI, environment, checkpoint and default budgets in that
order; host and direct-launch allocation guards follow the resolved time budget.
Slurm job 3772687 passed four new launcher-budget tests plus the existing 20 v3,
four suite and 37 legacy annotation tests. It also checked host TypeScript syntax,
the unchanged policy hash and intact native/task identity. The log is
`.local/checks/annotation-v3-budget-20260920.log`.

Job 3772697 subsequently failed at 18:42:42 Asia/Shanghai after 1:38:24 of resumed
wall time. The utilities module passed independent review in invocation 11.
The task stopped during starfinder-core review at invocation 29, with 906 tools
and 8,188.481 cumulative active seconds: none of the extended task budgets was
exhausted. The last completed core review contained six findings; the following
write passed static checks, but its independent review did not complete. The
remaining four modules had no drafts, and no final bundle was published.
The receipt records connect timeouts, ECONNRESET and terminal `fetch failed`.
Its two checkpoint recoveries were exhausted; individual model requests still
had only one retry. The host now gives annotation requests six transient-error
retries with a five-second exponential base delay, retaining the same scientific
policy and cumulative task limits. This improves outage tolerance; it does not
establish semantic convergence or guarantee service availability.

Slurm check 3773962 passed the four launcher-budget tests and host TypeScript
syntax, then verified native/task integrity, unchanged policy identity and the
current accepted utilities review. Its report is
`.local/checks/v3-transport-check-20260920T120005Z.json`. Job 3773964 resumed the
same task at invocation 30, reviewing the existing core draft. The pre-resume
state, host index and suite summary are retained in
`transport-recovery-20260920T120005Z/`; all four cumulative limits remain unchanged.
This records a recovery launch, not completion of the core review or final bundle.

## Completed Auto_starFinder publication (2026-09-21)

Job 3773964 completed with exit code 0 at 02:00:18 Asia/Shanghai on 2026-09-21,
after 5:58:21 of resumed wall time. The original from-empty task completed all six
module reviews and the overview review, publishing eight files: `pipeline.yaml`,
`execution.yaml` and six module contracts. They describe 47 scientific steps,
four workflows and 53 native execution tasks. The task used 92 role invocations,
3,346 tool calls and 29,322.406 cumulative active seconds across its three hosts;
the extended totals were not exhausted. This establishes a completed full-repository
annotation flow, including checkpoint resumption, without native pipeline execution.

Slurm audit 3783738 independently rechecked all 206 native files and the source
revision, current policy and review identities, draft checks, complete-bundle
inspection, publication hashes and the absence of an incomplete-publication marker.
The published bundle SHA-256 is
`4ef611a3c83448758a3cf1772bb2395c4ae39dde0cfdfddabc0034e50305a5b7`.
The report, including every retained review finding, is
`.local/checks/autostarfinder-v3-publication-20260921T042724Z.json`.

The accepted reviews contain zero findings classified as errors and 23 warnings:

| Review | Retained warnings |
|---|---:|
| utilities | 0 |
| starfinder-core | 0 |
| spot-decoding | 3 |
| fov-integration | 6 |
| segmentation | 6 |
| cell-integration | 6 |
| overview | 2 |

The gate permits these warnings; they were not all repaired. Some identify
substantive omissions or inaccurate source semantics, including fixed dependency
settings, an unproduced moving-tile configuration, signed-integer conversion,
missing-value replacement, source bindings and external runner identity. Thus
publication does not establish that the annotations are fully correct. Both root
contracts remain `unvalidated`; the runtime reports `execution_supported: false`
and the host records `runtime_status: not_run`. These findings need adjudication
and repair before relying on the affected descriptions for processing.

The subsequent [independent semantic review](autostarfinder-v3-review-20260921.md)
concludes that the published result needs changes before semantic acceptance.
It adjudicates the retained warnings, identifies missing workflow data dependencies,
and records six groups of source-level counterexamples from Slurm job 3785518.
The published contracts and native sources were left unchanged by that review.

## Token-cost diagnosis (2026-09-21)

Slurm audit 3785097 reconciled the per-host `assistant_end` usage records with all
14 retained role transcripts. Their token components match exactly: 11,129,824
uncached input, 197,102,080 cached input and 1,014,167 output tokens, for
209,246,071 total. The output includes 381,467 reported reasoning tokens; these
are a subset and are not added to the total again. The audit made no model calls.
Its report is `.local/checks/annotation-cost-audit-20260921T051239Z.json`.

There were 1,741 assistant responses, carrying an average of 119,605 input tokens
including cached input (median 117,222). Fifteen invocations were the first call
for their respective unit/action pair; the other 77 invocations consumed
176,491,594 tokens, or 84.35% of the recorded total. That category includes useful
repairs, dependent rechecks and interruption recovery, not exclusively redundant
work. The core module alone used 30 invocations and 58,504,974 tokens; decoding
used 16 invocations and 42,545,304 tokens.

The traces contain 1,945 read tool calls and 390 Todo calls. Reads reference the
shared generator 121 times and the annotation guide 83 times; source reads can be
partial, so these counts do not imply that each call reread the entire file.
The final eight contract files total 699,423 bytes. The largest overview prompt
alone is 729,467 bytes: `interface()` includes step inputs, outputs, parameters,
execution details and unknowns, and the coordinator embeds all module interfaces
in the overview handoff and again in its prompt. Reading that handoff can add
another copy to the same persistent conversation.

The implemented review handoff has a content hash and coverage requirements but
no explicit previous accepted snapshot plus change set for incremental review.
Persistent writer/reviewer histories and repeated full-scope review therefore
combine long contexts with many model/tool turns. The coordinator enforces
round/tool/time budgets but no token budget or progress-based convergence check.
Raising invocation budgets enabled completion without addressing these costs.
The measured outcome motivates compact reference-based handoffs, cached source
facts, change-aware follow-up review and token/convergence accounting. Savings
and retained semantic quality still require a controlled test; publication alone
does not demonstrate an efficient annotator.

## Limits

Textual interface agreement and valid source ranges do not establish scientific
correctness. Model source review can still miss operations or misinterpret code.
Non-Python source is inventoried as text; dynamic calls and syntax failures remain
explicit review candidates. Exclusion reasons require review. Native scheduler
execution, data compatibility, output QC and biological validity are outside this
release. Sessions run sequentially; no concurrency or general context-cost savings
are claimed by these tests.
