# ADR-0028: Apply initial electricity selections from reviewed evidence

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-16 — Developer explicitly stated "ADR approved, go ahead and get started on implementation" after receiving this ADR and its concrete ten-file plan. The developer changed the status header to Approved. Historical proposal language below is retained; this approval authorizes scoped implementation, not approval of a future evidence report or ordinary-database selections.

The developer requested a new branch and initial electricity selection integration. This document proposes the concrete behavior and implementation scope for review; that request does not approve these newly specified choices. No selection integration code or ordinary-database decisions have been written.

## Context

[ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) already implements explicit per-key review and current-selection reads. It rejects automatic singleton selection and expressly requires a later approved initial-selection workflow. [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md) keeps import success separate from selection approval.

The authentic SWPP week has 168 expected UTC intervals, 168 retained D candidates and 168 retained DF candidates. The preceding read-only inspection found no QualityIssues or SelectionDecisions. An import is not evidence that a person reviewed these candidates. The next task needs a small, inspectable bridge to the existing ledger without adding an administrative UI or changing import behavior.

## Decision

Propose one development-only management command, `review_eia_selection`, backed by a small service. Use two explicit operations on the fixed SWPP interval-start window [2025-07-07T00:00Z, 2025-07-14T00:00Z):

1. **Export:** Produce a versioned JSON review file containing all 336 D/DF logical keys, ordered by UTC start then product. Include series/hour IDs and natural identities, complete evidence snapshots, candidate IDs/values/source fields, SourceRecord locators/raw payloads, import IDs/status/parser/configuration identity, artifact hashes, quality-issue details and latest decision state. Include scope and expected/represented/missing/conflicting/blocked counts. Do not write to SQLite or invent a reviewer. Require an explicit output path and refuse overwriting an existing file. Print its raw-byte SHA-256 and a compact summary for inspection.
2. **Apply:** Require that file, its explicitly supplied reviewed raw-byte SHA-256, a nonblank reviewer and a nonblank reason. Strictly validate the version, field types, complete fixed scope, unique keys and evidence against fresh database reads. Do not trust IDs alone or accept an edited subset. The initial workflow requires exactly one candidate from a succeeded import, no key-scoped QualityIssues and no prior decision for every key. Multiple candidates, including equal-valued alternatives, block this batch. Missing evidence, unknown schema, altered payload/identity/status or existing unrelated review history also block it. Explain the blocking keys without appending any decisions.

After full validation, append all 336 decisions through the existing `record_decision` function in one outer `transaction.atomic()` block, using the supplied reviewer and reason. Store the review-file digest in each decision's reason alongside the user's text; do not add a model or independent selected pointer. Recheck live evidence and selection state within the write transaction. Any error rolls back the entire batch, without retries or partial application.

Allow an exact repeat of the original application as verified reuse: each key must still have its sole sequence-1 selected event, the same candidate and complete evidence, the same reviewer, and the same digest-bound reason. Reuse preserves decision IDs/timestamps/counts. A mixed applied/unapplied batch or any intervening decision stops rather than repairing, overwriting or falling back. New evidence invalidates replay even if its numeric value is equal. Export after application may show existing decisions for inspection, but that new report is not an initial approval file.

The JSON file is a local database review artifact, not a portable source snapshot, signed approval, release-vintage proof or new analytical store. Requiring a digest binds the explicit invocation to the inspected bytes; it cannot prove that a person read them. Documentation must state that limit. Review files remain outside tracked repository inputs, using a temporary path chosen by the student.

This narrow workflow refuses problematic keys; it does not resolve them or declare any analytical/coverage/physical-quality gate passed. Existing explicit per-key resolution remains governed by ADR-0024. Import commands, registration, `current_selection`, source artifacts and approved models remain unchanged.

## Alternatives Considered

- Automatically selecting singletons during or after import would transfer approval to unreviewed evidence and contradict ADR-0024.
- A one-step command that gathers evidence and immediately records a reviewer gives the student no fixed evidence file to inspect before writing.
- Manually repeating ORM calls for 336 keys is possible, but makes full-scope inspection, stale-evidence checks and batch verification difficult to reproduce.
- A general conflict-resolution manifest, partial selection engine or web administration page introduces behavior beyond initial selection for this authentic clean week.
- Adding a batch table or mutable selected flags duplicates ledger authority and requires a schema change before the first analytical slice.

