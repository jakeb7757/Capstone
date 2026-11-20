# ADR-0053: Import and review full-study aggregate net generation

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-20. The developer replied “ADR approved” to the request to approve ADR-0053 and its file plan.

## Context

[ADR-0038](../pr-phase2-aggregate-generation/0038-aggregate-generation-storage.md) establishes the `NG` candidate schema and exact signed whole-MW policy. [ADR-0039](../pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md) and [ADR-0040](../pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md) govern the SWPP development week. The full study has authentic blanks and uses both CSV and workbook evidence. [ADRs 0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md), [0051](../pr-phase2-full-study-eia-import/0051-full-study-demand-and-forecast-import.md), and [0052](../pr-phase2-full-study-eia-selection/0052-reviewed-full-study-demand-and-forecast-selection.md) establish the frozen sources, atomic annual import, and digest-bound annual review for demand and archived forecasts.

A read-only scan verified all five BALANCE/workbook extracts and parsed the reported NG fields with the existing whole-MW validator. All 28,512 source rows have distinct authority-hour keys.

| Authority | Numeric 2025 keys | Reported 2025 blanks | Numeric December 2024 warm-up keys |
|---|---:|---:|---:|
| SWPP | 8,760 | 0 | 744 |
| MISO | 8,737 | 23 | 744 |
| ERCO | 8,712 | 48 | 744 |
| Total | 26,209 | 71 | 2,232 |

## Decision

1. Add `import_eia_study_generation` for SWPP, MISO, and ERCO in the separate study database. Use the verified package's two BALANCE CSV extracts for their covered 2025 interval starts and the three workbooks for December 2024 and the leading January hours. Consume the verified `Net Generation (MW)` and `Net generation` fields with the existing exact signed whole-MW parser. Retain raw payloads, original UTC hour-ending labels, parent CSV record and line spans, and original workbook worksheet, row, UTC serial, and reported NG cell references. Preserve authentic blanks, invalid values, and candidate revisions as source-linked evidence.
2. Use the existing UTC authority-hour spine, `NG` series, candidate model, and selection ledger. Create or verify the spine independently of observation counts under ADR-0051. Keep a separate NG transformation identity per extract and share the content-addressed source artifacts and saved retrieval evidence. Load the five NG runs as an atomic cohort, retaining failure diagnostics after a rollback as in ADR-0051. Verify provenance, raw evidence, candidates, diagnostics, summaries, and run membership on exact replay. Reject databases containing the bounded D/DF or NG import before annual writes. Report source, candidate, blank, invalid, conflict, and absent-hour counts by authority and period.
3. Add `review_eia_study_generation_selection` with a distinct NG report schema and `--export` and `--apply` operations. Export the same UTC scope as the import, with 26,280 target keys and 2,232 warm-up keys. Reuse ADR-0052's evidence rules. One numeric candidate from the verified cohort with zero key-scoped issues is eligible for proposed selection. A verified reported blank with no candidates and exactly its source-linked missing diagnostic remains undecided. An unexplained gap, changed or ineligible evidence, a conflicting or additional candidate, or any other key-scoped issue blocks initial application. The NG report summaries count keys per authority and period.
4. Bind apply to the exact report bytes and SHA-256, explicit reviewer, and reason. Append typed NG decisions in one transaction and read them back against verified live evidence. Reject incomplete or intervening histories and verify exact replay with stable decision IDs and timestamps. Applying the batch to the ordinary study database requires the developer's separate authorization of the inspected digest, reviewer, and reason.
5. Reuse the annual source verifier and the shared parts of the annual import and review flows. Keep product-specific settings explicit. Preserve D/DF commands, v1 report and run configurations, existing selections, and replay semantics. This increment uses the current schema and dependencies.

## Alternatives Considered

- Extend the D/DF transformation and review bundle to include NG. That would create different D/DF run identities and change the approved v1 report and review scope.
- Copy the annual D/DF implementation into a standalone NG importer and review service. That would duplicate provenance validation, failure handling, and batch replay checks that must remain consistent.
- Generalize all electricity families in this increment. Fuel and bilateral interchange have multiple keys per hour and separate eligibility decisions, so an engine designed around all of them now would require assumptions outside the NG scope.

## Rationale

Annual NG has the same source containers and one-product-per-authority-hour shape as the existing annual flow. A dedicated transformation and review preserve the identity of the D/DF work while allowing the existing provenance and ledger checks to be reused. The verified blank case lets the report account for all expected hours and preserve known gaps.

## Consequences

NG stores a second set of run-scoped raw records alongside D/DF, linked to the same source artifacts. The 71 verified blanks remain visible with zero selection events. This workflow provides selected reported NG evidence for later quality checks and generation-share calculations. Annual coverage decisions and regression eligibility remain governed by their separate policies. The compatibility risk is drift in D/DF configuration, raw workbook payloads, report bytes, or replay while sharing the execution paths.

## Verification

- Test reported field and locator mapping, exact signed values and invalid values, verified blanks, additional revisions and conflicts, failed or partial cohorts, rollback, replay corruption, changed reports or evidence, and unrelated or intervening decisions. Test rejection of a database containing either bounded import.
- In a migrated disposable SQLite database, load D/DF and NG, verify 28,512 NG raw rows, 28,441 NG candidates across both periods, and all 71 source-linked blanks. Trace 33,660 MW at the first 2025 SWPP hour to `SWPP.xlsx` cell `J83325` and 43,941 MW at `2025-07-07T00:00Z` to BALANCE parent record `216567`. Trace the MISO blank at `2025-07-24T06:00Z` to parent record `128644`. Export, apply with a test reviewer, and replay. Verify 28,441 typed NG decisions, zero decisions at blank keys, stable IDs and timestamps, and SQLite integrity and foreign keys.
- Confirm existing D/DF import and review reuse the original identities and report bytes after NG processing. Run the focused annual study, bounded NG, authority spine, and ledger regression tests, `manage.py check`, `manage.py makemigrations --check --dry-run`, and `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_study.py` | Read NG fields and workbook cell locators through verified extracts while preserving the existing D/DF reader output. |
| `prototype/gridforecast/ingestion/eia_study_demand.py` | Reuse the annual import and verification flow for the NG transformation with an explicit NG entry point. |
| `prototype/gridforecast/study_demand_selection.py` | Extend the annual review flow with a distinct NG schema, typed pointer and summaries while preserving the D/DF report contract. |
| `prototype/gridforecast/management/commands/import_eia_study_generation.py`, `prototype/gridforecast/management/commands/review_eia_study_generation_selection.py` | Expose the NG import, review export, and reviewed application. |
| `prototype/gridforecast/tests/test_eia_study_generation.py` | Exercise the NG workflow and D/DF compatibility. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document the commands and trace the NG source record to a reviewed decision. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record review status, decisions, and verification. |
