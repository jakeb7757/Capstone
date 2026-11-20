# ADR-0055: Frozen-study selection manifest and annual interchange ingestion

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Antigravity

**Approval recorded:** 2026-11-20. The developer replied “ADR is approved. Let's begin implementing PR #37” approving ADR-0055 and its implementation scope.

## Context

[ADR-0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md) freezes the 2025 EIA sources for SWPP, MISO, and ERCO (`26,280` 2025 target authority-hours plus `2,232` December 2024 warm-up hours), and [ADRs 0051–0054](../pr-phase2-full-study-fuel-generation/0054-full-study-fuel-generation-import.md) load D/DF, NG, and 16 fuel series (`456,192` fuel-hour keys). Existing annual review exports ([ADR-0052](../pr-phase2-full-study-eia-selection/0052-reviewed-full-study-demand-and-forecast-selection.md), [ADR-0053](../pr-phase2-full-study-aggregate-generation/0053-full-study-aggregate-generation.md)) serialize 114–125 MB JSON files embedding database primary keys, creation timestamps, and full 65-column `SourceRecord.raw_payload` rows. That format cannot scale cleanly to `456,192` fuel keys or `218,592` bilateral keys and is not portable across fresh clones for unattended `python manage.py review_demo` startup under [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md). Duplicating 65-column BALANCE payloads across cohorts also expands SQLite (425.8 MB after D/DF, NG, and Fuel).

Read-only scans of `prototype/data/study/eia-2025/` established exact family counts before coding:

| Family (scope) | Numeric | Reported blank | Absent source hour | Verified source anchors |
|---|---:|---:|---:|---|
| Fuel (`FUEL_*`, 16 products, 456,192 keys) | 235,497 (217,641 target; 17,856 warm-up) | 220,695 (202,839 target; 17,856 warm-up) | 0 | SWPP `FUEL_NG`: `10,853` MW (`SWPP.xlsx` `S83325`); `17,636` MW (BALANCE `216567`) |
| Total Interchange (`TI`, 28,512 keys) | 28,464 (26,232 target: SWPP 8,760, MISO 8,760, ERCO 8,712; 2,232 warm-up) | 48 (ERCO 2025) | 0 | SWPP `-388` MW (`SWPP.xlsx` `K83325`); `15` MW (BALANCE `216567`); ERCO blank `2025-12-04T06:00Z` (`65582`) |
| Bilateral Interchange (`BI`, 23 series, 218,592 keys) | 178,778 target (178,661 CSV + 117 workbook); 15,624 warm-up | 15,455 target (15,444 CSV + 11 workbook); 1,488 warm-up | 7,247 (`SWPP->SIKE` 3,623; `MISO->SIKE` 3,624 pre-`2025-06-01T05:00Z`) | `SWPP->MISO` `-1,095` MW (`SWPP.xlsx` `BR83325`); `-157` MW (INTERCHANGE `1085892`); `MISO->SIKE` blank (`631974`) |

The 23 declared bilateral series are SWPP (11: `AECI, EPE, ERCO, MISO, PNM, PSCO, SIKE, SPA, SPC, WACM, WAUW`), MISO (10: `AECI, IESO, LGEE, MHEB, PJM, SIKE, SOCO, SPA, SWPP, TVA`), and ERCO (2: `CEN, SWPP`). Extra workbook neighbor columns (`BHBA`, `WAUE`, `AEC`, `EEI`, `GLHB`, `CFE`) contain zero nonblank cells in the supplement window.

## Decision

1. **Compact Frozen-Snapshot Approval Manifest (`prototype/data/study/review_approvals.json`) and Streaming Verifier:**
   - Keep all `import_*` commands non-selecting ([ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md), [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md)). Preserve existing `review_eia_study_demand_selection` and `review_eia_study_generation_selection` commands and tests unchanged.
   - Compute a deterministic, database-independent streaming SHA-256 evidence digest per cohort in sorted natural-key order `(period, authority, family, product, counterparty_code, interval_start_utc)` from verified SQLite rows, binding disposition, source locator, `source_value_field`, normalized MW or diagnostic code/raw token, extract artifact SHA-256, and import configuration SHA-256 (excluding DB primary keys and wall-clock timestamps).
   - Classify every expected key into five explicit dispositions without blurring semantics:
     1. `proposed_selection` — exactly one numeric candidate from the verified succeeded cohort and zero key-scoped issues; receives a sequence-1 `SelectionDecision(outcome="selected")` with exact `reviewed_evidence={"candidate_ids": [pk], "quality_issue_ids": []}`.
     2. `reported_blank` — zero candidates and one source-linked `QualityIssue(code="missing")` from the verified cohort for the declared field; retains source evidence with no decision (`current_selection()` returns `(None, "no_decision")`).
     3. `absent_source_hour` — zero candidates, zero issues, and no source row; permitted only where explicitly declared and count-matched per series in the manifest (the 7,247 pre-June-2025 `SIKE` bilateral keys); any unexpected absent hour in D/DF, NG, Fuel, TI, or other BI series blocks application; receives no decision.
     4. `rejected_candidate` — non-blank rejected numeric diagnostic (`invalid_numeric` or `unsupported_precision`); counted distinctly and blocks initial frozen-snapshot application unless separately approved.
     5. `unreviewed_or_blocked` — extra candidates (including equal-valued revisions), `conflict` or `anomaly` issues, non-succeeded or foreign imports, unexpected absent hours, or intervening decision history; always halts unattended application immediately.
   - Add `apply_eia_study_selection` with `--inspect` / `--export-summary PATH` (read-only digest, disposition counts, sample anchors, and blockers) and `--apply-approval PATH` (verifies live streaming digests, per-disposition counts, `blocked == 0`, and explicit reviewer/reason; writes `SelectionDecision` rows atomically via `bulk_create(batch_size=5000)` and verifies read-back; exact replay returns `"reused": true` without mutating IDs or timestamps). Commit developer-approved EIA entries to `prototype/data/study/review_approvals.json` only after explicit developer authorization of the inspected digests and counts. Future PRs will extend this manifest for NOAA weather and `review_demo`.