## Rationale

An explicit export/review/apply boundary makes the existing ledger usable while retaining the student's control over which evidence is approved. A fixed clean-week batch keeps the first implementation small and explains failure without inventing conflict or quality exceptions. Atomic application and verified replay preserve the existing append-only history.

## Consequences

The student must inspect the exported report and explicitly authorize applying its digest before the agent applies it to the ordinary database. Approval of this ADR or its code is not approval of unseen report contents. Automated tests may use clearly labeled test reviewers in isolated databases; these are synthetic workflow checks, not human approval records.

Any missing candidate, issue or additional revision prevents this initial batch from being applied, even if some keys could be reviewed separately. This is a bounded workflow restriction, not a new scientific exclusion rule. Existing decisions from another workflow are preserved. Later conflict handling, full-study preparation and AnalysisRun input freezing need their own concrete tasks.

SQLite transactions support serialized local work; this is not a concurrent production or tamper-proof review system. Model validation remains bypassable through arbitrary ORM/SQL. Archived DF issue/vintage timing remains unverified. Selecting revisions does not complete weather, analysis or the browser path.

## Verification

Planned isolated tests must establish:

- Export performs no database writes and includes every UTC/product key, raw lineage, candidate value, evidence and blocker; output is independent of the current working directory and refuses overwrite.
- Apply requires explicit digest/reviewer/reason and rejects malformed schemas, duplicate JSON fields/keys, unknown/omitted/foreign/out-of-window keys, changed bytes and wrong field types without decisions.
- Missing candidates, any issue, equal/different alternatives, pending/failed imports and unrelated existing decisions block the whole batch.
- Changed evidence, payload, import status or decision state between export and apply is rejected; changed evidence during application and an injected mid-batch failure roll back all new decisions.
- A clean authentic-package test in an isolated database creates exactly 336 decisions and 168 selected D/DF pairs; the anchor remains D=43926 and DF=46798 at 2025-07-07T00:00Z with its retained source locator.
- Identical replay preserves all decision IDs/timestamps/counts; changed reviewer/reason, mixed state and intervening decision history stop. An identical subsequent EIA import preserves the selections; new candidate/issue evidence makes them stale.
- Existing selection, import, identity and time tests remain passing. No mathematical forecast-performance result is computed by this task.

No new implementation test has run. Future reproducible commands and the concrete file scope are below.

## Concrete implementation plan for approval

**Objective:** Make initial review of the authentic electricity week reproducible through export and explicitly authorized atomic application, using the existing ledger.

**Branch/base:** `feat/phase1-initial-selection`, created from local `4a586d5` on the EIA-import branch. This includes the importer currently associated with draft PR #12; no merge or remote refresh is inferred. The prior uncommitted AI_LOG.md assessment entry is preserved.

The only drafting edits before approval are this Proposed ADR with its concrete plan and the mandatory root log. After explicit approval, the complete proposed task scope is:

| File | Intended change |
|---|---|
| `prototype/gridforecast/initial_selection.py` | New bounded export/validation/application service; use existing evidence/decision/read functions and standard-library JSON/hash tools. |
| `prototype/gridforecast/management/commands/review_eia_selection.py` | Thin mutually exclusive `--export PATH` / `--apply PATH` command; apply requires `--reviewed-sha256`, `--reviewer`, `--reason`; actionable CommandErrors and compact summaries. |
| `prototype/gridforecast/tests/test_initial_selection.py` | New isolated service/command/atomicity/replay/authentic-package tests described above. |
| `prototype/README.md` | Document export, human inspection, explicit application, replay, limitations and AI contribution. |
| `prototype/docs/DJANGO_GUIDE.md` | Explain command/service-to-ledger path, transactions, source trace, evidence freshness and the exact student review boundary. |
| `prototype/docs/IMPLEMENTATION_PLAN.md` | Record this bounded task's actual progress and remaining Phase 1 work without replacing the roadmap. |
| `prototype/docs/decisions/README.md` | Index ADR-0028 and its actual review/implementation status. |
| `prototype/docs/decisions/pr-phase1-initial-selection/README.md` | Originating-task index, governing ADR links, review boundary and actual PR URL only if later authorized/created. |
| `prototype/docs/decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md` | Record explicit approval evidence and actual scoped verification without rewriting decision history. |
| `AI_LOG.md` | Contemporaneous work, actual checks, approval/quiz/review evidence and outstanding limitations. |

