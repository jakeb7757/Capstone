# ADR-0027: Load a bounded logical import atomically

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "All approved, go ahead and get started", approving both ADRs and the concrete implementation plan. Historical proposal wording below is preserved; this metadata governs.

Documentation drafting is authorized. This decision and its implementation await explicit approval.

## Context

Approved [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md) identifies a logical import but expressly leaves executor/reuse/recovery behavior open. Existing registration preserves candidates/quality evidence but does not coordinate a file import. [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) requires explicit selection and excludes pending/failed chosen imports. The bounded importer must avoid partial data appearing complete, preserve failure evidence and define what successful rerun actually verifies.

## Decision

Propose a small serialized local executor using existing models and distinct provenance/status/load transactions. No new table, generic executor or automatic selection is added.

First validate input package/sidecar schemas, fixed scope, hashes and acquisition agreement without database writes. In one short transaction, compare/register parent/extract artifacts and real parent retrieval evidence, and create the content/parser/configuration-identified ImportRun as pending. Retain complete configuration/digest. Conflicting stored identity/payload is an error, never an update. Another genuine retrieval may be retained independently of the logical transformation.

For a new pending run, use a separate transaction.atomic load block. Validate/reuse the declared authority/series definitions without rewriting metadata, ensure the 168-hour independent spine, parse raw records, save SourceRecords with explicit validation and invoke existing register_candidate for D and DF. All row/issue/identity validation remains explicit; database keys alone do not establish source correctness. Required D/DF series descriptions are fixed by the implementation and compared on reuse; incompatible definitions stop rather than change immutable evidence.

Complete missing/invalid/fractional/out-of-range value processing by retaining raw records and existing numeric QualityIssues with no fake numeric row. Preserve valid zeros/negatives, duplicates and conflicts. Entire absent hours remain spine-only and appear in the explicit gap summary; do not invent SourceRecords. At the end of that same transaction, persist counts/gaps/issues and mark succeeded. Success means the declared input was processed, not that all observations are valid or any quality gate passed.

If processing fails, roll back all new load-block authority/series/hour/record/candidate/issue writes, then record failed status, finish time and sanitized error/locator in a separate transaction on the already durable run. Retain artifacts/retrieval evidence. Do not invent a key-scoped issue when a structural error has no valid hour. Catchable errors can be recorded; process interruption/database failure can leave pending. Do not claim universal crash recovery.

On rerun, **pending or failed logical identities stop**. No implicit retry, reset, deletion, partial-state repair, attempt table or timestamp-based new identity is introduced. A future recovery workflow requires its own reviewed decision; parser/configuration changes must reflect real declared transformations rather than bypass a failed run.

A succeeded run is reused only after comparing its stored configuration, expected raw records/locators and typed candidate/numeric-issue evidence with the input. Missing/contradictory/extra imported records/candidates are corruption and stop without repair. Preserve legitimate subsequent quality/selection history; do not recompute or overwrite original summary/timestamps as if another import happened. Successful reuse adds no rows/candidates/issues/SelectionDecisions; another genuine parent retrieval event may be registered separately. This keeps an already explicit selection fresh on an identical rerun.

No import outcome calls record_decision, invents a reviewer or selects a singleton/latest candidate. Changed transform/source evidence retains new candidates and lets ADR-0024 detect stale prior selection. Initial selection/analytical eligibility remains a later bounded reviewed workflow.

The command prints a compact development-slice summary: run/status/reused flag, artifact references, expected hours, raw row/unique represented-hour counts, absent UTC-hour list, typed candidate counts, numeric issue categories and conflicting-key count. Keep denominators distinct. No release/vintage/forecast-performance claim follows from the summary. Use thin management commands around explicit parsing/import functions; no downloads or work in Django views.

## Alternatives Considered

| Alternative | Reason rejected |
|---|---|
| One outer transaction including run creation/failure evidence | A rollback can erase that the logical import failed |
| Commit each row and mark success later | Leaves partial data that requires additional recovery/visibility rules |
| Reuse succeeded status without checking retained evidence | Can silently accept a missing/corrupted prior load |
| Automatically delete/resume/retry failed state | Erases evidence or needs attempt/concurrency policy outside this bounded executor |
| Mark every import valid/selected or choose the latest candidate | Conflates processing, quality eligibility and human revision review |

## Rationale

A durable run plus one atomic load provides an explainable boundary: either a complete declared load commits, or its new data rolls back while the run can record failure. Verified reuse implements the existing idempotency policy without trusting status alone. Explicit refusal of incomplete state keeps recovery decisions visible rather than inventing an operational subsystem.

## Consequences

A transient failure may need a later reviewed recovery procedure; the prototype intentionally does not hide that limitation. Shared source/hour/series evidence can preexist and remains protected; rollback removes only new writes in its load block. Raw malformed input remains attributable through the retained artifact even without a valid row key. Existing validation can still be bypassed through arbitrary ORM/SQL, and serialized local transactions are not concurrent production guarantees. Loading this week does not complete selection, weather, persisted analysis, HTTP delivery or final full-study startup.

## Verification

Planned tests cover successful new load and verified identical reuse; acquisition-only changes; no automatic selection; exact configuration/payload/locator comparison; missing/nonnumeric/precision/conflict/gap accounting; prior selection freshness on identical reuse and staleness after changed evidence; atomic rollback and retained failed run/provenance; refusal of pending/failed identities; successful-state corruption detection without repair; preservation of legitimate later reviews; command defaults/explicit paths; and isolated authentic 168-hour/336-candidate acceptance. Test simulated interruption's possible pending state without claiming real crash/production recovery.

Future combined command is in the [concrete plan](../../PHASE1_EIA_IMPORT_PLAN.md). New code/tests/real import do not exist yet; prior 92-test results cover the foundation only.

[Source contract proposal](0026-eia-balance-csv-contract.md) · [AI activity log](../../../../AI_LOG.md)
