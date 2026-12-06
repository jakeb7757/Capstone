# ADR-0062: Retire Phase 1 bounded SWPP development slice

**Status:** Approved
**Date:** 2026-12-05
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** Bounded 168-hour SWPP development-slice scope of [ADR-0016](../pr-phase0-design/0016-first-vertical-slice.md), [ADR-0026](../pr-phase1-eia-import/0026-eia-balance-csv-contract.md), [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md), [ADR-0028](../pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md), [ADR-0030](../pr-phase1-noaa-import/0030-fresh-noaa-source-acquisition.md), [ADR-0031](../pr-phase1-noaa-import/0031-noaa-psv-source-contract.md), [ADR-0033](../pr-phase1-noaa-import/0033-noaa-import-execution.md), [ADR-0035](../pr-phase1-weather-selection/0035-reviewed-weather-selection.md), [ADR-0036](../pr-phase1-weather-selection/0036-hourly-weather-proxy-lineage.md), [ADR-0037](../pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md), [ADR-0039](../pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md), [ADR-0040](../pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md), [ADR-0042](../pr-phase2-fuel-generation-import/0042-bounded-fuel-generation-import.md), [ADR-0043](../pr-phase2-fuel-generation-selection/0043-reviewed-fuel-generation-selection.md), [ADR-0045](../pr-phase2-total-interchange-import/0045-bounded-total-interchange-import.md), [ADR-0046](../pr-phase2-total-interchange-selection/0046-reviewed-total-interchange-selection.md), [ADR-0048](../pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md), and [ADR-0049](../pr-phase2-bilateral-interchange-selection/0049-reviewed-bilateral-interchange-selection.md) (retaining all historical ADR files, Phase 1 plan documents, core schema/provenance/selection/clock/unit contracts, all `30` models, and all `22` migrations intact)

**Approval recorded:** 2026-12-05. Developer replied "ADR approved", approving ADR-0062 and the PR 1 file deletion/edit plan on branch `chore/retire-phase1-slice`.

## Context

GridForecast originally built a 168-hour July 7–13, 2025 `SWPP` development slice (`prototype/data/development/`, `17` slice management commands, slice-only importers/selectors/templates, and `8` slice workflow test modules totaling `243` tests, `136` of which are full-DB-flushing `TransactionTestCase`s) as a stepping stone toward the complete 2025 three-authority study (`SWPP`, `MISO`, `ERCO`). Following final capstone grading and merge of PR #54 (`ADR-0060` and `ADR-0061`), maintaining the dual slice/study runtime adds `~43%` of the test suite (`68.7%` of all `TransactionTestCase`s) and `~47%` of management commands without serving the active study workflow or upcoming API ingestion work.

## Decision

Retire the bounded 168-hour July 7–13, 2025 `SWPP` development-slice mode so GridForecast operates exclusively on the full 2025 three-authority study pipeline:

1. **Remove slice data, CLI commands, and slice-only modules/templates:** Delete `prototype/data/development/` (`3` directories), the `17` slice build/import/review/analyze commands, `initial_selection.py`, `ingestion/eia_import.py`, `ingestion/noaa_import.py`, `reliability.py`, `templates/gridforecast/reliability.html`, and the `8` slice workflow test files (`test_slice.py`, `test_initial_selection.py`, `test_eia_import.py`, `test_eia_bilateral_import.py`, `test_noaa_import.py`, `test_reliability.py`, `test_weather_selection.py`, `test_weather_proxies.py`).
2. **Consolidate shared helpers and trim hybrid modules:** Move shared EIA series/contract constants and helpers into `ingestion/eia_study_demand.py`, move `AnalysisError` and shared evidence validation helpers into `study_reliability.py`, dispatch `AnalysisRun.clean()` directly to `validate_study_analysis_evidence()`, trim slice-only builders/readers/importers/selectors from `eia_csv.py`, `noaa_psv.py`, `weather_selection.py`, `weather_proxies.py`, `selectors.py`, and `views.py`, and retain legacy `DEVELOPMENT_PARSERS` string guards so study commands continue rejecting polluted legacy databases.
3. **Preserve database schema, study settings compatibility, and shared-helper unit tests:** Keep all `30` models and `22` migrations unchanged (`0` new migrations), keep `config/study_settings.py` and `manage.py`'s `review_demo` dispatch intact while defaulting `GRIDFORECAST_DASHBOARD_MODE = "study"` in `config/settings.py`, relocate fast shared-helper `SimpleTestCase`/`TestCase` unit tests (`display_fraction`, `quality_diagnostics`, `ranked_proposal`, `proxy_value`, `WeatherProxyDefinition` clock checks) into surviving study test modules, and repoint surviving study-test fixtures off `data/development/` to `data/study/`.

## Alternatives Considered

- **Delete only the `8` slice test files while keeping slice code intact:** Rejected because untested slice commands, views, and services drift and clutter the codebase before subsequent API ingestion changes.
- **Collapse `config/study_settings.py` into `config/settings.py` or drop `DEVELOPMENT_PARSERS` guards:** Rejected to preserve `review_demo --verify-only` compatibility on existing `db.study.sqlite3` files, `--settings=config.study_settings` CLI conventions, and fail-closed polluted-DB checks.

## Rationale

Retiring the bounded slice cleanly removes `17` obsolete commands, `601 KiB` of slice fixtures, and `243` slice tests (`136` `TransactionTestCase`s) while preserving 100% of core model, clock, selection-ledger, provenance, study-reliability, and Phase 4 modeling functionality without altering database schema or fingerprints.

## Consequences

- **Positive:** Substantially smaller management-command surface (`19` study commands) and much faster automated test execution while retaining full core and study test coverage.
- **Trade-off:** Default `config.settings` now serves the study dashboard (`GRIDFORECAST_DASHBOARD_MODE = "study"`), and the historical July 7–13, 2025 slice CLI workflow is no longer runnable at HEAD (preserved in Git history and historical ADRs/plan docs).

## Verification

- `manage.py check`, `manage.py check --settings=config.study_settings`, and `manage.py makemigrations --check --dry-run` (must report zero schema changes).
- Full surviving `manage.py test gridforecast.tests --verbosity 1` pass, recording exact test count and measured runtime.
- `manage.py review_demo --verify-only` (if `prototype/db.study.sqlite3` exists locally) and grep audit confirming zero stale imports of deleted slice modules or `data/development/`.

## Concrete Scope

| Area | Action |
|---|---|
| `prototype/data/development/` | Delete all `3` slice data directories. |
| `prototype/gridforecast/management/commands/` | Delete `17` slice build/import/review/analyze commands; update `analyze_study_reliability.py` `AnalysisError` import. |
| `prototype/gridforecast/initial_selection.py`, `ingestion/eia_import.py`, `ingestion/noaa_import.py`, `reliability.py`, `templates/gridforecast/reliability.html` | Delete after consolidating shared constants/helpers into `eia_study_demand.py` and `study_reliability.py`. |
| `eia_csv.py`, `noaa_psv.py`, `weather_selection.py`, `weather_proxies.py`, `selectors.py`, `views.py`, `config/settings.py`, `models/analysis.py`, `quality.py`, `availability.py`, `preparation.py` | Trim slice-only code, update shared imports, and set `GRIDFORECAST_DASHBOARD_MODE = "study"`. |
| `prototype/gridforecast/tests/` | Delete `8` slice workflow test files after relocating fast shared-helper unit tests to `test_study_dashboard.py` and `test_weather_study_selection_proxies.py` and repointing surviving test fixtures/imports. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Sync documentation, ADR index, and session log. |