No migrations, existing models/helpers/tests/importers, settings/URLs, dependency pins, source inputs, Git attributes or instructor documents are in scope. A discovered need to expand scope or change a substantive policy must be reported before implementation.

**Acceptance:** All planned checks pass; a read-only export from the ordinary database shows the actual evidence/blockers; isolated authentic tests verify selection and paired source identities. No ordinary-database apply occurs until the student reviews that generated report and explicitly authorizes its digest. No claim of complete Phase 1 follows.

From `prototype/`, run after implementation on Windows:

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

From the repository root, run `git diff --check`. Use `.venv/bin/python` on POSIX; no native macOS/Linux execution is promised by a Windows pass. After code tests pass, export to a fresh explicit temporary path and provide the report/digest and actual evidence summary for student inspection. Apply/replay commands will be provided with that real path/digest rather than fabricated approval values.

**Risks and mitigations:** Complete-scope validation prevents silent partial selection; fresh evidence comparison prevents stale approval; sole-ledger reuse avoids duplicate history; one atomic batch prevents partial writes. The strict clean-week rule can block future revised snapshots and intentionally requires a later scoped workflow. No human review is inferred from a digest, successful test or lack of objection.

**Review handoff:** Explain the actual command/transaction/read path; ask scoped code questions and a practical test/debugging exercise without supplying answers first. Show exact changed files, diff and tests. No staging, commit, push, PR creation, ready action or merge is authorized by the current implementation request.

[Phase 1 roadmap](../../IMPLEMENTATION_PLAN.md) · [AI activity log](../../../../AI_LOG.md)

## Implementation and execution — November 16, 2026

Implemented the approved three Python files and seven documentation/index/log paths. Existing models, migrations, selection/registration/import helpers, prior tests, dependency pins, settings/URLs and input bytes are unchanged. Shared source records, import configurations and artifacts appear once in the report; all 336 ordered logical keys reference that lineage. Readable JSON retains candidate/issue details and history. Separate counters distinguish multiple candidates from candidates with conflicting numeric values; neither is silently approved.

| Actual check | Result |
|---|---|
| Runtime inspection | Windows; Python 3.12.14, SQLite 3.53.1 |
| First new-suite attempts | Missing process DJANGO_SECRET_KEY stopped setup; a temporary process-only verification value resolved it. A fixture named run then shadowed unittest.run; renamed to import_run. No application/data-setting change. |
| Corrected new-module suite | **29 passed in 80.081s**, isolated in-memory database |
| manage.py check | No issues |
| manage.py makemigrations --check --dry-run | No changes detected |
| Approved seven-module combined command above | **153 passed in 111.544s**, isolated in-memory database migrated through 0001–0003 and destroyed by Django |
| Scope/AST/documentation checks | Exact ten-path scope, empty index, Python AST parsing, relative links, terminal newlines, whitespace and git diff --check passed |
| Ordinary manage.py review_eia_selection --export at fresh temporary path | 336 represented D/DF keys across 168 expected/represented hours; 168 candidates per family; zero missing/multiple/conflicting-value/quality-issue/prior-decision/blocked keys |
| Export preservation/anchor audit | All eleven ordinary model counts and the SQLite file hash unchanged; zero decisions. Rehashed report, checked unique/full key set and D=43926/DF=46798 at 2025-07-07T00:00Z against report source locator 216567. |

The corrected new-module pass precedes the final represented-key/conflicting-value counter assertions; the final 153-test run includes those changes. Exact environment setup for agent tests used a clearly labeled temporary process DJANGO_SECRET_KEY, following the existing README's configuration contract. No secret or environment file was created or changed. Expected synthetic exceptions exercise rollback/failure behavior; no failed application test remains.

