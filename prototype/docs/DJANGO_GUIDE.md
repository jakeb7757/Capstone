# GridForecast Django guide

Use this guide to trace the completed GridForecast Django codebase and locate changes during the capstone debrief. Shell examples assume `prototype/`, an active Python 3.12 virtual environment, and `DJANGO_SECRET_KEY` configured as documented in [the prototype README](../README.md).

The prototype operates on the full 2025 three-authority study workflow in one Django app (`gridforecast`) after [ADR-0062](decisions/pr-retire-phase1-slice/0062-retire-phase1-development-slice.md) retired the earlier Phase 1 development-slice mode:

- **Full-study mode (`config.study_settings` → `db.study.sqlite3`):** All 2025 inputs (`SWPP`, `MISO`, `ERCO`, plus December 2024 warm-up), ADR-0009 quality audit, three-authority reliability dashboard (`/`), Matplotlib charts (`/charts/*.png`), single-hour source lineage (`/trace/`), Phase 4 OLS, Ridge, Huber, Quantile ΔD & HistGBR ΔD vs. 168h seasonal-naive evaluation (`/models/`), and `python manage.py review_demo`. (`config.settings` points to `db.sqlite3` and also sets `GRIDFORECAST_DASHBOARD_MODE = "study"`.)

See [the ADR index](decisions/README.md) for governing architectural decisions and [AI_LOG.md](../../AI_LOG.md) for implementation and verification history.

## 1. Project structure

Paths below are relative to `prototype/`. The `config` package holds project-wide settings and URL routing; `gridforecast` holds all domain models, ingestion, analysis, modeling, commands, templates, and tests.

