# ADR-0052: Review and select full-study demand and archived forecasts

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-20. The developer replied “ADR approved” to the request for approval of ADR-0052 and its implementation scope.

## Context

[ADR-0051](../pr-phase2-full-study-eia-import/0051-full-study-demand-and-forecast-import.md) imports the frozen EIA demand (D) and archived forecast (DF) candidates for SWPP, MISO, and ERCO into the study database. The existing [selection ledger](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) requires explicit decisions. The bounded [D/DF review](../pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md) expects a numeric candidate for every key. The frozen annual inputs have 143 reported blanks. [ADR-0043](../pr-phase2-fuel-generation-selection/0043-reviewed-fuel-generation-selection.md) provides a precedent for retaining source-confirmed blanks while reviewing the numeric candidates.

## Decision

1. Add `review_eia_study_demand_selection` for the ADR-0051 study database, with explicit `--export PATH` and `--apply PATH` operations. The fixed scope covers D and DF at UTC interval starts from December 1, 2024 through January 1, 2026, with the end exclusive. Report 52,560 target keys and 4,464 warm-up keys separately. Reuse the importer's read-only verification of the five succeeded input runs, including the spine, raw rows, numeric diagnostics, and source lineage. Require an existing study import before exporting or applying a review.
2. Classify each key from all retained candidates and issues. Propose a selection when there is exactly one numeric candidate from the verified import cohort and zero key-scoped issues. Classify a key as `reported_blank` when it has zero candidates and only the source-linked `missing` diagnostic for the verified reported field from that cohort. Retain its original value, locator, and diagnostic in the report and leave the key without a decision. Any other evidence combination blocks application of the batch. This includes extra candidates even when their values agree, invalid values, unexplained gaps, ineligible lineage, and additional issues. Unexpected changes to the verified cohort or spine stop verification.
3. Export a deterministic, versioned JSON file with all expected keys and their dispositions, evidence IDs, candidate values, issues, retained raw fields and original locators, and verified run and source identities. Share source records by ID across D and DF. Summarize expected, proposed, blank, blocked, and pairable counts by authority and period. Export reads SQLite, refuses overwrite, and prints the file's SHA-256 for inspection. The application report represents an initial review, so export requires an empty decision history for these keys.
4. Apply only with the exact reviewed SHA-256, an explicit nonblank reviewer, and a nonblank reason. In one SQLite transaction, rebuild the report from verified live evidence and require its exact bytes. Validate that the batch has at least one selection, zero blocked keys, and either an empty scoped decision history or the complete matching replay history. On first application, append sequence-1 selected events to `SelectionDecision` using the existing D/DF pointers and complete evidence snapshots. Store the digest with the supplied reason. Use batched validation and insertion to keep the annual review practical. Before commit, read back the events and check the authority/hour and typed pointer, succeeded-run and evidence membership, reviewer, reason, timestamp, and unchanged source evidence. Any failure rolls back all new events.
5. Exact replay checks the original reviewer, reason, report digest, and selected candidates against the complete scoped history, preserving event IDs and timestamps. Verify that every reported blank still has zero decisions. Refuse changed evidence, partial or intervening history, or another review identity. Existing reads continue to derive current selections from the ledger under ADR-0024. Applying the workflow to the ordinary study database requires separate developer authorization of the actual report digest, reviewer, and reason. Verification uses a disposable database and an explicitly labeled test reviewer.

## Alternatives Considered

- Applying the bounded D/DF rule unchanged would block the entire annual batch on authentic blanks. ADR-0043's verified blank approach lets the report preserve those keys and their evidence.
- Writing an exclusion event for each blank would add ledger history where the importer already retains a source-linked missing diagnostic and there is no candidate to select.
- Applying separate authority or product reports would reduce each transaction's size but increase the number of approvals and introduce partially applied study states.
- Calling the existing per-key writer for every event would reuse its validation directly and repeat its database queries 56,881 times. Use the same ledger invariants in an annual batch and verify the resulting events before committing.

## Rationale

A single digest gives the developer an inspectable record of every expected D/DF key, including the gaps. Batching keeps the annual review feasible with the existing database and models. The independent authority-hour spine and typed candidate pointers keep selected D and DF values traceable and paired at most once per hour.

## Consequences

The report is local to the imported database and may be large. Its digest binds approval to report bytes. Human inspection is a separate step. Any later evidence requires explicit review, and a different vintage or conflicted key may need a separate resolution task. Selection establishes the candidate revision used. [ADR-0009](../pr-phase0-design/0009-quality-gates.md) still governs coverage thresholds and analytical exclusions. Monthly quality reports and forecast reliability metrics follow in subsequent tasks.

## Verification

- Test deterministic read-only export, overwrite refusal, digest binding, scope and lineage changes, typed pointer and evidence validation, genuine blanks, additional issues and revisions, failed or missing import runs, mixed or intervening history, and rollback after an injected batch failure. Check exact replay and stale behavior with the existing selection reader.
- Migrate a disposable SQLite database, import the frozen study package, export, apply with a test reviewer, and replay. Reconcile 56,881 selected keys, with 26,209 target D, 26,208 target DF, and 2,232 warm-up selections per product. Check all 143 target blanks and confirm 26,161 target pairs across SWPP (8,736), MISO (8,737), and ERCO (8,688), plus 2,232 warm-up pairs. These are source-based expectations before later quality screening. Trace selections and blanks to the original CSV/workbook evidence and verify stable IDs and timestamps on replay, import reuse, and SQLite foreign keys.
- Run the annual review tests alongside the existing study import, bounded D/DF review, and ledger tests, plus `manage.py check`, `manage.py makemigrations --check --dry-run`, and `git diff --check`. Record executed commands, counts, and timings in the AI log.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_study_demand.py` | Expose the verified, read-only study import replay for use inside the review transaction. |
| `prototype/gridforecast/study_demand_selection.py` | Implement the annual review report, classification, atomic selection, and replay using the existing ledger. |
| `prototype/gridforecast/management/commands/review_eia_study_demand_selection.py` | Provide the export and apply CLI with actionable errors. |
| `prototype/gridforecast/tests/test_study_demand_selection.py` | Exercise scope, evidence, atomicity, replay, and compatibility with existing selection reads. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document the review workflow and trace a selected value and a reported blank. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, approval, and verification. |