The ordinary exported evidence file is **971,816 bytes**, at `C:/Users/jquie/AppData/Local/Temp/gridforecast-initial-selection-review-20261116-d04a665d.json`, with raw-byte SHA-256:

```text
b2ef18c2a28bf807bd06758bd1daf2b24e1e200632bffbc5895e3cad9b7e1266
```

Ordinary counts remain Authority=1, AuthorityHour=168, SourceArtifact=2, SourceRetrieval=1, ImportRun=1, SourceRecord=168, SeriesDefinition=2, DemandObservation=168, PublishedForecastObservation=168, QualityIssue=0, SelectionDecision=0. Only isolated tests applied/replayed decisions, using explicitly synthetic reviewers. The real report has not been approved or applied. A clear workflow report does not establish passed scientific gates, historical issue/vintage authenticity or forecast-performance results.

No source download/API test, new migration/dependency, real analytical metric, weather, AnalysisRun, HTTP/browser path, full-study preparation or native macOS/Linux execution was performed. No staging, commit, push, PR or merge. Generated-code inspection, student scoped answers/practical rerun and explicit approval of this report/digest remain pending; agent tests and this documentation do not establish comprehension. The next review step is inspection of the complete implementation diff and exported report; applying to the ordinary database additionally needs the student's supplied reviewer name/reason and explicit authorization of these exact bytes.

## Student review progress — November 16, 2026

The student answered the first replay question: "sole matching original event and unchanged evidence, Mixed state, a different reviewer/reason, changed evidence or an intervening resolution." This correctly identifies the sole original event/evidence requirements and the main replay blockers. Agent feedback makes the implementation detail explicit: each key must have exactly one sequence-1 selected event with the same typed candidate, complete evidence and supplied reviewer/digest-bound reason. This records one scoped answer, not blanket comprehension or generated-diff/report approval.

Next is a student-owned practical exercise in `test_changed_bytes_fail_even_when_json_meaning_is_unchanged`: temporarily remove only `+ b"\n"` from the write_bytes argument, predict the test's behavior before running, then run that single test and explain the result. Restore the original line afterward and rerun the combined seven-module suite. The agent has not modified or run this exercise for the student. No prediction, exercise result/restoration, new student passing run, full-diff inspection or ordinary report approval is inferred from the replay answer.

The student then supplied the modified single-test result: **1 test in 3.252s**, failing with `InitialSelectionError not raised`. They explained that the JSON meaning was unchanged. Feedback corrects the causal detail: JSON meaning is unchanged in both versions; the original appends whitespace bytes and invalidates the recorded file SHA-256, while the temporary edit writes identical bytes and leaves the digest valid. Apply therefore raises no hash-mismatch error, so the exception assertion fails and the later zero-decision assertion is not reached. This is an expected exercise result, not an application defect. No separate prediction before execution was supplied or inferred.

Read-only inspection confirms the temporary write_bytes(read_bytes()) edit remains. Preserve the student-owned edit and request restoration of the original appended-newline line followed by the seven-module suite above. No restored fixture, student full-suite pass, independent corrected explanation, full-diff acceptance or report application approval is recorded yet. The agent changed only review documentation and did not edit/run the exercise or apply the ordinary report.

The student subsequently supplied `Ran 153 tests in 40.635s` / `OK` in response to the restored seven-module command. Record a **student-reported restored 153-test pass in 40.635s**, separately from the agent's 111.544s pass. Read-only comparison confirms that the service, command and test file exactly match the originally tested review patch, including restoration of the appended-newline line. The agent did not restore the fixture or rerun the suite for the student. The changed-fixture/explanation/restored-run exercise is complete; the separate pre-run prediction and independently corrected causal explanation remain unreported and are not inferred.

The real report still has SHA-256 b2ef18c2a28bf807bd06758bd1daf2b24e1e200632bffbc5895e3cad9b7e1266 and a read-only check confirms zero ordinary SelectionDecisions. Reconcile the current review-status documentation and refresh the complete ten-file unstaged patch for student inspection. Full generated-diff acceptance and approval to apply the exact report with reviewer name/reason remain pending. No application/source/data change, new agent test run, staging, commit, push or PR follows from this student test result.

