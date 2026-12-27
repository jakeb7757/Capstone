# ADR-0066: Window-parameterized downstream pipeline for API-ingested EIA and NOAA data

**Status:** Approved
**Date:** 2026-12-27
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md), [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md), [ADR-0007](../pr-phase0-design/0007-time-conventions.md), [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md), [ADR-0009](../pr-phase0-design/0009-quality-gates.md), [ADR-0010](../pr-phase0-design/0010-feature-availability.md), [ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md), [ADR-0014](../pr-phase0-design/0014-local-security.md), [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), [ADR-0035](../pr-phase1-weather-selection/0035-reviewed-weather-selection.md), [ADR-0036](../pr-phase1-weather-selection/0036-hourly-weather-proxy-lineage.md), [ADR-0055](../pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), [ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md), [ADR-0057](../pr-phase3-study-reliability-engine/0057-full-study-reliability-analysis-and-dashboard.md), [ADR-0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md), [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md), [ADR-0061](../pr-replace-ols-regression/0061-residual-quantile-histgbr-and-closer-lags.md), [ADR-0063](../pr-api-data-ingest/0063-api-data-ingestion.md), [ADR-0064](../pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md), and [ADR-0065](../pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md); preserves the offline frozen 2025 study packages, `review_demo`, and `db.study.sqlite3` unchanged)

**Approval recorded:** 2026-12-27. Developer replied "ADR approved", approving ADR-0066 (including its three proposed defaults: two-step review manifest selection, dedicated `prototype/config/api_settings.py` targeting `db.api.sqlite3` with `GRIDFORECAST_WINDOW_MODE = "dynamic"`, and general window-parameterized support for both 2026 and multi-year `2025->2026` splits) and its concrete implementation scope on branch `feat/api-downstream-pipeline`.

## Context

[ADR-0063](../pr-api-data-ingest/0063-api-data-ingestion.md) implemented two-stage opt-in EIA Open Data API v2 and NOAA NCEI GHCNh/HOMR HTTPS ingestion ([`eia_api.py`](../../../gridforecast/ingestion/eia_api.py), [`noaa_http.py`](../../../gridforecast/ingestion/noaa_http.py)) via `fetch_eia_api`, `import_eia_api`, `fetch_noaa_ghcnh`, and `import_noaa_api`. Both importers are strictly non-selecting (`0` `SelectionDecision` / `WeatherSelectionDecision` rows created on import) and reject `PreparationState`-tracked `db.study.sqlite3` databases. ADR-0063 intentionally deferred downstream selection, weather proxy construction, reliability analysis, Phase 4 modeling, and Django viewing for non-2025 or multi-year API windows.

An audit of all 30 existing Django models across `prototype/gridforecast/models/` confirms that **zero schema migrations are required**: every table already supports arbitrary aware UTC intervals, custom `WeatherProxyDefinition.version` strings, and custom `ModelRun` split boundaries (`start_utc`, `end_utc`, `fit_cutoff_utc`). However, five concrete service and configuration gaps currently lock the downstream pipeline to the frozen 2025 packages:

1. **EIA and NOAA selection ([`study_demand_selection.py`](../../../gridforecast/study_demand_selection.py), [`weather_selection.py`](../../../gridforecast/weather_selection.py)):** Current selection exporters and verifiers read the frozen 2025 manifests, hardcoded `PERIODS`, and fixed package membership rather than succeeded `eia930-api-v2-*` and `noaa-ghcnh-http-v1` `ImportRun`s over arbitrary UTC windows.
2. **Weather proxy construction ([`weather_proxies.py`](../../../gridforecast/weather_proxies.py)):** `build_study_weather_proxies()` hardcodes `WARMUP_START`–`TARGET_END` (2024-12-01 to 2026-01-01), frozen `study-2025-*` versions, and disk-based HOMR response identities from `noaa-2025/`.
3. **Parser and proxy-version lookups ([`study_reliability.py`](../../../gridforecast/study_reliability.py), [`availability.py`](../../../gridforecast/availability.py), [`modeling.py`](../../../gridforecast/modeling.py)):** Required parser tuples and `STUDY_PROXY_SPECS[code]["version"]` lookups currently assume the frozen 2025 bulk/PSV parsers and `study-2025-*-primary-weather-v1` definitions, and `render_model_evaluation_markdown()` formats 2025-specific headers and caveats.
4. **Filter bounds and run discovery ([`study_reliability.py`](../../../gridforecast/study_reliability.py), [`selectors.py`](../../../gridforecast/selectors.py)):** `MONTH_RE`, `VALID_MONTHS`, `STUDY_DATE_MIN`, and `STUDY_DATE_MAX` are hardcoded to calendar year 2025, and dashboard/chart/trace/model selectors assume `enforce_full_year=True` for the 2025 study window.
5. **Database and settings isolation ([`settings.py`](../../../config/settings.py), [`study_settings.py`](../../../config/study_settings.py)):** There is no dedicated settings module isolating API-ingested downstream databases and dynamic-window Django rendering from `db.study.sqlite3` and `review_demo`.

## Decision

Enable an end-to-end, window-parameterized downstream pipeline for API-ingested EIA and NOAA bundles with **zero database migrations**, **strict isolation from the frozen 2025 study**, and **preserved explicit review governance**:

### 1. Zero migrations & strict frozen-2025 isolation
- Leave all 30 Django models and migrations `0001`–`0025` untouched.
- Keep [`config/study_settings.py`](../../../config/study_settings.py) (`db.study.sqlite3`) and `review_demo` strictly offline, locked to frozen 2025 (`GRIDFORECAST_WINDOW_MODE = "study_2025"`), and bit-for-bit identical.
- Add `prototype/config/api_settings.py` targeting `prototype/db.api.sqlite3` with `GRIDFORECAST_WINDOW_MODE = "dynamic"`, inheriting all existing local security settings (`DJANGO_SECRET_KEY`, loopback `ALLOWED_HOSTS`, `DEBUG=False` default per [ADR-0014](../pr-phase0-design/0014-local-security.md)).

### 2. Explicit two-step API selection (`api_selection.py`, `review_api_selection`, `apply_api_selection`)
- Preserve explicit human revision selection ([ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md), [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), [ADR-0035](../pr-phase1-weather-selection/0035-reviewed-weather-selection.md), [ADR-0055](../pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), [ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)) with zero auto-selection during import.
- **`review_api_selection --start-utc ... --end-utc ... --output PATH [--authorities ...]`:**
  - Reject `PreparationState`-tracked (`db.study.sqlite3`) or legacy development-slice databases.
  - Inspect succeeded API `ImportRun`s (`eia930-api-v2-region`, `eia930-api-v2-fuel`, optional `eia930-api-v2-interchange`, and `noaa-ghcnh-http-v1`) covering `[start_utc, end_utc)`.
  - Apply 5-state EIA classification (`proposed_selection`, `reported_blank`, `absent_source_hour`, `rejected_candidate`, `unreviewed_or_blocked`) and reuse [`weather_selection.quality_diagnostics()`](../../../gridforecast/weather_selection.py) and `ranked_proposal()` for ADR-0008 NOAA QC/ranking.
  - Write a deterministic streaming SHA-256 approval manifest (`gridforecast-api-selection-approval-v1`).
- **`apply_api_selection --apply-approval PATH --reviewer ... --reason ...`:**
  - Re-verify live database evidence against the manifest's SHA-256 digests and scope bounds.
  - Block (fail closed without partial writes) on any `unreviewed_or_blocked` EIA keys or `blocked` NOAA station-hour slots.
  - Atomically append `SelectionDecision` and `WeatherSelectionDecision` rows inside a single transaction with exact replay idempotency.