| Location | What to look for |
|---|---|
| [manage.py](../manage.py) | CLI entry point; `default_settings_module()` defaults `review_demo` to `config.study_settings` when no `--settings` flag is given and leaves all other commands on `config.settings`. |
| [config/settings.py](../config/settings.py), [study_settings.py](../config/study_settings.py), [api_settings.py](../config/api_settings.py) | Installed apps, SQLite path (`db.sqlite3`, `db.study.sqlite3`, or `db.api.sqlite3`), `GRIDFORECAST_DASHBOARD_MODE = "study"`, `GRIDFORECAST_WINDOW_MODE` (`"study_2025"` vs. `"dynamic"`), middleware, and template settings. |
| [config/urls.py](../config/urls.py) | Maps `/` (`reliability-results`), `/charts/<slug:chart_name>.png` (`reliability-chart`), `/trace/` (`hour-trace-lookup`), `/trace/<str:authority>/<str:utc_hour>/` (`hour-trace-detail`), and `/models/` (`study-models`). |
| [config/wsgi.py](../config/wsgi.py), [config/asgi.py](../config/asgi.py) | Standard WSGI/ASGI application entry points. |
| [gridforecast/apps.py](../gridforecast/apps.py) | Declares `GridforecastConfig` (`name = "gridforecast"`). |
| [gridforecast/models/](../gridforecast/models/) | All `30` domain models, re-exported through [models/__init__.py](../gridforecast/models/__init__.py) for Django discovery. |
| [gridforecast/migrations/](../gridforecast/migrations/) | Versioned schema migrations `0001_initial` through `0025_availability_check_demand_quality`. |
| [gridforecast/ingestion/](../gridforecast/ingestion/) | Frozen package builders/verifiers, EIA CSV/workbook & NOAA PSV readers, opt-in EIA API v2 / NOAA HTTP fetch-to-cache and offline importers (`http_client.py`, `eia_api.py`, `noaa_http.py`), provenance identity hashing, whole-MW and tenths-Celsius parsers, and importers. |
| [gridforecast/selection.py](../gridforecast/selection.py), [study_demand_selection.py](../gridforecast/study_demand_selection.py), [api_selection.py](../gridforecast/api_selection.py) | Explicit revision-selection ledger (`evidence_snapshot`, `record_decision`, `current_selection`), streaming 5-state EIA study selection, and two-step SHA-256 manifest review/apply for API-ingested windows ([ADR-0066](decisions/pr-api-downstream-pipeline/0066-api-downstream-pipeline.md)). |
| [gridforecast/weather_selection.py](../gridforecast/weather_selection.py), [weather_proxies.py](../gridforecast/weather_proxies.py) | Weather QC diagnostics, station-hour selection ledger, streaming NOAA study selection, versioned proxy definitions, and exact rational Celsius proxy graphs. |
| [gridforecast/quality.py](../gridforecast/quality.py) | Read-only ADR-0009 annual/monthly coverage gates, `>24h` contiguous gap inventory, `D - (NG - TI)` accounting residuals, partial fuel/bilateral sums, and backup-station sensitivity. |
| [gridforecast/demand_quality.py](../gridforecast/demand_quality.py) | Pure deterministic reported-demand stale-run (`>=6h`) and exact `Fraction` Tukey `3*IQR` (`compute_tukey_fence()`) / `D<=0` outlier detector plus causal `check_causal_demand_hour()` ([ADR-0064](decisions/pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md), [ADR-0065](decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md)). |
| [gridforecast/study_reliability.py](../gridforecast/study_reliability.py) | Full-study `AnalysisRun` + `AnalysisHour` persistence, evidence validation helpers, watermarked fast verification, and available vs. UTC common-hour SQL filtering. |
| [gridforecast/availability.py](../gridforecast/availability.py), [modeling.py](../gridforecast/modeling.py) | Phase 4 constituent-level 48h grid / 24h weather availability ledger (including closer `D(t-96h)` / `WeatherProxy(t-72h)` checks and causal `demand_quality_eligible` filtering), preceding-local-day noon origins, `17`-feature (`OLS`), `15`-feature (`Ridge`, `HuberRegressor`, omitting `annual_sin`/`annual_cos`), and `18`-feature (`Quantile ΔD`, `HistGBR ΔD` predicting weekly residual `ΔD_t = D_t - D_{t-168}`) extraction, Aug 31 `17:00Z` single-fit comparators, 168h seasonal-naive baseline, peak metrics, raw-evaluation sensitivity, and conditional monthly gates. |
| [gridforecast/preparation.py](../gridforecast/preparation.py) | Phase 5 `review_demo` orchestration: 12-stage cold build, `<1s` warm fingerprint verification, `--prepare-new-run` recovery, and fail-closed invalid-state stops. |
| [gridforecast/charts.py](../gridforecast/charts.py) | Server-rendered Matplotlib `Agg` PNG chart builders (`monthly_error`, `diurnal_profile`, `temp_regime`) with zero client-side JS libraries. |
| [gridforecast/selectors.py](../gridforecast/selectors.py), [views.py](../gridforecast/views.py) | Read-only `@require_safe` views and selector functions enforcing strict `400`/`404`/`503` behavior. |
| [gridforecast/templates/gridforecast/](../gridforecast/templates/gridforecast/) | Server-rendered HTML templates: `base_study.html`, `study_dashboard.html`, `hour_trace.html`, and `study_models.html`. |
| [gridforecast/management/commands/](../gridforecast/management/commands/) | Custom `BaseCommand` CLI wrappers delegating to service modules (`19` study commands + `8` opt-in API fetch/import/downstream commands). |
| [gridforecast/tests/](../gridforecast/tests/) | Automated unit, integration, HTTP, API-pipeline, and `review_demo` tests (`368` tests total across `30` modules). |
| [reports/](../reports/), [data/](../data/) | Committed study reports (`ingestion_summary.md`, `model_evaluation.md`), frozen `eia-2025` / `noaa-2025` packages, and `review_approvals.json`. |

Both `db.study.sqlite3` and `db.sqlite3` are generated locally and gitignored. Views and templates never import sources, approve observations, or fit models.

## 2. Application startup

`python manage.py <command>` enters `main()` in [manage.py](../manage.py). `default_settings_module(sys.argv)` inspects the arguments: if neither `--settings` nor `DJANGO_SETTINGS_MODULE` is set and the subcommand is `review_demo`, it chooses `config.study_settings` (`db.study.sqlite3`); otherwise it defaults to `config.settings` (`db.sqlite3`). Both configurations set `GRIDFORECAST_DASHBOARD_MODE = "study"`.

Django then loads settings, registers `gridforecast.apps.GridforecastConfig`, and discovers all `30` model classes via [gridforecast/models/__init__.py](../gridforecast/models/__init__.py) using `BigAutoField` primary keys. Model registration alone creates no tables or data. Key runtime settings:

- `BASE_DIR` points to `prototype/`; `DATABASES["default"]["NAME"]` is `BASE_DIR / "db.sqlite3"` (overridden to `BASE_DIR / "db.study.sqlite3"` in `study_settings.py`).
- `DJANGO_SECRET_KEY` must be a nonblank environment variable (`.env.example` is documentation only; no `.env` loader is installed).
- `DJANGO_DEBUG` enables diagnostic error pages only when strictly equal to `"1"`; `ALLOWED_HOSTS` is restricted to `["127.0.0.1", "localhost"]`.
- `USE_TZ = True` and `TIME_ZONE = "UTC"` enforce aware UTC datetimes; EIA hour-ending labels are converted explicitly by ingestion parsers.