## Full-diff review and explicit report authorization — November 16

The student stated: "Full diff reviewed by Jake Burleson, review required before commit and push." Exact reconstruction verified the reviewed ten-file patch byte-for-byte, SHA-256 c14322efa1434058b5d9f0dc60fd7800af9c9a596415abc3ad765dcb2a6d2a7e, before acknowledgment edits. This confirms full generated-diff review; it does not by itself approve the evidence report or authorize commit/push.

Asked specifically whether to apply report SHA-256 b2ef18c2a28bf807bd06758bd1daf2b24e1e200632bffbc5895e3cad9b7e1266 as reviewer "Jake Burleson" with reason "Review required before commit and push", the student explicitly answered: "Yes, apply that report with those details." Reverified the exact report bytes. This separately authorizes the ordinary application and verification/replay now; record its actual results below only after execution. No reviewer or approval is inferred from the previous tests. The index is empty, and staged-diff inspection and explicit commit/push authorization remain separate.

**Actual application:** Executed `review_eia_selection --apply` through Django's `call_command` with the exact authorized file/digest/reviewer/reason. Output: `created_decisions=336`, `verified_decisions=336`, `reused=false`. Verified every event is sequence-1/selected with reviewer Jake Burleson and the exact reason plus review SHA-256. All 168 D/DF pairs returned selected via `current_selection`; the first pair remains D=43926/DF=46798 at 2025-07-07T00:00Z, same SourceRecord/parent locator 216567.

Repeated the exact authorized command: `created_decisions=0`, `verified_decisions=336`, `reused=true`. Compared all stored event fields before/after replay, including IDs/timestamps; all unchanged. Ordinary SelectionDecision count is now 336; all other ten model counts remain the previously recorded values. Original report bytes/hash are unchanged; its zero prior-decision count describes evidence exported before application and must not be rewritten for replay. This is actual authorized ordinary-database verification, separate from the prior agent/student test suites; no redundant full-suite rerun for unchanged application code.

Reconciled the existing README/guide/roadmap/index/log review statuses. No source/application/test/schema/dependency change or scientific analysis occurred. The ignored SQLite database is not a commit input. Full generated-diff review and exact-report application are complete; staged-diff inspection and explicit commit/push authorization remain pending. No staging, commit, push, PR, merge or broader student-comprehension claim follows from report approval.

## Staged review handoff — November 16

The student explicitly requested: "Give me the staged diff to review." This authorizes staging the ten reviewed/approved task files, including the current documentation/log acknowledgments, and exporting the exact staged patch for inspection. It does not confirm staged inspection or authorize commit/push/PR. Proposed commit contents are the new service/command/test, README/guide/roadmap, ADR/task/global indexes and AI log; proposed subject: `Integrate initial electricity selection`. Relevant evidence remains the unchanged agent/student 153-test passes, authorized 336-decision application/168-pair audit and verified replay. Show status/relevant diff and named contents before staging, then validate the staged scope, source-code bytes, ignored database and whitespace. Actual staged patch path/hash and index state follow in tool/completion output. No new application test or scientific result is claimed for preparing this review package.

## Staged inspection and commit/push authorization — November 16

The student confirmed: "Diff reviewed, commit and push approved." Reverified exact staged bytes against the supplied ten-file review patch at SHA-256 aab0d1566e17624110aeb3ca2790e7e1555417c8ac4637a90543d9f32e07a1e6, with no unstaged changes. This satisfies the staged-inspection prerequisite and explicitly authorizes the normal commit and push of feat/phase1-initial-selection. No PR, ready action, approval or merge is authorized.

Record these truthful review/authorization acknowledgments in the existing seven documentation paths, restage those named paths and verify unchanged tested application/test/source bytes and exact ten-file scope. Commit as `Integrate initial electricity selection`, referencing ADR-0028 and governing ADRs 0024/0027, then push normally with upstream tracking. Actual commit hash, push result and clean local/upstream/remote verification are supplied by Git/completion output, without another trailing uncommitted activity entry. No full-suite rerun for acknowledgment-only edits; previous agent/student 153-test passes and the actual authorized apply/replay/anchor audit remain the verification evidence.