### 3. Window-parameterized API weather proxies (`weather_proxies.py`, `build_api_weather_proxies`)
- Add `build_api_weather_proxies()` in [`weather_proxies.py`](../../../gridforecast/weather_proxies.py) and thin CLI command `build_api_weather_proxies`.
- Derive unweighted equal-weight primary-station proxies (`SWPP`/`MISO`: 3 primary / min 2; `ERCO`: 4 primary / min 3; backup stations `KAMA`/`KIND`/`KAUS` excluded per [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md)/[ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)) over any explicit `[start_utc, end_utc)` window.
- Resolve HOMR `SourceArtifact` identities directly from verified `noaa-ghcnh-http-v1` `ImportRun.configuration` rows (requiring no frozen `noaa-2025/` disk files).
- Persist `WeatherProxyDefinition` (`version = f"api-window-{auth.lower()}-primary-weather-v1"`), `WeatherProxyMembership`, `WeatherProxyRun`, `StationHour`, `AuthorityWeatherHour`, and `WeatherContributor` with full lineage and exact replay reuse.

### 4. Window-parameterized reliability & Phase 4 modeling (`study_reliability.py`, `availability.py`, `modeling.py`, `analyze_study_reliability`, `run_study_modeling`)
- Add optional `proxy_version_prefix` and `required_parsers` parameters when `enforce_full_year=False` across [`study_reliability.py`](../../../gridforecast/study_reliability.py), [`availability.py`](../../../gridforecast/availability.py), and [`modeling.py`](../../../gridforecast/modeling.py).
- Keep `enforce_full_year=True` strictly locked to frozen 2025 parsers and `study-2025-*` proxy versions so existing 2025 behavior and fingerprints remain unchanged.
- Expose `--api-mode` and explicit UTC window/split flags on `analyze_study_reliability` and `run_study_modeling`: `--start-utc`, `--end-utc`, `--fit-cutoff-utc`, `--validation-start-utc`, and `--holdout-start-utc`.
- Support both within-year (e.g., 2026) and multi-year (e.g., `2025->2026` train-to-evaluation) chronological splits, including causal [ADR-0064](../pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md)/[ADR-0065](../pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md) demand-anomaly filtering and the `target_start - 191h` warm-up spine check required for Phase 4 lags.
- Format `render_model_evaluation_markdown()` window, split, and fit-cutoff headers dynamically from `ModelRun` bounds while keeping frozen 2025 output unchanged.

### 5. Dynamic-window Django delivery (`selectors.py`, `study_reliability.py`, `study_dashboard.html`, `study_models.html`)
- Generalize `validate_filter_params()` in [`study_reliability.py`](../../../gridforecast/study_reliability.py) to accept optional `(allowed_months, date_min, date_max)` bounds, defaulting to calendar year 2025 (`VALID_MONTHS`, `STUDY_DATE_MIN`, `STUDY_DATE_MAX`).
- When `GRIDFORECAST_WINDOW_MODE == "dynamic"` (active in `config.api_settings`), discover the latest verified aligned `AnalysisRun` and `ModelRun` window across active authorities in [`selectors.py`](../../../gridforecast/selectors.py) and derive dynamic month/date filter allow-lists from that window.
- Render `/`, `/charts/*.png`, `/trace/`, and `/models/` read-only (`@require_safe`, HTTP `400` on invalid filters, HTTP `503` when unprepared/stale/corrupt) with accurate dynamic window labels and unchanged `demand_quality=clean` / `all` / `flagged` controls.

### 6. Offline pipeline orchestrator (`run_api_pipeline`)
- Add a convenience CLI command `run_api_pipeline` coordinating the offline stages in sequence:
  1. `import_eia_api`
  2. `import_noaa_api`
  3. `review_api_selection` (stops cleanly and prints the manifest path/SHA-256 if `--apply-approval` is omitted, or invokes `apply_api_selection` when an already-reviewed manifest + `--reviewer`/`--reason` are supplied)
  4. `build_api_weather_proxies`
  5. `analyze_study_reliability --api-mode`
  6. `run_study_modeling --api-mode`