`runserver 127.0.0.1:8000` only starts the local HTTP server. `review_demo` handles cold preparation or `<1s` warm fingerprint verification before calling `runserver`.

## 3. Models and database

Each Django model maps to a `gridforecast_*` SQLite table; foreign keys use `on_delete=models.PROTECT` so referenced source, authority, or run parents cannot be silently deleted. All `30` models across the 10 modules are:

| Module | Models | Purpose |
|---|---|---|
| [authorities.py](../gridforecast/models/authorities.py) | `Authority`, `AuthorityHour` | Authority identity/operating clock (`America/Chicago` vs. fixed `UTC-05`) and expected UTC interval-start spine. |
| [provenance.py](../gridforecast/models/provenance.py) | `SourceArtifact`, `SourceRetrieval`, `ImportRun`, `SourceRecord` | Byte-level file SHA-256 identity, acquisition URL/time, logical parser run/config digest, and raw row payload/locator. |
| [electricity.py](../gridforecast/models/electricity.py) | `SeriesDefinition`, `DemandObservation`, `PublishedForecastObservation`, `AggregateGenerationObservation`, `FuelGenerationObservation`, `TotalInterchangeObservation`, `BilateralInterchangeObservation` | Declared series (`D`, `DF`, `NG`, `FUEL_*`, `TI`, `BI`) and signed whole-MW source-linked candidate observations across all six EIA record families. |
| [revisions.py](../gridforecast/models/revisions.py) | `QualityIssue`, `SelectionDecision` | Retained missing/invalid/conflict diagnostics and append-only explicit selection events pointing to the chosen candidate. |
| [weather.py](../gridforecast/models/weather.py) | `WeatherStation`, `WeatherObservation` | GHCNh station metadata and source-linked temperature report candidates (`temperature_tenths_c`). |
| [weather_review.py](../gridforecast/models/weather_review.py) | `WeatherSelectionDecision` | Immutable per-station/hour reviewed quality decisions (selected candidate, excluded, or unresolved). |
| [weather_proxies.py](../gridforecast/models/weather_proxies.py) | `WeatherProxyDefinition`, `WeatherProxyMembership`, `WeatherProxyRun`, `StationHour`, `AuthorityWeatherHour`, `WeatherContributor` | Versioned airport mappings/weights, proxy run snapshots, station-hour slots, exact rational Celsius proxies, and contributor links. |
| [analysis.py](../gridforecast/models/analysis.py) | `AnalysisRun`, `AnalysisHour` | Persisted reliability run metadata/manifests and normalized indexed 2025 hourly error/clock/temperature rows. |
| [modeling.py](../gridforecast/models/modeling.py) | `ModelRun`, `AvailabilityCheck`, `Prediction` | Phase 4 modeling metadata, constituent-level 48h/24h availability ledger rows, and out-of-sample OLS, Ridge, Huber, Quantile ΔD & HistGBR ΔD vs. 168h seasonal-naive predictions. |
| [preparation.py](../gridforecast/models/preparation.py) | `PreparationState` | Immutable-once-completed `review_demo` ledger storing schema/snapshot/config/fingerprint SHA-256 digests and table `(count, max_id)` watermarks. |

All observation keys use canonical UTC interval starts. SWPP and ERCO distinguish fall-back local hours via `America/Chicago`, while MISO uses fixed `UTC-05` ([test_authority_spine.py](../gridforecast/tests/test_authority_spine.py)).

### Validation versus database constraints

`instance.full_clean()` runs field validators, `clean()`, uniqueness checks, and declared check constraints (for example, whole-hour UTC starts and raw/numeric agreement). `save()`, `bulk_create()`, and queryset `update()` skip `full_clean()`, leaving SQLite unique keys, foreign keys, and `CheckConstraint`s as the database safety net ([test_electricity.py](../gridforecast/tests/test_electricity.py)). Supported services validate before writing.

### Migrations

Migrations `0001_initial` through `0025_availability_check_demand_quality` manage schema only and seed zero domain rows:

