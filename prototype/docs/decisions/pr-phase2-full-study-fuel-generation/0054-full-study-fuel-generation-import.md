# ADR-0054: Import full-study generation by fuel

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-20. The developer replied “ADR approved” to the request to approve ADR-0054 and its implementation file plan.

## Context

[ADR-0041](../pr-phase2-fuel-generation/0041-fuel-generation-storage.md) approves 16 reported fuel products and their BALANCE CSV and workbook field mappings. [ADR-0042](../pr-phase2-fuel-generation-import/0042-bounded-fuel-generation-import.md) and [ADR-0043](../pr-phase2-fuel-generation-selection/0043-reviewed-fuel-generation-selection.md) cover import and reviewed selection for the SWPP development week. [ADR-0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md) freezes the study sources. [ADR-0051](../pr-phase2-full-study-eia-import/0051-full-study-demand-and-forecast-import.md) and [ADR-0053](../pr-phase2-full-study-aggregate-generation/0053-full-study-aggregate-generation.md) establish the annual import and replay pattern for demand, archived forecasts, and aggregate generation. Fuel adds up to 16 fields per authority-hour, with all 16 products stored in one candidate model.

A read-only scan verified the frozen package and parsed all 16 fields in the two BALANCE extracts and three workbook supplements. The 28,512 source rows cover distinct authority-hour keys. All 456,192 fuel-hour fields are either signed whole-MW values or reported blanks.

| Authority | 2025 numeric | 2025 blank | December 2024 numeric | December 2024 blank |
|---|---:|---:|---:|---:|
| SWPP | 70,080 | 70,080 | 5,952 | 5,952 |
| MISO | 69,555 | 70,605 | 5,208 | 6,696 |
| ERCO | 78,006 | 62,154 | 6,696 | 5,208 |
| Total | 217,641 | 202,839 | 17,856 | 17,856 |

## Decision

1. Add `import_eia_study_fuel_generation` for the separate study database. Read the verified BALANCE extracts for their 2025 scope and the verified workbooks for December 2024 and the leading January 2025 hours. Require the 16 exact reported headers from ADR-0041 in every input before database writes. Retain the complete CSV payload and original parent record and physical line span. For workbooks retain the sparse cell payload and worksheet, row, original UTC serial, and reported field cell references. The sparse data distinguish an omitted cell from an explicit empty cell.
2. Use the shared annual UTC spine, existing fuel series and candidate model, and exact signed whole-MW validator. Preserve zeros, negatives, and distinct revisions. Record reported blanks, invalid numeric tokens, and conflicting candidates as source-linked diagnostics for their fuel series and hour. Report source, represented and absent hour, per-product candidate and numeric issue, and conflict counts by authority and period. An absent source hour remains visible on the spine.
3. Give the fuel transformation its own versioned identity for each extract and share the source artifacts and retained retrievals. Reject databases containing a bounded D/DF, NG, or fuel import before annual writes. Follow ADR-0051 for the atomic five-run load, durable failure diagnostics, and verified replay. Read and validate candidates by model across all of its products so a misplaced or extra fuel candidate cannot be hidden by totals. Compare the original run configuration, source records, candidate membership, diagnostics, and summaries on replay. Preserve the existing D/DF and NG identities, outputs, and replay behavior.
4. End this increment at candidate import and diagnostic reporting. Scope the fuel review report and its application after measuring the full-size import and replay. Determine structural nonreporting and fuel coverage eligibility separately under [ADR-0009](../pr-phase0-design/0009-quality-gates.md).

## Alternatives Considered

- Add fuel fields to the existing NG cohort. That changes its transformation identity and its saved evidence and mixes two distinct record families.
- Import each fuel separately. Sixteen cohorts would each retain a copy of the same wide source rows and could finish independently, making it harder to verify complete coverage.
- Deliver annual reviewed selection in the same increment. The current annual review builds a full report in memory. Fuel needs a measured export and application design for 456,192 keys, plus explicit evidence rules for reviewed selection.

## Rationale

A dedicated cohort fits the wide source rows and keeps the existing annual replay guarantees. Reusing the verified package and candidate model makes each fuel value traceable to an original reported field while keeping each expected authority-hour unique.

## Consequences

The import adds 28,512 run-scoped raw records, 235,497 numeric candidates, and 220,695 blank-field diagnostics to a fresh study database. The larger evidence volume increases SQLite storage and peak memory during import and replay. Measure both workflows on disposable SQLite and use bounded batches where needed while preserving atomicity. Controls for coverage, generation shares, and the regression experiment remain separate.

## Verification

- Test all required source fields, original locators, whole-MW parsing, retained signed values and blank diagnostics, absent hours, multiple fuels sharing a source record, and equal or conflicting revisions. Test database guards, atomic rollback, failed and incomplete cohorts, and replay rejection for missing, extra, or misassigned fuel candidates and changed diagnostic evidence.
- In a migrated disposable SQLite database, load D/DF, NG, and the frozen fuel cohort. Reconcile 28,512 fuel raw records, all expected hours, the per-period totals above, 18,005 reported zeros, and 14,105 negatives. Trace SWPP natural gas at `2025-01-01T00:00Z` to 10,853 MW at `SWPP.xlsx` cell `S83325`, and at `2025-07-07T00:00Z` to 17,636 MW at BALANCE parent record `216567`. Verify the blank wind-with-battery field on each of those rows. Replay and check stable run, candidate, and diagnostic identities, zero fuel decisions, continued reuse of D/DF and NG runs, and SQLite integrity and foreign keys. Record the runtime and database size.
- Run the relevant annual import and review, bounded fuel import, model, and ledger tests, plus `manage.py check`, `manage.py makemigrations --check --dry-run`, and `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_study.py` | Expose verified fuel field projection and source locators from the existing extracts. |
| `prototype/gridforecast/ingestion/eia_study_demand.py` | Add the annual fuel configuration and adapt shared candidate load and replay to handle multiple products in one model. |
| `prototype/gridforecast/management/commands/import_eia_study_fuel_generation.py` | Expose the annual import and replay with the usual JSON diagnostics. |
| `prototype/gridforecast/tests/test_eia_study_fuel_generation.py` | Verify source mapping, annual import, diagnostics, rollback, and replay integrity. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document preparation and how to trace a fuel value and blank field. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval, index the decision, and log verification. |