- Never fetch from the network automatically, never bypass explicit human selection approval, and never target `db.study.sqlite3`.

## Alternatives Considered

- **Auto-selecting records during `import_eia_api` / `import_noaa_api`:** Rejected because it violates [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md), [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), and [ADR-0063](../pr-api-data-ingest/0063-api-data-ingestion.md) separation of source ingestion from explicit revision approval.
- **Mixing live API data into `db.study.sqlite3` / `review_demo`:** Rejected because it compromises [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), and [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md) offline frozen 2025 reproducibility.
- **Creating separate API-specific Django models and tables:** Rejected because all 30 existing models already support arbitrary UTC windows, custom `WeatherProxyDefinition.version` values, and custom `ModelRun` split boundaries without schema changes.
- **Hardcoding calendar year 2026 dates only:** Rejected because parameterizing arbitrary UTC windows natively supports both within-2026 YTD/full-year windows and multi-year `2025->2026` training-to-holdout evaluations with identical code.

## Rationale

Parameterizing the existing selection, weather proxy, reliability, Phase 4 modeling, and Django selector layers over arbitrary UTC windows completes the ADR-0063 end-to-end API workflow with zero schema migrations, complete provenance and replay idempotency, strict frozen-2025 isolation, and a single reusable code path for 2026 and future multi-year analyses.

## Consequences

- **Benefits:**
  - Unlocks full `SS -> DM -> BA -> SS` execution on any API-fetched EIA/NOAA window (including 2026 YTD/full-year and multi-year `2025->2026` evaluations).
  - Zero schema migrations (`0025` remains latest); `db.study.sqlite3` and `review_demo` remain bit-for-bit unchanged.
  - Preserves explicit review manifests, ADR-0008 weather QC, ADR-0009 quality reporting, ADR-0064/0065 demand-anomaly checks, and local security boundaries.
- **Limitations & risks:**
  - Live `fetch_eia_api` still requires a developer-supplied `EIA_API_KEY` environment variable (never required by offline tests or `review_demo`).
  - As observed in the ADR-0063 live 24-hour parity probe, EIA API v2 `interchange-data` (`facets[fromba][]=SWPP`) omitted 5 counterparties present in bulk 2025 CSVs; accordingly, `eia930-api-v2-interchange` is optional during selection review, and any API-window bilateral coverage limitations must be disclosed.
  - Phase 4 modeling requires at least 191 hours of warm-up observations immediately preceding `target_start` (`target_start - 191h`) to compute `demand_window_24h_mw` and closer-lag features without gaps.
  - Live EIA API v2 forecasts still carry unverified historical issue times and may reflect post-hoc revisions; Phase 4 results remain labeled **Retrospective under availability assumptions**.

## Verification

- **Offline automated test suite (synthetic API bundles, no live network):**
  - `test_api_selection.py`: 5-state EIA classification, ADR-0008 NOAA QC/ranking, manifest SHA-256 verification, fail-closed blocking on `unreviewed_or_blocked`/`blocked` entries, `PreparationState`/development DB rejection, atomic writes, and exact replay idempotency.
  - `test_api_proxies.py`: Window-parameterized primary-station proxy construction (`SWPP`/`MISO` 3/min-2, `ERCO` 4/min-3, backups excluded), HOMR resolution from `ImportRun.configuration`, and replay reuse.
  - `test_api_pipeline.py`: End-to-end `import_eia_api` -> `import_noaa_api` -> `review_api_selection` -> `apply_api_selection` -> `build_api_weather_proxies` -> `analyze_study_reliability --api-mode` -> `run_study_modeling --api-mode` across both a within-2026 window and a multi-year `2025->2026` chronological split (including `target_start - 191h` warm-up, ADR-0064/0065 demand-anomaly checks, and `run_api_pipeline` stop-before-apply / resume behavior).
  - `test_api_dashboard.py`: `config.api_settings` (`GRIDFORECAST_WINDOW_MODE = "dynamic"`) tests for `/`, `/charts/*.png`, `/trace/`, and `/models/` verifying dynamic month/date filter allow-lists, HTTP `400` on out-of-window/invalid filters, HTTP `503` when unprepared/stale/corrupt, and dynamic window labels.