2. **Annual Total Interchange (`TI`) Import with Projected Payload and Byte Traceability ([ADR-0044](../pr-phase2-total-interchange/0044-total-interchange-storage.md)):**
   - Add `import_eia_study_total_interchange` (`eia930-study-total-interchange`, v1) reusing `eia_study_demand.py`'s cohort lifecycle, spine, provenance, and replay verification. Existing D/DF, NG, and Fuel run identities and payloads remain unchanged.
   - For TI BALANCE CSV rows, store identity and TI-family fields (`Balancing Authority`, `UTC Time at End of Hour`, `Local Time at End of Hour`, `Total Interchange (MW)`, `Total Interchange (MW) (Adjusted)`, `Total Interchange (MW) (Imputed)`, `Sum(Valid DIBAs) (MW)`) in `SourceRecord.raw_payload`, and include `raw_row_sha256` (SHA-256 of exact original CSV row bytes from the verified `.csv.gz` extract) in `original_locator` alongside `parent_record` and physical line span to preserve full byte traceability without duplicating 58 unrelated columns.

3. **Annual Bilateral Interchange (`BI`) Import Across CSV and Workbook Supplements ([ADR-0047](../pr-phase2-bilateral-interchange/0047-bilateral-interchange-storage.md)):**
   - Add `import_eia_study_bilateral_interchange` (`eia930-study-bilateral-interchange`, v1) loading the two frozen INTERCHANGE CSVs (full 7-column payloads) and the three frozen workbook supplements (leading 2025 hours and December 2024 warm-up) across the 23 declared counterparty series.
   - Extend `_validate_bilateral_source()` in `models/electricity.py` to accept raw workbook Excel UTC serial strings (verified against `workbook_interval_start` and the declared epoch) alongside ISO UTC strings, preserving all existing bilateral validation and immutability checks.

## Alternatives Considered

- **Extend 125 MB in-memory JSON exports to Fuel and BI:** Too memory-heavy for 456,192 keys and unusable across fresh clones because primary keys and timestamps vary by run.
- **Auto-select during import without an approval manifest:** Violates [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) and [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) by removing explicit review binding.
- **Skip `SelectionDecision` rows for Fuel/BI:** Breaks uniform ledger staleness and selection verification across families.

## Rationale

Binding deterministic, DB-independent content digests and explicit 5-state disposition counts in a compact manifest preserves every ledger invariant while making full-study Fuel, TI, and BI selection fast, auditable, and reproducible for unattended `review_demo`. Projecting TI CSV fields with `raw_row_sha256` eliminates redundant column bloat without sacrificing source-byte verification.

## Consequences

SQLite database size, peak memory, import/selection durations, and cold-start times remain **unbenchmarked estimates until measured on disposable SQLite** during implementation verification. Coverage gate evaluation ([ADR-0009](../pr-phase0-design/0009-quality-gates.md)), full-study NOAA weather, and `review_demo` orchestration remain separate PRs.

## Verification

- Test all five dispositions, streaming digest determinism across independently seeded databases, digest/count/missing/conflict/rejected-candidate/unexpected-absent-hour blocking, atomic rollback, batched replay, TI `raw_row_sha256` traceability, BI CSV + workbook Excel-serial validation, and existing D/DF, NG, Fuel, selection, and slice tests.
- On disposable SQLite (`--settings=config.study_settings`), load D/DF, NG, Fuel, TI, and BI, apply `review_approvals.json`, reconcile all counts and source anchors, verify byte-identical replay plus `PRAGMA integrity_check` and `PRAGMA foreign_key_check`, and record **actual measured** DB size, peak memory, and elapsed timings.
- Run `manage.py check --settings=config.study_settings`, `manage.py makemigrations --check --dry-run`, `manage.py verify_eia_study`, and `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/electricity.py` | Accept workbook Excel UTC serials alongside ISO strings in `_validate_bilateral_source()`. |
| `prototype/gridforecast/ingestion/eia_study.py` | Add TI projected-payload reader with `raw_row_sha256` and BI CSV + workbook reader for the 23 counterparties. |
| `prototype/gridforecast/ingestion/eia_study_demand.py` | Add annual TI and BI import/verify functions and expose `verify_study_fuel_generation_import`. |
| `prototype/gridforecast/study_demand_selection.py` | Add streaming canonical digest, 5-state disposition classifier, compact summary export, and batched frozen-approval apply/replay across all 5 EIA study cohorts while preserving existing review APIs. |
| `prototype/gridforecast/management/commands/{import_eia_study_total_interchange,import_eia_study_bilateral_interchange,apply_eia_study_selection}.py` | Add thin CLI wrappers for annual TI/BI imports and compact approval inspection/application. |
| `prototype/data/study/review_approvals.json` | Commit compact frozen-snapshot approval manifest after explicit developer authorization of inspected digests and counts. |
| `prototype/gridforecast/tests/test_eia_study_interchange_and_selection.py`, `prototype/gridforecast/tests/test_electricity.py` | Verify TI/BI annual import/replay, workbook serial validation, `raw_row_sha256` traceability, 5-state dispositions, blocking/staleness, and batched replay. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document annual TI/BI imports, compact approval workflow, and source-to-ledger trace. |
| This ADR (`0055`), `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record developer approval, index the decision, and log measured verification and benchmarks. |
