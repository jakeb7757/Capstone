# ADR-0057: Full-study 2025 three-authority reliability persistence, filtering, charts, and source-trace dashboard

**Status:** Approved
**Date:** 2026-11-21
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends ADRs 0007, 0009, 0012, 0014, and 0037 for full-study 2025 scope; preserves Phase 1 development slice `AnalysisRun`, `reliability.py`, `selectors.py`, `views.py`, commands, and tests unchanged)

**Approval recorded:** 2026-11-21. Developer replied "Approved", approving ADR-0057 (PR #41 and PR #42 scope) and the concrete PR #41 file plan (including the scoped `AnalysisHour` addition to `test_authority_spine.py`).

## Context

Phase 2 completed in PR #40 (`e388708`) with all six EIA-930 record families, 13 NOAA GHCNh stations, three-authority primary temperature composites (`build_study_weather_proxies`), and the read-only [ADR-0009](../../pr-phase0-design/0009-quality-gates.md) quality report ([ingestion_summary.md](../../../reports/ingestion_summary.md)):

- **Target 2025 spine:** `26,280` expected authority-hours (`8,760` each across `SWPP`, `MISO`, and `ERCO`), strictly separated from `2,232` December 2024 warm-up hours (`744` per authority).
- **Disclosed quality gate failures:** `16` ADR-0009 gate failures remain explicitly retained, including `ERCO` December 2025 `D`/`DF` (`696/744 = 93.55%`), `ERCO` `FUEL_UES` (`94.86%`), `SWPP` bilateral interchange (`738`-hour December outage + `SIKE`), `MISO-SIKE` (`0.47%`), and primary weather station `KMAF` October 2025 (`621/744 = 83.47%`).
- **Baseline paired coverage:** `D+DF` pairs exist on `8,736` (`SWPP`), `8,737` (`MISO`), and `8,688` (`ERCO`) target hours; `D+DF+Weather` pairs exist on `8,722` (`SWPP`), `8,721` (`MISO`), and `8,671` (`ERCO`) target hours.

Phase 1 [ADR-0037](../pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md) implemented `AnalysisRun` for the single-authority, 168-hour `SWPP` development slice by storing all hourly evidence and results inside JSON blobs and re-scanning live evidence tables on every HTTP request (`2.02s` median local request after Phase 1 optimization). Scaling that JSON-only approach to `26,280` authority-hours across three authorities with interactive SQL filtering (`authority`, `month`/`date`, `season`, `local_hour`, `temp_regime`), cross-authority common-hour matching, server-rendered Matplotlib PNG charts, and record-to-source tracing requires explicit Phase 3 architectural, schema, semantic, and verification decisions before implementation.

## Decision

Adopt a two-PR Phase 3 architecture spanning **PR #41** (persisted three-authority reliability engine and normalized `AnalysisHour` model) and **PR #42** (filtered analyst dashboard, Matplotlib PNG charts, and `/trace/` lineage view):

### 1. Reuse `AnalysisRun` and Add Normalized Immutable `AnalysisHour` Table (Migration `0018`, PR #41)

- **Reuse `AnalysisRun` with `algorithm_version = "study-2025-paired-errors-v1"`:** Persist one immutable `AnalysisRun` per authority (`SWPP`, `MISO`, `ERCO`) over `[2025-01-01T00:00:00Z, 2026-01-01T00:00:00Z)`, excluding December 2024 warm-up hours from 2025 reliability summaries. Preserve Phase 1 `"archived-paired-errors-v1"` validation and lifecycle untouched by dispatching `validate_analysis_evidence(run)` on `run.algorithm_version`.
- **Add immutable `AnalysisHour` (`related_name="hourly_rows"`, PR #41):** Store one row per expected 2025 target authority-hour (`26,280` rows across the three runs) with `on_delete=models.PROTECT` foreign keys to `AnalysisRun`, `AuthorityHour`, nullable `DemandObservation`, nullable `PublishedForecastObservation`, nullable `SelectionDecision` for `D` and `DF`, and `AuthorityWeatherHour`. Retain:
  - Temporal dimensions: `interval_start_utc`, `utc_month` (`YYYY-MM`), `local_date`, `local_hour` (`0..23`), `local_fold` (`0|1`, preserving repeated November 2 Central DST fallback hours), and `season`.
  - Electricity & error values: nullable `actual_mw`, `forecast_mw`, `error_mw` (`forecast_mw - actual_mw`), `absolute_error_mw`, `paired` (`bool`), and `exclusion_reasons` (JSON list).
  - Weather context: nullable `temperature_numerator`, `temperature_denominator`, `weather_contributor_count`, `weather_matched` (`bool`), and `temp_regime`.
- **Database constraints and SQLite indexes:** Enforce `UniqueConstraint`s on `(run, authority_hour)` and `(run, interval_start_utc)`, `CheckConstraint`s for valid `local_hour` (`0..23`), `local_fold` (`0|1`), `season`, `temp_regime`, strict `paired` numeric/null shapes, strict `weather_matched` numeric/null shapes, and `weather_matched => paired`. Add five composite indexes on `(run, utc_month)`, `(run, season)`, `(run, local_hour)`, `(run, temp_regime)`, and `(run, paired, absolute_error_mw)`.
- **Compact digest-bound `AnalysisRun.input_evidence` (`gridforecast-study-reliability-input-v1`):** Store streaming SHA-256 digests (`electricity_evidence_sha256`, `weather_hours_sha256`), `weather` proxy run identity, `imports` provenance summary, and immutable-table `live_watermarks` (`count` and `max_id` per D/DF candidate, quality-issue, and selection-decision table plus primary-station `WeatherSelectionDecision` rows).
- **Compact `AnalysisRun.results` (`gridforecast-study-reliability-result-v1`):** Store `hourly_rows_sha256`, exact integer sufficient statistics and exact rational fractions (`summarize_pairs`: MAE, signed bias `DF - D`, WAPE returning `None` with `zero_actual_denominator` / `no_eligible_pairs` — zero binary floating-point values in persisted JSON per [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md)), pre-aggregated breakdowns by `utc_month`, `season`, `local_hour`, and `temp_regime`, evaluated ADR-0009 core/weather/primary-station gates (explicitly flagging `ERCO` December `D`/`DF` `93.55%` and `KMAF` October `83.47%`), and explicit retrospective/proxy/vintage caveats.

### 2. Calendar, Season, and Observed-Temperature Regime Policies (PR #41 & PR #42)

- **UTC months and date boundaries:** `utc_month` (`2025-01` through `2025-12`) and `date_from`/`date_to` UTC date range (`2025-01-01` through `2025-12-31` inclusive) align 1-to-1 with ADR-0009 monthly gates and cross-authority UTC hours.
- **Meteorological calendar seasons:** `season` derives deterministically from `utc_month`:
  - `winter`: `2025-01`, `2025-02`, `2025-12` (explicitly labeled non-contiguous within calendar year 2025),
  - `spring`: `2025-03`, `2025-04`, `2025-05`,
  - `summer`: `2025-06`, `2025-07`, `2025-08`,
  - `fall`: `2025-09`, `2025-10`, `2025-11`.
- **Operating clocks:** `local_date`, `local_hour`, and `local_fold` follow [ADR-0007](../pr-phase0-design/0007-time-conventions.md) (`America/Chicago` with DST for `SWPP` and `ERCO`; fixed `UTC-05:00` for `MISO`).
- **Observed temperature regimes (`temp_regime`):** Classify exact rational `Fraction(temperature_numerator, temperature_denominator)` anchored at `0°C` and [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md)'s `18°C` balance point without floats:
  - `freezing`: `T < 0°C`
  - `cool`: `0°C <= T < 10°C`
  - `mild`: `10°C <= T < 18°C`
  - `warm`: `18°C <= T < 28°C`
  - `hot`: `T >= 28°C`
  - `missing`: `temperature_numerator is None` (explicitly retained so missing weather never hides or excludes an eligible `D+DF` pair).
  Display labels clarify that regimes reflect retrospective observed regional airport proxy temperatures, not BA-wide exposure or historical weather forecasts.

### 3. Exact Eligibility, Cross-Authority Common-Hour Matching, and Fast Verified Reads (PR #41)

- **Eligibility and database guard:** Apply exact [ADR-0037](../pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md) `D`/`DF` latest-decision selection, raw-payload agreement, non-`conflict` quality-issue scoping, and missing-weather non-exclusion across all `26,280` hours. Refuse databases containing Phase 1 `DEVELOPMENT_PARSERS` runs (`development_database`).
- **Available vs. matched cross-authority samples:** Separate **per-authority available samples** (`paired` and `weather_matched` rows satisfying active filters) from **explicitly matched cross-authority common hours** (exact canonical UTC `interval_start_utc` intersection across all compared authorities — `SWPP`, `MISO`, and `ERCO` — where every authority satisfies the active filters and `paired` eligibility, with a matched weather subset where all three are `weather_matched`). Report exact `dropped_by_common_matching` counts and explicitly disclose Central CST vs. fixed `UTC-05:00` winter offset effects when `local_hour` or `temp_regime` filters narrow or empty the simultaneous UTC intersection.
- **Explicit preparation vs. fast verified reads:**
  - `analyze_study_reliability` (`build_study_reliability`): runs full streaming verification across `26,280` hours, atomically `bulk_create`s `AnalysisHour` rows (`batch_size=5000`), enforces exact bit-for-bit reuse on matching inputs, and enforces the `changed_during_build` rollback guard.
  - `current_study_reliability_runs(*, verify_live_inputs=False)`: default HTTP read mode verifies all three `AnalysisRun` digests, configuration equality, latest `WeatherProxyRun` identity, `AnalysisHour` count/sum reconciliation, and append-only `live_watermarks` `(count, max_id)` in milliseconds without recalculating metrics or writing to SQLite. `verify_live_inputs=True` executes full streaming re-hashing for preparation, tests, and `review_demo` startup. Missing, stale, corrupt, or historical mismatched runs never fall back silently (HTTP `503`).

### 4. Server-Rendered Filtered Dashboard, Matplotlib PNG Charts, and `/trace/` View (PR #42)

- **Settings-switched root route (`GRIDFORECAST_DASHBOARD_MODE`):** Default `"slice"` in `config/settings.py` preserves every existing Phase 1 `test_slice.py` test unchanged; `"study"` in `config/study_settings.py` (and Phase 5 `review_demo` startup) enables the full-study three-authority dashboard on `/`.
- **Validated GET filters on `/` (`study_dashboard.html`):** Support strictly allow-listed query parameters (`authority`, `month`, `date_from`, `date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode` in `available|common`); invalid inputs return HTTP `400` with escaped error feedback rather than silent coercion.
- **Dashboard contents:** Render side-by-side available vs. cross-authority common-hour KPI cards (MAE, signed bias `DF - D`, WAPE with `Unavailable` on zero denominator, exact counts and exclusions), breakdowns, top-25 absolute-error hours linking to `/trace/`, and ADR-0009 failed quality gates (`ERCO` Dec `D`/`DF` `93.55%`, `KMAF` Oct `83.47%`, and disclosure of all `16` full-study failed gates in [ingestion_summary.md](../../../reports/ingestion_summary.md)) plus retrospective/proxy/vintage caveats directly beside results.
- **Server-rendered Matplotlib PNG charts:** Expose `@require_safe` endpoints (`/charts/monthly_error.png`, `/charts/diurnal_profile.png`, `/charts/temp_regime.png`) using the non-interactive `Agg` backend with explicit `plt.close(fig)`, identical validated GET filters, and zero third-party JavaScript libraries.
- **Single-hour source trace (`/trace/<authority>/<utc_hour>/` and `/trace/` lookup):** Render complete record-to-source lineage for any selected hour: selected `D`/`DF` candidates, `SelectionDecision` snapshots, `SourceRecord` original locators/payloads, `ImportRun`/`SourceArtifact`/`SourceRetrieval`, `AuthorityWeatherHour` exact fraction, every `WeatherContributor` (`StationHour`, `WeatherObservation`, `WeatherSelectionDecision`, NOAA `SourceRecord`), and active quality issues. All views use `@require_safe`, zero DB writes, and Django HTML autoescaping ([ADR-0014](../pr-phase0-design/0014-local-security.md)).

## Alternatives Considered

- **Store all `26,280` hourly dicts inside `AnalysisRun.results` JSON:** Rejected because JSON arrays cannot be SQL-indexed for interactive filtering, sorting top errors, or cross-authority UTC intersections and bloat SQLite and memory.
- **Create a separate `StudyAnalysisRun` model duplicating `AnalysisRun`:** Rejected because `AnalysisRun` already models immutable run identity, `WeatherProxyRun` protection, and digest checks and cleanly supports `algorithm_version` dispatch.
- **Re-scan `52,560+` electricity decisions and `123,552` weather decisions on every HTTP GET:** Rejected because interactive filter clicks and chart loads would wait multiple seconds; immutable-table `(count, max_id)` live watermarks plus `WeatherProxyRun` checks detect new DB additions immediately while keeping HTTP requests sub-second.
- **Use a JavaScript charting library (e.g., Chart.js/Plotly) or render all `26,280` rows in one HTML table:** Rejected under `AGENTS.md` and [PR_PLAN.md](../../PR_PLAN.md) Django simplicity and minimum-complete-scope rules.
- **Match cross-authority hours on naive local hour instead of UTC `interval_start_utc`:** Rejected under [ADR-0007](../pr-phase0-design/0007-time-conventions.md) because `SWPP`/`ERCO` Central DST (`UTC-06`/`UTC-05`) and `MISO` fixed `UTC-05:00` differ in winter and collapse fall-back hours.

## Rationale

Normalizing hourly reliability rows into `AnalysisHour` while retaining digest-bound run metadata in `AnalysisRun` preserves exact integer/rational provenance without inflating JSON blobs or sacrificing SQLite query speed. Fixed `0°C` and `18°C` temperature regime bounds keep retrospective diagnostics consistent with ADR-0004's heating/cooling threshold, while separate available vs. UTC-matched common-hour summaries and visible ADR-0009 failed gates prevent misleading cross-authority comparisons.

## Consequences

- Full-study `analyze_study_reliability` build duration, SQLite storage growth for `26,280` `AnalysisHour` rows and 5 indexes, peak RSS, and HTTP selector latency remain **unbenchmarked estimates until measured on disposable SQLite** during PR #41 and PR #42 verification.
- Preserves Phase 1 `AnalysisRun`, `reliability.py` (`archived-paired-errors-v1`), `selectors.py`, `views.py`, `reliability.html`, and all existing tests unchanged.
- Live watermark checks assume `SelectionDecision`, `QualityIssue`, and observation candidate tables remain append-only under supported services; full streaming verification (`verify_live_inputs=True`) remains available for preparation, automated tests, and `review_demo` startup.

## Verification

- **PR #41:** Run `manage.py check`, `check --settings=config.study_settings`, `makemigrations --check --dry-run`, migration SQL/plan inspection, and automated tests (`test_study_reliability.py` + `test_authority_spine.py` + `test_reliability.py` + `test_slice.py`) covering exact MAE/bias/WAPE arithmetic, empty-sample and zero-denominator `None` rules, Central DST `local_fold` and `MISO` fixed `UTC-05:00`, all six `temp_regime` boundaries (`-0.1`, `0.0`, `9.9`, `10.0`, `17.9`, `18.0`, `27.9`, `28.0`, `None`), available vs. cross-authority UTC common-hour intersections, immutable `AnalysisHour` protection, replay idempotency, staleness/corruption detection, and authentic study verification. Measure cold/warm `analyze_study_reliability` runtime, DB size, RSS, `PRAGMA integrity_check`, and `PRAGMA foreign_key_check` on a disposable EIA+NOAA study SQLite copy.
- **PR #42:** Run automated tests (`test_study_dashboard.py` + `test_slice.py`) verifying HTTP `200`/`400`/`503`/`405` responses, zero DB writes during GET/HEAD, allow-listed GET filter combinations, matched vs. available totals, valid non-empty PNG chart bytes (`\x89PNG\r\n\x1a\n`), `/trace/` source-to-record lineage and HTML escaping, plus manual study dashboard verification and **Comprehension Check #1** logged in `AI_LOG.md`.

## Concrete Scope for Approval

### PR #41 (`feat/phase3-study-reliability-engine`)

| Path | Expected change |
|---|---|
| `prototype/gridforecast/models/analysis.py`, `prototype/gridforecast/models/__init__.py`, `prototype/gridforecast/migrations/0018_analysis_hour.py` | Add immutable `AnalysisHour` model, database uniqueness/check constraints, composite SQLite indexes, and schema migration `0018`; export `AnalysisHour` in `models/__init__.py`. |
| `prototype/gridforecast/reliability.py` | Dispatch `validate_analysis_evidence(run)` on `run.algorithm_version`, keeping `"archived-paired-errors-v1"` Phase 1 behavior untouched. |
| `prototype/gridforecast/study_reliability.py` | Implement full-study 3-authority reliability preparation (`build_study_reliability`), streaming digests, `AnalysisHour` bulk persistence, fast watermark + full streaming verification (`current_study_reliability_runs`), validated filter specification, and SQLite available vs. cross-authority common-hour exact summaries. |
| `prototype/gridforecast/management/commands/analyze_study_reliability.py` | Thin CLI command to prepare or verify reuse of full-study 3-authority `AnalysisRun` and `AnalysisHour` results. |
| `prototype/gridforecast/tests/test_authority_spine.py` | Scoped model-discovery test update adding `AnalysisHour` to the 26 declared models. |
| `prototype/gridforecast/tests/test_study_reliability.py` | Synthetic + authentic unit and lifecycle tests for metrics, DST folds, `temp_regime`, common-hour masks, immutability, replay, staleness, corruption, and dev-DB guard. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/PR_PLAN.md`, `prototype/docs/decisions/README.md`, `prototype/docs/decisions/pr-phase3-study-reliability-engine/0057-*.md`, `AI_LOG.md` | Record ADR-0057 approval/index, document `analyze_study_reliability` & `AnalysisHour`, update PR status, and log measured disposable benchmark & verification. |

### PR #42 (`feat/phase3-analyst-dashboard`)

| Path | Expected change |
|---|---|
| `prototype/config/settings.py`, `prototype/config/study_settings.py`, `prototype/config/urls.py` | Add `GRIDFORECAST_DASHBOARD_MODE` (`"slice"` default / `"study"` in `study_settings.py`) and register `/charts/<slug>.png` and `/trace/` routes. |
| `prototype/gridforecast/selectors.py` | Add read-only `study_dashboard_page()` and `hour_trace_page()` selectors while preserving Phase 1 `reliability_page()` unchanged. |
| `prototype/gridforecast/charts.py` | Server-rendered Matplotlib `Agg` PNG chart builders (monthly/seasonal MAE & bias, diurnal `local_hour` profile, observed `temp_regime` profile). |
| `prototype/gridforecast/views.py` | Mode-aware `/`, chart PNG, and `/trace/` views using `@require_safe` and strict filter validation (`400` on invalid params, `503` when unbuilt/stale/corrupt). |
| `prototype/gridforecast/templates/gridforecast/study_dashboard.html`, `prototype/gridforecast/templates/gridforecast/hour_trace.html` | Server-rendered filtered analyst dashboard, failed ADR-0009 gates & caveats beside results, top-error links, and single-hour source trace UI. |
| `prototype/gridforecast/tests/test_study_dashboard.py` | HTTP, filter validation, matched vs. available, PNG output, `/trace/` lineage, escaping, and read-only view tests (alongside `test_slice.py` regression). |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/PR_PLAN.md`, `AI_LOG.md` | Sync analyst dashboard docs, Phase 3 completion status, and Comprehension Check #1 evidence. |

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [PR roadmap](../../PR_PLAN.md), [AGENTS.md](../../../../AGENTS.md), and [AI_LOG.md](../../../../AI_LOG.md).