- **Frozen-2025 regression checks:**
  - `manage.py check`, `manage.py check --settings=config.study_settings`, `manage.py check --settings=config.api_settings`, `manage.py makemigrations --check --dry-run`.
  - Full `manage.py test gridforecast.tests` confirming zero regressions across all existing 356 tests plus new API pipeline tests.
  - `manage.py review_demo --verify-only` confirming `db.study.sqlite3` remains valid and bit-for-bit untouched (if a prepared study database exists locally).

## Concrete Scope for Approval

*(No application code, configuration, or index changes are authorized until this ADR and concrete implementation scope are approved.)*

| Path | Planned Change |
|---|---|
| `prototype/config/api_settings.py` | Dedicated settings module targeting `db.api.sqlite3` with `GRIDFORECAST_WINDOW_MODE = "dynamic"`. |
| `prototype/gridforecast/api_selection.py` | Explicit two-step API selection reviewer/manifest builder and digest-verified applier (`gridforecast-api-selection-approval-v1`). |
| `prototype/gridforecast/weather_proxies.py` | Add window-parameterized `build_api_weather_proxies()` resolving HOMR artifacts from `noaa-ghcnh-http-v1` `ImportRun.configuration`. |
| `prototype/gridforecast/study_reliability.py` | Add optional `proxy_version_prefix`, `required_parsers`, and dynamic `(allowed_months, date_min, date_max)` filter bounds while keeping `enforce_full_year=True` locked to 2025. |
| `prototype/gridforecast/availability.py`, `prototype/gridforecast/modeling.py` | Add optional `proxy_version_prefix` / `required_parsers` when `enforce_full_year=False` and dynamic window/split headers in `render_model_evaluation_markdown()`. |
| `prototype/gridforecast/selectors.py`, `prototype/gridforecast/templates/gridforecast/{study_dashboard,study_models}.html` | Support `GRIDFORECAST_WINDOW_MODE = "dynamic"` run discovery, dynamic filter allow-lists, and window-accurate UI labels. |
| `prototype/gridforecast/management/commands/{review_api_selection,apply_api_selection,build_api_weather_proxies,run_api_pipeline}.py` | Thin CLI commands for two-step selection, API proxies, and offline pipeline orchestration. |
| `prototype/gridforecast/management/commands/{analyze_study_reliability,run_study_modeling}.py` | Expose `--api-mode` and explicit UTC window/split flags (`--start-utc`, `--end-utc`, `--fit-cutoff-utc`, `--validation-start-utc`, `--holdout-start-utc`). |
| `prototype/gridforecast/tests/{test_api_selection,test_api_proxies,test_api_pipeline,test_api_dashboard}.py` | Offline unit, integration, multi-year split, orchestrator, and dynamic Django view tests. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Document API downstream workflow and `config.api_settings`, index approved ADR-0066, and log implementation/verification. |

## Open Decisions for Developer Review

| Topic | Proposed Default | Alternative |
|---|---|---|
| Selection approval ergonomics | **Two-step manifest:** `review_api_selection` writes a SHA-256 manifest, then `apply_api_selection --apply-approval PATH --reviewer ... --reason ...` verifies and applies | **Single-command explicit approval:** `apply_api_selection --reviewer ... --reason ...` blocking only on conflicts/unreviewed blockers |
| Database & settings isolation | **Dedicated `prototype/config/api_settings.py`** (`db.api.sqlite3`, `GRIDFORECAST_WINDOW_MODE = "dynamic"`) | Env-var toggle on `config.settings` (`db.sqlite3`) |
| Window horizon & live 2026 run | **General window-parameterized pipeline** supporting both 2026 and multi-year `2025->2026` splits, verified offline first with optional live 2026 fetch afterward | Fixed calendar-2026-only split assumptions |