- `0001`–`0003`: Authority/hour spine, provenance, `D`/`DF` candidates, `QualityIssue`, `SelectionDecision`.
- `0004`–`0007`: Weather stations/reports, `temperature_tenths_c`, weather review ledger, and proxy graph tables.
- `0008`: Slice/study `AnalysisRun` table.
- `0009`–`0017`: Aggregate generation, 16 fuel series, total/bilateral interchange, matching `SelectionDecision` pointers, and `0017_weather_proxy_erco_constraints` (4-primary ERCO proxy bounds).
- `0018`–`0025`: Indexed `AnalysisHour` (`0018_analysis_hour`), Phase 4 `ModelRun`/`AvailabilityCheck`/`Prediction` (`0019_modeling`), Phase 5 `PreparationState` (`0020_preparation_state`), 4-comparator `Prediction.comparator` choices/constraint (`0021_modeling_ridge_huber_comparators`), 6-comparator residual/closer-lag choices/constraint (`0022_modeling_residual_and_closer_lag_comparators`), `"value"` `source_value_field` choices/constraints for EIA API v2 (`0023_eia_api_source_value_fields`), `AnalysisHour` demand-anomaly flags (`0024_analysis_hour_demand_quality_flags`), and `AvailabilityCheck.demand_quality_eligible` (`0025_availability_check_demand_quality`).

Use `makemigrations` after model edits, `sqlmigrate gridforecast <num>` to inspect DDL, `migrate --noinput` to apply, and `showmigrations gridforecast` to inspect state.

### Weather report candidates (W1)

`WeatherStation.ghcnh_id` is unique. `WeatherObservation` stores a station FK, a one-to-one `source_record`, `observed_at_utc` (exact minute preserved: `00:53Z` stays `00:53Z`), and report/source identifiers. `parse_temperature_tenths()` in [temperature.py](../gridforecast/ingestion/temperature.py) encodes exact tenths Celsius as a signed integer (`27.8` → `278`, `0.0` → `0`, invalid/excess-precision → `None`) without float conversion or rounding, leaving raw text and QC flags unchanged on `SourceRecord`. Model validation verifies `STATION`, UTC components, and numeric agreement ([test_weather.py](../gridforecast/tests/test_weather.py), [test_temperature.py](../gridforecast/tests/test_temperature.py)). The full-study [noaa-2025](../data/study/noaa-2025/README.md) cohort covers 13 stations (`10` primary + `3` backup, `184,807` rows across Dec 2024 warm-up and 2025).

## 4. ORM queries and explicit selection

Django querysets compile lazily to SQL. Run this read-only check in `python manage.py shell --settings=config.study_settings`:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour

hours = AuthorityHour.objects.filter(
    authority__code="SWPP",
    interval_start_utc__gte=datetime(2025, 1, 1, tzinfo=UTC),
    interval_start_utc__lt=datetime(2025, 1, 2, tzinfo=UTC),
).order_by("interval_start_utc")
print(hours.count())  # 24 expected UTC hours (does not imply demand coverage)
```

Observation tables hold **candidates**, not approved values. [selection.py](../gridforecast/selection.py) separates ingestion from review via `evidence_snapshot()`, `record_decision()`, and `current_selection()`, which reads the highest `sequence` for a `(series, authority_hour)` and returns `(candidate_or_none, reason)` (`"no_decision"`, `"stale_evidence"`, etc.). Any newly added candidate or `QualityIssue` invalidates prior decisions until re-reviewed, and pairing `D`/`DF` only after selection prevents join multiplication ([ADR-0024](decisions/pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), [test_selection.py](../gridforecast/tests/test_selection.py)).

## 5. Management commands

Each `Command(BaseCommand)` in `gridforecast/management/commands/` parses arguments and delegates to a service module; operational invocation examples live in [the prototype README](../README.md).

### Full-study commands (`config.study_settings` / `db.study.sqlite3`)

| Command | Service delegation and role |
|---|---|
| `review_demo` | Calls `prepare_or_verify_study()` ([preparation.py](../gridforecast/preparation.py)) to run cold 12-stage prep or `<1s` warm fingerprint check, then calls `runserver`. |
| `build_eia_study`, `verify_eia_study` | `build_eia_study()` / `verify_eia_study()` ([eia_study.py](../gridforecast/ingestion/eia_study.py)) rebuild or offline-verify `data/study/eia-2025/`. |
| `import_eia_study_demand`, `import_eia_study_generation`, `import_eia_study_fuel_generation`, `import_eia_study_total_interchange`, `import_eia_study_bilateral_interchange` | `import_study_*()` ([eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py)) load/verify all 6 EIA record families across 2025 + Dec 2024 warm-up (`28,512` `AuthorityHour` rows). |
| `apply_eia_study_selection` | `inspect_study_selection()`, `export_study_selection_summary()`, or `apply_study_selection_approval()` ([study_demand_selection.py](../gridforecast/study_demand_selection.py)) applies compact 5-state approvals across all 5 EIA cohorts (`review_approvals.json`). |
| `review_eia_study_demand_selection`, `review_eia_study_generation_selection` | Standalone full-report export/apply commands for `D`/`DF` and `NG` ([study_demand_selection.py](../gridforecast/study_demand_selection.py)). |
| `build_noaa_study`, `verify_noaa_study` | `build_noaa_study()` / `verify_noaa_study()` ([noaa_study.py](../gridforecast/ingestion/noaa_study.py)) rebuild or offline-verify `data/study/noaa-2025/`. |
| `import_noaa_study` | `import_noaa_study()` ([noaa_study_import.py](../gridforecast/ingestion/noaa_study_import.py)) batch-loads 26 station-year `ImportRun`s with 13-field `raw_payload` + `raw_sha256`. |
| `apply_noaa_study_selection` | `inspect_noaa_study_selection()` / `apply_noaa_study_selection_approval()` ([weather_selection.py](../gridforecast/weather_selection.py)) applies `123,552` `"noaa_weather"` decisions bound to streaming digest. |
| `build_study_weather_proxies` | `build_study_weather_proxies()` ([weather_proxies.py](../gridforecast/weather_proxies.py)) builds/verifies SWPP, MISO, and ERCO hourly proxies (excluding backups). |
| `generate_study_quality_report` | `evaluate_study_quality()` + `render_ingestion_summary_markdown()` ([quality.py](../gridforecast/quality.py)) writes read-only ADR-0009 audit to [reports/ingestion_summary.md](../reports/ingestion_summary.md). |
| `analyze_study_reliability` | `build_study_reliability()` / `current_study_reliability_runs()` ([study_reliability.py](../gridforecast/study_reliability.py)) persists/verifies `AnalysisRun` + `26,280` `AnalysisHour` rows. |
| `run_study_modeling` | `build_study_modeling()`, `current_study_modeling_runs()`, `render_model_evaluation_markdown()` ([modeling.py](../gridforecast/modeling.py)) persists/verifies Phase 4 runs and writes [reports/model_evaluation.md](../reports/model_evaluation.md). |
| `fetch_eia_api`, `import_eia_api` | Opt-in EIA API v2 fetch-to-cache (`EIA_API_KEY`) and deterministic offline non-selecting import ([eia_api.py](../gridforecast/ingestion/eia_api.py)). |
| `fetch_noaa_ghcnh`, `import_noaa_api` | Opt-in NOAA NCEI GHCNh/HOMR HTTPS fetch-to-cache and deterministic offline non-selecting import ([noaa_http.py](../gridforecast/ingestion/noaa_http.py)). |
| `review_api_selection`, `apply_api_selection`, `build_api_weather_proxies`, `run_api_pipeline` | Two-step API selection manifest review/apply ([api_selection.py](../gridforecast/api_selection.py)), window-parameterized API weather proxies ([weather_proxies.py](../gridforecast/weather_proxies.py)), and offline end-to-end API pipeline orchestrator ([ADR-0066](decisions/pr-api-downstream-pipeline/0066-api-downstream-pipeline.md)); `analyze_study_reliability` and `run_study_modeling` accept `--api-mode` for arbitrary UTC windows/splits. |

### Ingestion, provenance, and idempotent replay

Importers verify source hashes and schemas first, commit `ImportRun` provenance before an atomic data transaction (`transaction.atomic()`), and record `original_locator` + `raw_row_sha256` / `raw_sha256` digests on `SourceRecord` so compact study projections (TI 7-column, NOAA 13-column) trace back to exact parent rows or workbook cells. Re-running an import compares retained counts, candidates, issues, and summaries, returning `"reused": true` without rewriting data; failed or pending runs halt fail-closed for inspection ([ADR-0027](decisions/pr-phase1-eia-import/0027-eia-import-execution.md)).

### Selection and weather proxies

Compact study selection checks all natural keys against streaming SHA-256 digests in [review_approvals.json](../data/study/review_approvals.json) while keeping reported blanks and declared absent hours (e.g., pre-June 2025 `SIKE`) undecided. For weather, `quality_diagnostics()` and `ranked_proposal()` in [weather_selection.py](../gridforecast/weather_selection.py) accept `FM15`/`FM16`, QC `""`/`"1"`/`"5"`, and `-90..60 °C` (excluding measurement codes `1`/`5`/`6`/`7`/`8`/`E`), selecting the latest eligible UTC observation in each hour. `build_study_weather_proxies()` stores exact rational Celsius (`sum(tenths) / (10 * contributor_count)`): `SWPP` and `MISO` require `>= 2/3` primaries, `ERCO` requires `>= 3/4` primaries (retaining `NULL` on 2-of-4 hours), and backups (`KAMA`, `KIND`, `KAUS`) remain outside composites ([ADR-0056](decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)).

### Quality audit and reliability engine

`evaluate_study_quality()` ([quality.py](../gridforecast/quality.py)) runs read-only checks across all `26,280` 2025 target hours and `2,232` warm-up hours without join multiplicity, reporting `16` failed ADR-0009 gates and `65` contiguous `>24h` gaps without interpolation. `build_study_reliability()` ([study_reliability.py](../gridforecast/study_reliability.py)) persists immutable `AnalysisRun` + `26,280` indexed `AnalysisHour` rows with exact rational metrics (`MAE`, signed bias `DF - D`, `WAPE` returning `None` on zero denominator), DST/EST local-clock fields, seasons, and `0°C`/`18°C`-anchored `temp_regime` bins. `current_study_reliability_runs()` verifies digests and `(count, max_id)` watermarks in milliseconds before `query_study_reliability()` aggregates **Available** vs. **Cross-Authority UTC Common Hour** samples ([ADR-0057](decisions/pr-phase3-study-reliability-engine/0057-full-study-reliability-analysis-and-dashboard.md)).

### Availability ledger, fixed-fit modeling, and `review_demo`

In [availability.py](../gridforecast/availability.py), `prediction_origin_utc()` sets each forecast origin to noon on the preceding local operating day (`America/Chicago` for SWPP/ERCO, fixed `UTC-05` for MISO), and `evaluate_hour_availability()` enforces assumed delays (`grid_assumed_available_at()` = interval end `+48h`; `weather_assumed_available_at()` = `observed_at_utc + 24h`, including closer `D(t-96h)` and `WeatherProxy(t-72h)` checks) plus causal demand-anomaly filtering (`demand_quality_eligible`, using `<= origin_utc - 49h` stale runs and a training-only frozen Tukey `3*IQR` fence per [ADR-0065](decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md)) to emit `AvailabilityCheck` rows and the base 17-feature vector via `build_feature_row()` (extended to `18` features with `demand_diff_96h_168h_mw`, `hdd_18c_lag_72h`, and `cdd_18c_lag_72h` via `CLOSER_LAG_FEATURE_NAMES`, zero `DF` predictors, zero target-hour covariates, zero interpolation), with `NO_ANNUAL_FEATURE_NAMES` projecting the 15-feature subset omitting `annual_sin` and `annual_cos`. `build_study_modeling()` ([modeling.py](../gridforecast/modeling.py)) fits `StandardScaler` + `LinearRegression` (17f), `Ridge` (15f, train-only 5-fold `TimeSeriesSplit` alpha selection), and `HuberRegressor` (15f) on raw $D_t$, plus `QuantileRegressor` (18f, quantile `0.5`, train-only 5-fold `TimeSeriesSplit` alpha selection) and `HistGradientBoostingRegressor` (18f, `absolute_error` loss) on residual weekly demand $\Delta D_t = D_t - D_{t-168}$ reconstructed via $D_{t-168} + \widehat{\Delta D}_t$, per authority on Jan 1–Aug 31 training rows as of `2025-08-31T17:00:00Z` (`55h` embargo). It evaluates identical out-of-sample masks against the elapsed-168h seasonal-naive baseline across Sep–Oct validation and Nov–Dec holdout (plus side-by-side raw-evaluation sensitivity), computes complete-local-day peak magnitude/timing errors, checks ADR-0009 monthly `>=90%` conditional gates, and labels all outputs `retrospective_under_availability_assumptions` ([ADR-0058](decisions/pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md), [ADR-0060](decisions/pr-replace-ols-regression/0060-side-by-side-ridge-and-huber-regression.md), [ADR-0061](decisions/pr-replace-ols-regression/0061-residual-quantile-histgbr-and-closer-lags.md), [ADR-0065](decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md)). `prepare_or_verify_study()` ([preparation.py](../gridforecast/preparation.py)) ties all 12 stages into `PreparationState` (`run_cold_preparation()` vs. `verify_warm_preparation()`).

## 6. HTTP request lifecycle

`Browser -> Django middleware -> config/urls.py -> views.py (@require_safe) -> selectors.py -> HTML template or Matplotlib PNG`

All views enforce `@require_safe` (`405` on non-GET/HEAD), never write to SQLite, and rely on Django template autoescaping (`|safe` is never used):

| Route | View & selector | Behavior & template |
|---|---|---|
| `/` (`reliability-results`) | `reliability_results()` → `study_dashboard_page(request.GET)` | Strictly validates GET filters (`authority`, `month`, `date_from`, `date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`, `demand_quality`), returning `400` on invalid/unknown/repeated params or `503` when unprepared; renders side-by-side Available vs. UTC Common Hour KPIs, breakdowns, top-25 errors, failed gates, and caveats in [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html). |
| `/charts/<slug:chart_name>.png` (`reliability-chart`) | `reliability_chart()` → `study_chart_data()` → `render_reliability_chart()` ([charts.py](../gridforecast/charts.py)) | Renders thread-safe Matplotlib `FigureCanvasAgg` PNGs (`monthly_error`, `diurnal_profile`, `temp_regime`) using the same validated GET filters (`404` on unknown slug, `400` on invalid filters, `503` when unprepared). |
| `/trace/`, `/trace/<authority>/<utc_hour>/` (`hour-trace-lookup`, `hour-trace-detail`) | `hour_trace_lookup()` / `hour_trace_detail()` → `hour_trace_lookup_page()` / `hour_trace_page()` | Loads one `AnalysisHour`, D/DF candidates, `SelectionDecision`s, `QualityIssue`s, all primary `StationHour` / `WeatherContributor` slots (including excluded stations), and source provenance into [hour_trace.html](../gridforecast/templates/gridforecast/hour_trace.html) (`400` on invalid syntax, `404` outside prepared windows). |
| `/models/` (`study-models`) | `study_models()` → `study_models_page()` | Verifies `current_study_modeling_runs(verify_live_inputs=False)` (`503` if missing/stale) and renders OLS, Ridge, Huber, Quantile ΔD & HistGBR ΔD vs. 168h seasonal-naive MAE/WAPE, complete-local-day peak errors, `Demand-Anomaly Excl.` funnel, unfiltered-evaluation sensitivity disclosure, conditional monthly gates, and **Retrospective under availability assumptions** banner in [study_models.html](../gridforecast/templates/gridforecast/study_models.html). |

`display_fraction()` converts exact rational `{"numerator", "denominator"}` objects to two-decimal half-up strings for display while keeping exact fractions in `<details>` and rendering missing values as `Unavailable`. Coverage includes [test_study_dashboard.py](../gridforecast/tests/test_study_dashboard.py), [test_modeling.py](../gridforecast/tests/test_modeling.py), and [test_review_demo.py](../gridforecast/tests/test_review_demo.py) (with `SqlWriteBlocker` verifying zero SQL writes per request).

## 7. Source-to-screen trace: SWPP July 7, 2025

The first hour of the bounded development week (`2025-07-07T00:00Z` for `SWPP`) is also present in the full 2025 study database (`db.study.sqlite3`):

| Stage | Concrete record or operation |
|---|---|
| EIA source | BALANCE CSV parent logical record **216567**, locator `eia930-balance-csv-v1:parent-record:216567`; raw `UTC Time at End of Hour` `07/07/2025 1:00:00 AM` converts to `2025-07-07T00:00Z` (`D = 43,926 MW`, `DF = 46,798 MW`). |
| NOAA source | `KOKC` (`USW00013967`) parent record **7026** at `2025-07-07T00:52Z`, raw `27.8 °C` (`278` tenths) combines with `KICT` (`228`) and `KOMA` (`278`) into equal-weight proxy `784/30 °C` (`26.13 °C`). |
| Persisted study tables | `AnalysisHour` stores `actual_mw=43926`, `forecast_mw=46798`, `signed_error_mw=+2872`, `absolute_error_mw=2872`, and `temperature_c_numerator=784`, `temperature_c_denominator=30`; `AvailabilityCheck` and `Prediction` record its Phase 4 availability/modeling check. |
| Django interface | `/` displays the aggregate KPIs, `/trace/SWPP/2025-07-07T00:00:00Z/` renders every candidate, decision, contributor, and escaped source record, and `/models/` surfaces the authority-level OLS vs. 168h seasonal-naive evaluation. |

After running `review_demo`, trace this anchor read-only in `python manage.py shell --settings=config.study_settings`:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour, AuthorityWeatherHour, SeriesDefinition, WeatherContributor
from gridforecast.selection import current_selection
from gridforecast.weather_proxies import current_study_weather_proxy_runs

hour = AuthorityHour.objects.get(authority__code="SWPP", interval_start_utc=datetime(2025, 7, 7, tzinfo=UTC))
for product in ("D", "DF"):
    series = SeriesDefinition.objects.get(authority=hour.authority, product=product)
    candidate, reason = current_selection(series=series, authority_hour=hour)
    print(product, reason, candidate.value_mw, candidate.source_record.locator)

runs, _ = current_study_weather_proxy_runs(authorities=("SWPP",), enforce_full_year=True, verify_live_inputs=False)
weather = AuthorityWeatherHour.objects.get(run=runs["SWPP"], authority_hour=hour)
print(weather.temperature_c)
for c in WeatherContributor.objects.filter(authority_weather_hour=weather).select_related("station_hour__candidate__source_record"):
    print(c.station_hour.station.station_code, c.station_hour.candidate.source_record.locator)
```

