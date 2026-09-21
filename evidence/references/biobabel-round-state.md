# Bio-Babel round-state reference

2026-09-21. Read-only inspection of existing local reference checkouts; no agent
invocations, environment changes, or performance experiments. This note informs
the planned iST annotation revision, not an implemented runtime change.

Inspected versions:

- Toolkit: `755339bcf41e612ae93b8364ec013164d2ddbc90`, under
  `.local/references/Bio-Babel-toolkit/`.
- Annotator: `131f3501ae39ce460a89701d694af1a567fc8b89`, under
  `.local/references/Bio-Babel-annotator/`.

These are pinned local sources, not a claim about the latest upstream release.
Public web retrieval of the pinned repositories was unavailable during this review.

**Observed mechanisms**

| Concern | Toolkit | Annotator |
|---|---|---|
| Durable work state | Reads `port_status.yaml`, checklist/tutorial status and artifact references; derives the current incomplete step (`supervisor/loop.py:129-165`). | Reassesses current on-disk contracts through schema, static acceptance and discovery; returns the first blocking layer (`annotator/runner.py:148-182`). |
| Session continuity | Starts a session once, then resumes it with a continuation prompt (`loop.py:1499-1543`). | Uses an isolated annotation session per package invocation and resumes that session for later rounds (`runner.py:444-468`). Fresh per package does not mean fresh per repair round. |
| Continuation payload | Execution paths, current checklist counts, reference paths, concrete gaps/remediation and some repeated guidance (`supervisor/prompts.py:519-623`). | Initial prompt includes role, class focus, workflow and standard; continuation carries remaining validation/acceptance gaps and a short repair instruction (`annotator/agent_prompt.py:209-240`). |
| State synchronization | End-of-turn hook synchronizes checklist/tutorial observations into `port_status.yaml` (`supervisor/hooks/stop_sync.py:59-104`). | The runner reassesses artifacts at round boundaries, including after the last edit. |
| No-progress handling | Compares a compact phase/step/checklist/tutorial fingerprint; considers file activity; stops after three stalled comparisons and may run semantic diagnosis after two when structural gaps are absent (`loop.py:1452-1496`). | Compares sorted blocking-gap signatures; stops after two unchanged comparisons. Default invocation limit is four rounds (`runner.py:330-336,424-442`). |
| Cross-process completion | Optional worker guidance requires checking durable report files because notification queues do not survive subprocess restarts (`supervisor/prompts.py:109-126`). | Does not require a writer/reviewer role exchange for every repair. |

The toolkit's file-activity heuristic is limited: it compares sets of paths from
`git status`, not file contents (`loop.py:87-123`). Repeated edits to an already
modified file can be missed. The annotator's unchanged-gap test can also miss
useful partial progress. iST should compare relevant artifact hashes and verified
coverage as well as unresolved finding identities.

Resuming a session still retains conversational history. Smaller continuation
prompts reduce newly injected material; these sources do not establish bounded
total context or any measured token saving. The toolkit additionally repeats
implementation principles, and optional wave mode adds a longer directive.

**Application to iST**

Current iST already persists task state, drafts, results, reviews and role-session
IDs. The excessive transfer occurs because `annotation_v3.py:404-410,765-780`
embeds large dependency interfaces into each handoff, and
`annotation-prompts.mts:14-15` embeds that handoff again alongside its file path.
`annotation.mts:109-110` resumes the role session, accumulating those payloads.

The next design should reuse those existing files and separate three cases:

1. Initial module invocation: task instructions, scope, source index, draft paths
   and compact dependency references.
2. Same-module continuation: current phase, previous basis hash, changed artifact
   references, unresolved findings/remediation, next action and remaining budget.
   Retrieve supporting source and contract sections only when needed.
3. New session after a module boundary or measured context limit: reconstruct the
   same work from the checkpoint plus concise source-linked decisions and pending
   work. Reviewer sessions remain independent of writers.

A round ends by persisting its result and checking artifacts before advancing.
Model-written notes preserve useful decisions but are not acceptance evidence.
Receipts must match the expected round and content identity; file existence alone
is not a completion criterion. Source/interface hashes continue to govern review
invalidation even when the prompt contains only references.

Session rotation and cumulative token accounting are iST additions proposed to
address the measured large histories. They should use Magenta's session facilities,
keep budgets across resets/resumes, and avoid introducing another supervisor or
memory service. No fixed percentage saving or successful whole-repository run is
claimed by this source review.