## 8. Common Modifications

Run commands from `prototype/` and verify changes in the isolated test suite (`manage.py test gridforecast.tests`).

| Change | Where and how | Verification to run |
|---|---|---|
| Add a model field | Add the field in the relevant model module (e.g., [authorities.py](../gridforecast/models/authorities.py)), run `makemigrations gridforecast`, inspect `migrate --plan` / `sqlmigrate`, and apply. | Add validation/field tests in [test_authority_spine.py](../gridforecast/tests/test_authority_spine.py); run `makemigrations --check --dry-run` and targeted tests. |
| Modify a study filter or ORM query | Update `validate_http_filter_params()` in [selectors.py](../gridforecast/selectors.py) and `query_study_reliability()` in [study_reliability.py](../gridforecast/study_reliability.py). | Run `manage.py test gridforecast.tests.test_study_reliability gridforecast.tests.test_study_dashboard` checking `400` rejections and Available vs. Common Hour separation. |
| Change a reliability or modeling metric | Update `summarize_pairs_from_sums()` ([study_reliability.py](../gridforecast/study_reliability.py)) or [modeling.py](../gridforecast/modeling.py), bumping the configuration version so old runs remain distinct. | Run `manage.py test gridforecast.tests.test_study_reliability gridforecast.tests.test_modeling` and check hand-calculated values and zero denominators. |
| Add or modify a page or chart | Edit [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html), [hour_trace.html](../gridforecast/templates/gridforecast/hour_trace.html), or [study_models.html](../gridforecast/templates/gridforecast/study_models.html), [charts.py](../gridforecast/charts.py), and [selectors.py](../gridforecast/selectors.py) (keeping queries inside `transaction.atomic()`). | Run `manage.py test gridforecast.tests.test_study_dashboard gridforecast.tests.test_modeling` checking `200`/`400`/`404`/`405`/`503`, PNG headers, escaping, and zero SQL writes. |

## 9. What I Should Be Able to Explain

1. How `manage.py` selects `config.study_settings` vs. `config.settings`, and why model registration creates no tables or rows.
2. Why `AuthorityHour` keys use canonical UTC interval starts, and how SWPP/ERCO (`America/Chicago`) differ from MISO (fixed `UTC-05`) across DST.
3. Which invariants run in `full_clean()` versus SQLite unique/foreign/check constraints when `bulk_create()` is used.
4. Why observation tables hold candidates rather than selected values, and what makes an existing `SelectionDecision` stale.
5. How a single raw record (such as EIA `216567` or NOAA `KOKC 7026`) traces from `/trace/` back to `SourceRecord`, `ImportRun`, `SourceArtifact`, and `SourceRetrieval`.
6. Why `build_study_weather_proxies()` stores integer-numerator/denominator Celsius fractions and excludes backup stations (`KAMA`, `KIND`, `KAUS`) from authority composites.
7. How `/` validates GET parameters (returning `400` on invalid inputs) and why missing/stale preparation returns `503` instead of rebuilding during a request.
8. Why the dashboard displays per-authority **Available** KPIs side-by-side with **Cross-Authority UTC Common Hours**, and how `/trace/` shows excluded primary stations without multiplying demand rows.
9. How Phase 4 defines preceding-local-day noon `origin_utc`, enforces assumed `+48h` grid / `+24h` weather cutoffs and the `55h` embargo around `2025-08-31T17:00:00Z`, and why the 168h seasonal-naive baseline outperformed OLS on MAE.
10. How `review_demo` orchestrates the 12-stage cold build once into `db.study.sqlite3` and verifies `PreparationState` SHA-256 digests and `(count, max_id)` watermarks in under a second on warm launches.
