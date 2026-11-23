# GridForecast Django guide

Use this guide to trace the current code and locate changes during the capstone debrief. Commands and shell examples assume `prototype/`, an activated Python 3.12 environment and the process configuration in [the setup README](../README.md). Examples read existing data unless explicitly described as preparation or a future modification.

The SWPP development workflow imports electricity and weather, reviews candidates, builds hourly weather proxies, and displays persisted forecast-error results. The annual electricity workflow imports and reviews 2025 demand, archived forecasts, and reported aggregate net generation for SWPP, MISO, and ERCO using the authority-hour spine in a dedicated study database. The [roadmap](IMPLEMENTATION_PLAN.md) tracks the remaining full-study inputs, multi-authority dashboard, and regression.

## 1. Project structure

Paths below are relative to `prototype/`. The Django **project** configures the whole runtime; its one **application**, `gridforecast`, contains the domain code.

| Location | What to look for |
|---|---|
| [manage.py](../manage.py) | Command-line entry point; defaults `review_demo` (when no `--settings` or `DJANGO_SETTINGS_MODULE` is given) to `config.study_settings` while keeping all other commands on `config.settings`. |
| [config/settings.py](../config/settings.py), [study_settings.py](../config/study_settings.py) | Installed apps, SQLite (`db.sqlite3` default slice vs. `db.study.sqlite3` full study), `GRIDFORECAST_DASHBOARD_MODE` (`"slice"` vs. `"study"`), middleware, and template configuration. |
| [config/urls.py](../config/urls.py) | Maps `/` (`reliability-results`), `/charts/<chart_name>.png` (`reliability-chart`), `/trace/` / `/trace/<authority>/<utc_hour>/` (`hour-trace-lookup`, `hour-trace-detail`), and `/models/` (`study-models`). |
| [config/wsgi.py](../config/wsgi.py), [config/asgi.py](../config/asgi.py) | Standard server entry points. |
| [gridforecast/apps.py](../gridforecast/apps.py) | Registers the application. |
| [gridforecast/models/](../gridforecast/models/) | Model classes, imported through `models/__init__.py` for Django discovery (`30` models including `PreparationState`). |
| [gridforecast/migrations/](../gridforecast/migrations/) | Versioned database schema operations (`0001_initial` through `0020_preparation_state`). |
| [gridforecast/ingestion/](../gridforecast/ingestion/) | EIA/NOAA package readers and import services, provenance identity and exact source-temperature conversion. |
| [gridforecast/selection.py](../gridforecast/selection.py), [initial_selection.py](../gridforecast/initial_selection.py) | Per-key review/selection and the bounded development-week review workflow. |
| [gridforecast/weather_selection.py](../gridforecast/weather_selection.py) | Weather quality, complete evidence snapshots and explicit station-hour review. |
| [gridforecast/weather_proxies.py](../gridforecast/weather_proxies.py) | Versioned mappings, exact hourly proxy derivation/reuse and current-run verification. |
| [gridforecast/quality.py](../gridforecast/quality.py) | Read-only ADR-0009 full-study coverage gates, `>24h` gap detector, `D - (NG - TI)` accounting residuals, partial component sums, and backup-station sensitivity. |
| [gridforecast/reliability.py](../gridforecast/reliability.py) | Explicit exact Phase 1 analysis preparation and verified current-run reads. |
| [gridforecast/study_reliability.py](../gridforecast/study_reliability.py) | Full-study 2025 three-authority reliability persistence (`AnalysisRun` + `AnalysisHour`), fast watermarked reads, and available vs. common-hour SQL filtering. |
| [gridforecast/availability.py](../gridforecast/availability.py) | Phase 4 constituent-level 48h grid / 24h weather availability ledger, preceding-local-day noon `origin_utc` checks, chronological embargo/boundary rules, and exact ADR-0004 17-feature extraction. |
| [gridforecast/modeling.py](../gridforecast/modeling.py) | Phase 4 August 31 `17:00Z` single-fit `StandardScaler` + OLS regression, 168h seasonal-naive baseline, complete-local-day peak metrics, 3-way archived `DF` comparator, ADR-0009 monthly `>=90%` conditional gates, and `model_evaluation.md` renderer. |
| [gridforecast/preparation.py](../gridforecast/preparation.py) | Phase 5 `review_demo` orchestration: cold 12-stage study build, `<1s` read-only warm fingerprint verification, `--prepare-new-run` recovery, and fail-closed invalid-state diagnostics. |
| [gridforecast/charts.py](../gridforecast/charts.py) | Server-rendered Matplotlib `Agg` PNG chart builders (`monthly_error`, `diurnal_profile`, `temp_regime`) with zero JS libraries. |
| [gridforecast/selectors.py](../gridforecast/selectors.py), [views.py](../gridforecast/views.py) | Read-only slice, filtered study dashboard, PNG chart, `/trace/` source-lineage, and `/models/` modeling selectors and `@require_safe` HTTP views. |
| [reliability.html](../gridforecast/templates/gridforecast/reliability.html), [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html), [hour_trace.html](../gridforecast/templates/gridforecast/hour_trace.html), [study_models.html](../gridforecast/templates/gridforecast/study_models.html) | Development-slice results template, full-study three-authority filtered dashboard, single-hour record-to-source lineage template, and `/models/` regression vs. baseline evaluation page. |
| [gridforecast/management/commands/](../gridforecast/management/commands/) | Custom Django management command wrappers (`review_demo`, import, review, proxy, quality report, reliability, and modeling). |
| [gridforecast/tests/](../gridforecast/tests/) | Model, ingestion, time, record-family, quality, selection, proxy, reliability, modeling, UI, and `review_demo` tests. |
| [reports/ingestion_summary.md](../reports/ingestion_summary.md), [reports/model_evaluation.md](../reports/model_evaluation.md) | Committed full-study 2025 ADR-0009 quality audit summary and Phase 4 model evaluation report. |
| [data/development/](../data/development/), [data/study/](../data/study/) | Committed authentic EIA/NOAA development inputs and frozen full-study source packages plus [review_approvals.json](../data/study/review_approvals.json). |

The SQLite file `db.sqlite3` is generated locally and ignored by Git. Application imports and calculations live in services, not in views or templates.

## 2. Application startup

`python manage.py check` calls `main()` in `manage.py`. `default_settings_module(sys.argv)` selects `config.study_settings` (`db.study.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "study"`) when invoking `review_demo` without `--settings` or `DJANGO_SETTINGS_MODULE`, and keeps `config.settings` (`db.sqlite3`, `"slice"`) for all other commands. Django then loads settings, registers applications, and executes the chosen command.

`INSTALLED_APPS` contains `gridforecast.apps.GridforecastConfig`. Its `name="gridforecast"` identifies the package; `BigAutoField` supplies default integer primary keys. Django discovers the thirty model classes through [models/__init__.py](../gridforecast/models/__init__.py). Registration alone creates no tables or data.

In settings:

- `BASE_DIR` locates `prototype/`; the SQLite path is `BASE_DIR / "db.sqlite3"`.
- `DJANGO_SECRET_KEY` must be a nonblank environment value. `.env.example` documents it, but no `.env` loader exists. A missing value stops startup.
- Debugging is enabled only by `DJANGO_DEBUG=1`; allowed hosts are `localhost` and `127.0.0.1`.
- `USE_TZ=True` and `TIME_ZONE="UTC"` support aware datetimes. They do not convert EIA hour-ending labels; the parser does that.

`runserver 127.0.0.1:8000` starts the local development server. Startup does not download sources, import records, select observations or fit models.

## 3. Models and database

A Django model class describes a table; fields describe columns and relationships. For example, `AuthorityHour` in [authorities.py](../gridforecast/models/authorities.py) maps to `gridforecast_authorityhour`. Its `authority` foreign key stores an `authority_id` referencing an `Authority` row. `hour.authority` follows that relationship in Python. `on_delete=models.PROTECT` makes Django reject deletion of a referenced parent.

| Models | Purpose |
|---|---|
| `Authority`, `AuthorityHour` | Authority identity/operating clock and expected UTC intervals. Unique authority + UTC start prevents duplicate hours. An expected hour does not imply observed demand. |
| [SourceArtifact, SourceRetrieval, ImportRun, SourceRecord](../gridforecast/models/provenance.py) | Exact content, acquisition evidence, logical transformation and original row evidence. |
| [SeriesDefinition, DemandObservation, PublishedForecastObservation, AggregateGenerationObservation](../gridforecast/models/electricity.py) | Separate D, DF, and NG series and signed integer-MW candidates linked to an hour and raw record. Multiple revisions can coexist. |
| [QualityIssue, SelectionDecision](../gridforecast/models/revisions.py) | Electricity issues and explicit review history; importing a candidate does not select it. |
| [WeatherStation, WeatherObservation](../gridforecast/models/weather.py) | Station identities and source-linked temperature report candidates. |
| [WeatherSelectionDecision](../gridforecast/models/weather_review.py) | Immutable per-station/hour reviewed quality evidence and selected/excluded/unresolved history. |
| [WeatherProxyDefinition, WeatherProxyMembership](../gridforecast/models/weather_proxies.py) | Versioned authority/station mapping, fixed weights and original HOMR evidence. |
| `WeatherProxyRun`, `StationHour`, `AuthorityWeatherHour`, `WeatherContributor` | One completed input snapshot, explicit reviewed station/hour slots, authority-hour results and protected contributor links within that run. |
| [AnalysisRun, AnalysisHour](../gridforecast/models/analysis.py) | Immutable run metadata (`AnalysisRun`) and normalized indexed hourly rows (`AnalysisHour`) storing exact errors, operating-clock folds, seasons, `temp_regime`, and protected FKs for SQL filtering. |
| [ModelRun, AvailabilityCheck, Prediction](../gridforecast/models/modeling.py) | Immutable Phase 4 modeling run metadata (`ModelRun`), normalized constituent-level availability ledger rows (`AvailabilityCheck`), and out-of-sample comparator rows (`Prediction`), all labeled `retrospective_under_availability_assumptions`. |
| [PreparationState](../gridforecast/models/preparation.py) | Immutable-once-completed Phase 5 preparation ledger storing `sequence`, `status` (`in_progress`/`completed`/`failed`), `stage`, canonical SHA-256 `snapshot_sha256` / `configuration_sha256` / `fingerprint_sha256`, `run_inventory` watermarks, and `quality_summary`. |

UTC interval starts are keys. SWPP/ERCO use Central time with DST; MISO uses fixed UTC−05. `Authority.operating_timezone` provides those clocks for interpretation. Repeated local fall-back hours remain distinct UTC instants; see [time tests](../gridforecast/tests/test_authority_spine.py).

### Validation versus database constraints

`instance.full_clean()` checks fields, model `clean()`, uniqueness and declared constraints. For example, `AuthorityHour.clean()` requires an aware whole-hour instant; candidate validation checks agreement with raw source text and the series/hour authority.

`save()`, `bulk_create()` and queryset `update()` do **not** automatically call `full_clean()`. Database constraints still enforce declared unique keys, foreign keys and checks, such as valid authority/clock combinations. They do not enforce every Python validation rule. Supported import/selection services explicitly validate before writing; direct writes can bypass evidence-immutability and cross-record checks. [Validation-boundary tests](../gridforecast/tests/test_electricity.py) demonstrate this distinction.

### Migrations

[0001_initial.py](../gridforecast/migrations/0001_initial.py) creates authority/hour tables; [0002_source_provenance.py](../gridforecast/migrations/0002_source_provenance.py) adds provenance; [0003_electricity_selection.py](../gridforecast/migrations/0003_electricity_selection.py) adds electricity/review tables; [0004_weather_reports.py](../gridforecast/migrations/0004_weather_reports.py) adds weather tables; [0005_weather_temperature.py](../gridforecast/migrations/0005_weather_temperature.py) adds the nullable integer-tenths Celsius column; [0006_weather_selection.py](../gridforecast/migrations/0006_weather_selection.py) adds the weather review ledger. These schema migrations do not import or backfill source observations.

[0007_weather_proxies.py](../gridforecast/migrations/0007_weather_proxies.py) adds the six mapping/derived tables and their keys/constraints. It creates no proxy data; the separate build command populates them after authentic import and review.

[0008_analysis_run.py](../gridforecast/migrations/0008_analysis_run.py) adds the analysis table and its relationships/constraints. It computes no errors; `analyze_reliability_slice` separately prepares the results after reviewed source/proxy data exist. Migrations `0009`–`0017` add aggregate/fuel generation, total/bilateral interchange, their selection pointers, and 4-primary ERCO weather proxy bounds; [0018_analysis_hour.py](../gridforecast/migrations/0018_analysis_hour.py) adds the normalized immutable `AnalysisHour` table and its five composite SQLite indexes without populating data; [0019_modeling.py](../gridforecast/migrations/0019_modeling.py) adds `ModelRun`, `AvailabilityCheck`, and `Prediction` with their constraints and indexes; [0020_preparation_state.py](../gridforecast/migrations/0020_preparation_state.py) adds `PreparationState` and its status-shape/timestamp constraints.

`makemigrations` generates schema operations from model changes. `sqlmigrate gridforecast 0001` shows SQL for inspection. `migrate` applies pending migrations and records their state; `showmigrations gridforecast` helps diagnose missing tables. Normal launches reuse the database.

### Weather report candidates (W1)

`WeatherStation.ghcnh_id` is unique. `WeatherObservation` has a station foreign key, a one-to-one `source_record`, `observed_at_utc` and report/source identifiers. Multiple raw reports may share a station/time. The validator requires original `STATION` and agrees with the retained UTC components and report identifiers. A weather timestamp is a UTC observation point: 00:53Z stays 00:53Z. The dated source-column erratum in ADR-0029 explains its historical spelling.

B1 adds `temperature_tenths_c` under [Approved ADR-0032](decisions/pr-phase1-noaa-import/0032-temperature-storage.md). [parse_temperature_tenths()](../gridforecast/ingestion/temperature.py) returns `(integer_or_None, diagnostic)`: raw `27.8` becomes 278; raw text and QC flags remain unchanged on SourceRecord. It checks decimal syntax, exact tenths and signed 64-bit storage bounds without float conversion or rounding. Empty, invalid or unrepresentable values produce None, while an observed zero produces 0.

Supported candidate construction supplies the helper's numeric result, then calls `full_clean()` before `save()`. Model validation reloads retained source evidence, rederives the expected numeric value and rejects disagreement or changes to persisted numeric evidence. It does not fill/repair the field automatically. See the actual construction in `WeatherReportTests.observation()` in [test_weather.py](../gridforecast/tests/test_weather.py) and independent vectors in [test_temperature.py](../gridforecast/tests/test_temperature.py).

To use the encoded value in Celsius, divide a non-None value by ten explicitly; keep None missing. A numerically valid value is still a candidate, even when later QC may reject it. B2 imports authentic NOAA candidates; W3 separately reviews station-hour choices and builds regional proxies as described below. The B1 tests use synthetic reports; authentic B2 package acceptance is a separate test.

## 4. ORM queries and explicit selection

The ORM translates Python querysets into SQL. Run this read-only example in `python manage.py shell`:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour

hours = AuthorityHour.objects.filter(
    authority__code="SWPP",
    interval_start_utc__gte=datetime(2025, 7, 7, tzinfo=UTC),
    interval_start_utc__lt=datetime(2025, 7, 14, tzinfo=UTC),
).order_by("interval_start_utc")
print(hours.count())
```

`authority__code` traverses a foreign key. `__gte` includes the start; `__lt` excludes the end. Querysets are lazy; iteration or `count()` executes a query. This count describes expected hours present, not demand coverage. An unprepared database can return zero. `get()` expects exactly one row and raises if none or several match. `select_related()` loads forward foreign-key parents with the same query; examples appear in [initial_selection.py](../gridforecast/initial_selection.py).

A direct observation query returns **candidates**, not approved analytical inputs. [selection.py](../gridforecast/selection.py) provides:

- `evidence_snapshot()` gathers candidate/issue IDs for review.
- `record_decision()` appends an explicit review event in a transaction.
- `current_selection()` reads the highest decision sequence and returns `(candidate_or_none, reason)`.

The last function requires a selected outcome, unchanged reviewed evidence and a succeeded import. It returns reasons such as `no_decision` or `stale_evidence` instead of falling back to older approval. A new equal-valued candidate also makes prior review stale. Pair D/DF by the same `AuthorityHour` only after selection; joining all revisions can multiply rows. See [ADR-0024](decisions/pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) and [pairing tests](../gridforecast/tests/test_selection.py).

## 5. Management commands

Django discovers each `Command(BaseCommand)` in the installed app's `management/commands/`. `add_arguments()` defines options; `handle()` delegates to a service and prints a summary or raises `CommandError`.

| Command | Delegation and effect |
|---|---|
| [build_eia_slice](../gridforecast/management/commands/build_eia_slice.py) | Calls `build_slice()` in [eia_csv.py](../gridforecast/ingestion/eia_csv.py) to construct the week package from a matching saved parent and retrieval metadata. No download. |
| [import_eia_slice](../gridforecast/management/commands/import_eia_slice.py) | Calls `import_slice()` in [eia_import.py](../gridforecast/ingestion/eia_import.py). Defaults to committed package paths under `BASE_DIR`; validates inputs and writes/reuses provenance, hours, raw records and D/DF candidates. No selection. |
| [import_eia_study_demand](../gridforecast/management/commands/import_eia_study_demand.py) | Calls `import_study_demand()` in [eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py). Verifies the frozen package and loads or reuses the three-authority spine and reported D/DF candidates. |
| [review_eia_study_demand_selection](../gridforecast/management/commands/review_eia_study_demand_selection.py) | Calls `export_review()` or `apply_review()` in [study_demand_selection.py](../gridforecast/study_demand_selection.py). Verifies the import, retains confirmed blanks in the report, and records explicitly reviewed numeric selections in a batch. |
| [import_eia_study_generation](../gridforecast/management/commands/import_eia_study_generation.py) | Calls `import_study_generation()` in [eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py). Uses the same study spine and source artifact identities and records the NG transformation in its own runs. |
| [import_eia_study_fuel_generation](../gridforecast/management/commands/import_eia_study_fuel_generation.py) | Calls `import_study_fuel_generation()` in [eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py). Stores 16 reported fuel series and field diagnostics under dedicated annual runs. |
| [import_eia_study_total_interchange](../gridforecast/management/commands/import_eia_study_total_interchange.py) | Calls `import_study_total_interchange()` in [eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py). Retains projected TI BALANCE payloads with `raw_row_sha256` and workbook cells. |
| [import_eia_study_bilateral_interchange](../gridforecast/management/commands/import_eia_study_bilateral_interchange.py) | Calls `import_study_bilateral_interchange()` in [eia_study_demand.py](../gridforecast/ingestion/eia_study_demand.py). Loads the 23 declared counterparty series from INTERCHANGE CSVs and workbook supplements. |
| [apply_eia_study_selection](../gridforecast/management/commands/apply_eia_study_selection.py) | Calls `inspect_study_selection()`, `export_study_selection_summary()`, or `apply_study_selection_approval()` in [study_demand_selection.py](../gridforecast/study_demand_selection.py) for compact streaming verification and batched selection across all five EIA study cohorts. |
| [build_noaa_study](../gridforecast/management/commands/build_noaa_study.py), [verify_noaa_study](../gridforecast/management/commands/verify_noaa_study.py) | Call `build_noaa_study()` and `verify_noaa_study()` in [noaa_study.py](../gridforecast/ingestion/noaa_study.py) to construct and offline-verify the 13-station 2024–2025 frozen weather package (`data/study/noaa-2025/`). |
| [import_noaa_study](../gridforecast/management/commands/import_noaa_study.py) | Calls `import_noaa_study()` in [noaa_study_import.py](../gridforecast/ingestion/noaa_study_import.py). Loads all 26 station-year `ImportRun`s in batches using 13-field `raw_payload` projection plus `raw_sha256` without selecting weather decisions. |
| [apply_noaa_study_selection](../gridforecast/management/commands/apply_noaa_study_selection.py) | Calls `inspect_noaa_study_selection()`, `export_noaa_study_selection_summary()`, or `apply_noaa_study_selection_approval()` in [weather_selection.py](../gridforecast/weather_selection.py) to compute the 13-station streaming SHA-256 digest and batch-apply `"noaa_weather"` selections in `data/study/review_approvals.json`. |
| [build_study_weather_proxies](../gridforecast/management/commands/build_study_weather_proxies.py) | Calls `build_study_weather_proxies()` in [weather_proxies.py](../gridforecast/weather_proxies.py). Builds or verifies idempotent reuse of the 3-authority full-study weather proxy graphs (`SWPP`, `MISO`, `ERCO`) while keeping backups (`KAMA`, `KIND`, `KAUS`) separate. |
| [generate_study_quality_report](../gridforecast/management/commands/generate_study_quality_report.py) | Calls `evaluate_study_quality()` and `render_ingestion_summary_markdown()` in [quality.py](../gridforecast/quality.py). Runs read-only ADR-0009 coverage checks across all 6 EIA families and 13 weather stations, inventories `>24h` gaps, calculates `D - (NG - TI)` accounting residuals and partial fuel/bilateral sums, and reports `KAMA`/`KIND`/`KAUS` backup sensitivity. |
| [analyze_study_reliability](../gridforecast/management/commands/analyze_study_reliability.py) | Calls `build_study_reliability()` or `current_study_reliability_runs(..., verify_live_inputs=True)` (`--verify-only`) in [study_reliability.py](../gridforecast/study_reliability.py) to persist or verify full-year 2025 three-authority reliability runs and `26,280` `AnalysisHour` rows. |
| [run_study_modeling](../gridforecast/management/commands/run_study_modeling.py) | Calls `build_study_modeling()`, `current_study_modeling_runs(..., verify_live_inputs=True)` (`--verify-only`), and `render_model_evaluation_markdown()` in [modeling.py](../gridforecast/modeling.py) to persist/verify `ModelRun`, `AvailabilityCheck`, and `Prediction` rows and write [reports/model_evaluation.md](../reports/model_evaluation.md). |
| [review_eia_study_generation_selection](../gridforecast/management/commands/review_eia_study_generation_selection.py) | Calls `export_generation_review()` or `apply_generation_review()` in [study_demand_selection.py](../gridforecast/study_demand_selection.py). Reviews each expected NG hour and applies the approved numeric selections through the ledger. |
| [import_eia_generation_slice](../gridforecast/management/commands/import_eia_generation_slice.py) | Calls `import_generation_slice()` in [eia_import.py](../gridforecast/ingestion/eia_import.py). Reads the same package and reuses the expected hours. Stores reported aggregate generation candidates under their own import run. |
| [import_eia_fuel_generation_slice](../gridforecast/management/commands/import_eia_fuel_generation_slice.py) | Calls `import_fuel_generation_slice()` in [eia_import.py](../gridforecast/ingestion/eia_import.py). Verifies the 16 reported fuel columns and stores fuel candidates and field diagnostics under one fuel import run. |
| [import_eia_total_interchange_slice](../gridforecast/management/commands/import_eia_total_interchange_slice.py) | Calls `import_total_interchange_slice()` in [eia_import.py](../gridforecast/ingestion/eia_import.py). Stores signed reported totals and field diagnostics under a dedicated import run. |
| [build_eia_bilateral_interchange_slice](../gridforecast/management/commands/build_eia_bilateral_interchange_slice.py) | Calls the same `build_slice()` with the INTERCHANGE CSV contract and preserves the original rows and locators. |
| [import_eia_bilateral_interchange_slice](../gridforecast/management/commands/import_eia_bilateral_interchange_slice.py) | Calls `import_bilateral_interchange_slice()` in [eia_import.py](../gridforecast/ingestion/eia_import.py). Stores signed neighbor flows and reports coverage for each declared counterparty. |
| [review_eia_selection](../gridforecast/management/commands/review_eia_selection.py) | Calls `export_review()` or `apply_review()` in [initial_selection.py](../gridforecast/initial_selection.py). Export writes a new evidence file without changing SQLite. Apply requires the reviewed digest/name/reason and appends the complete initial batch atomically; unchanged exact replay reuses it. |
| [review_eia_generation_selection](../gridforecast/management/commands/review_eia_generation_selection.py) | Uses the same service with the NG review schema. The command exports the 168 NG keys and applies the reviewed batch to the existing ledger. |
| [review_eia_fuel_generation_selection](../gridforecast/management/commands/review_eia_fuel_generation_selection.py) | Uses the fuel review schema to export all 2,688 keys, including verified blanks, and apply reviewed numeric selections through the same ledger. |
| [review_eia_total_interchange_selection](../gridforecast/management/commands/review_eia_total_interchange_selection.py) | Uses the TI review schema to export the 168 hourly totals and apply the reviewed batch through the same ledger. |
| [review_eia_bilateral_interchange_selection](../gridforecast/management/commands/review_eia_bilateral_interchange_selection.py) | Uses the bilateral review schema to export 1,848 counterparty-hours and apply explicitly reviewed decisions through the same ledger. |

For the aggregate generation anchor, `package_rows()` reads `Net Generation (MW)` as the string `43941` on EIA parent record 216567. The executor stores the raw row under the generation `ImportRun`. `register_candidate()` checks the reported field and exact whole-MW text, then saves an `AggregateGenerationObservation` linked to the raw row and the shared `AuthorityHour` at `2025-07-07T00:00Z`. After explicit review, `record_decision()` links the event to that candidate through `aggregate_generation_candidate`. `current_selection()` returns the reviewed 43,941 MW while the evidence still matches and the import is succeeded. Migration `0010` adds the foreign key and enforces one candidate pointer per selected event. [ADR-0039](decisions/pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md) · [ADR-0040](decisions/pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md)

For the fuel import, that same parent record has `17636` in the natural gas field and `5766` in the wind-without-battery field. `register_candidate()` checks each field against its fuel product. It records two `FuelGenerationObservation` rows for `FUEL_NG` and `FUEL_WND` that share the fuel run's `SourceRecord` and the same `AuthorityHour`. The wind-with-battery field is blank, so `FUEL_WNB` has a `missing` issue at that record and hour. The replay compares each product's retained values and rejection evidence, then checks which candidates belong to the run. [ADR-0042](decisions/pr-phase2-fuel-generation-import/0042-bounded-fuel-generation-import.md)

After fuel review, the two numeric decisions point to their own candidates through `SelectionDecision.fuel_generation_candidate`. Follow that pointer to the candidate's `source_record` to verify the original value and parent locator. The blank key has a report entry and source-linked issue. `current_selection()` returns `(None, "no_decision")` for that key. Migration `0012` adds the fuel pointer and retains the one-pointer rule for selected rows. [Review instructions](../README.md#review-reported-generation-by-fuel-for-the-development-week) · [ADR-0043](decisions/pr-phase2-fuel-generation-selection/0043-reviewed-fuel-generation-selection.md)

The total interchange import reads `15` from `Total Interchange (MW)` on parent record 216567. `_load_or_verify()` uses the same `AuthorityHour` at `2025-07-07T00:00Z` and stores the complete raw row under the TI `ImportRun`. `register_candidate()` validates the reported field and saves a `TotalInterchangeObservation` linked to that raw row, hour, and `TI` series. A blank reported field creates a `missing` issue and blocks the initial review. [ADR-0045](decisions/pr-phase2-total-interchange-import/0045-bounded-total-interchange-import.md)

After explicit TI review, follow `SelectionDecision.total_interchange_candidate` to that candidate, then `candidate.source_record` to the original hour-ending label and reported value. `current_selection()` returns the reviewed 15 MW while the latest decision's evidence still matches and the import has succeeded. Migration `0014` adds the pointer and preserves the one-pointer rule. [Review instructions](../README.md#review-reported-total-interchange-for-the-development-week) · [ADR-0046](decisions/pr-phase2-total-interchange-selection/0046-reviewed-total-interchange-selection.md)

For bilateral interchange, `package_rows()` reads `-157` from `Interchange (MW)` on INTERCHANGE parent record 1085892. The row identifies SWPP as the reporter and MISO as the counterparty. `_load_or_verify_bilateral()` links the signed candidate to the SWPP hour at `2025-07-07T00:00Z`, the `BI` series with `counterparty_code="MISO"`, and the complete raw source row. Other neighbors share the hour and have their own series. Follow `candidate.source_record.original_locator` back to the parent record. [ADR-0048](decisions/pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md)

After explicit bilateral review, `SelectionDecision.bilateral_interchange_candidate` points to the reported `-157` MW candidate. `current_selection()` reads the latest event for that series and hour, so evidence added for another neighbor at the same hour does not invalidate the SWPP-to-MISO selection. Migration `0016` adds the pointer and preserves the one-pointer rule. [Review instructions](../README.md#review-reported-bilateral-interchange-for-the-development-week) · [ADR-0049](decisions/pr-phase2-bilateral-interchange-selection/0049-reviewed-bilateral-interchange-selection.md)

For the study import, `--settings=config.study_settings` uses the same models and migrations with a separate SQLite file. `_spine_and_series()` generates expected UTC hours from the study calendar, including hours with a blank or absent source value. For the first SWPP hour of 2025, `read_eia_study_demand()` decodes the UTC hour-ending label at workbook cell `B83325` and subtracts an hour. `_expected_evidence()` reads the reported demand and forecast fields. The importer links the resulting 34,048 MW demand and 33,869 MW archived forecast to the same `AuthorityHour` and `SourceRecord`. Follow that raw record's `original_locator` back to the worksheet cells, and its `import_run` to the extract and parent identities. Selection happens after import through explicit review. [Study setup](../README.md#import-full-study-demand-and-archived-forecasts) · [ADR-0051](decisions/pr-phase2-full-study-eia-import/0051-full-study-demand-and-forecast-import.md)

The study review uses `verify_study_demand_import()` to check the five loaded inputs against the frozen package. `_entries_and_summary()` attaches the candidates and issues to each expected D or DF key. After the reviewer supplies the digest, `apply_review()` compares the report with live evidence. `_append_selections()` writes the ledger rows in bulk, then `_verify_history()` checks the saved pointers and evidence before the transaction commits. For the first SWPP hour, follow `SelectionDecision.demand_candidate` or `.forecast_candidate` to the candidate and then to its shared `source_record`. At a `reported_blank` entry, follow `quality_issues[0].source_record_id` to the original field in `source_records`. The blank has no decision, so `current_selection()` returns `(None, "no_decision")` for its series and hour. [Review instructions](../README.md#review-full-study-demand-and-archived-forecasts) · [ADR-0052](decisions/pr-phase2-full-study-eia-selection/0052-reviewed-full-study-demand-and-forecast-selection.md)

For NG, `read_eia_study_generation()` maps the first 2025 SWPP workbook row's `Net generation` cell `J83325` to its raw text `33660`. `import_study_generation()` stores the row under the NG run and creates the 33,660 MW `AggregateGenerationObservation` at `2025-01-01T00:00Z`. After digest-bound review, `SelectionDecision.aggregate_generation_candidate` points to that candidate. Follow `candidate.source_record.original_locator` to the cell and `source_record.import_run` to the verified extract. For a reported blank, the review retains the matching `QualityIssue` and raw source locator, and the ledger has no decision at that key. [NG commands](../README.md#import-and-review-full-study-aggregate-net-generation) · [ADR-0053](decisions/pr-phase2-full-study-aggregate-generation/0053-full-study-aggregate-generation.md)

The [annual fuel command](../gridforecast/management/commands/import_eia_study_fuel_generation.py) calls `import_study_fuel_generation()` in the same importer. `FUEL_IMPORT` names the exact reported CSV and workbook fields for each fuel. `_expected_evidence()` parses each field and links the candidate or diagnostic to its fuel series, shared authority-hour, and source record. `_persist_or_verify()` checks the entire fuel candidate table for each run when the command is repeated.

At `2025-01-01T00:00Z`, the SWPP `FUEL_NG` candidate stores 10,853 MW. Follow `candidate.source_record.original_locator["cells"]["NG: NG"]` to workbook cell `S83325`. The same source record links to a `QualityIssue` for the blank `FUEL_WNB` field at `AB83325`. The sparse `raw_payload["cells"]` records which cells the worksheet contained. The command prepares candidate evidence for future review. [Fuel command usage](../README.md#import-full-study-generation-by-fuel) · [ADR-0054](decisions/pr-phase2-full-study-fuel-generation/0054-full-study-fuel-generation-import.md)

For annual Total Interchange, `read_eia_study_total_interchange()` records `-388` MW from SWPP workbook cell `K83325` at `2025-01-01T00:00Z` and `15` MW from BALANCE parent record `216567` at `2025-07-07T00:00Z`, retaining the 7 TI-family BALANCE columns alongside `raw_row_sha256` in `original_locator`. For annual Bilateral Interchange, `read_eia_study_bilateral()` maps `SWPP->MISO` to `-1,095` MW at workbook cell `BR83325` (validating Excel serial `UTC time` via `_validate_bilateral_source()`) and `-157` MW at INTERCHANGE parent record `1085892`. `apply_eia_study_selection` inspects streaming natural-key SHA-256 digests and 5-state dispositions across all five EIA study cohorts and applies approved numeric selections in batches while leaving verified blanks and declared absent hours (such as pre-June-2025 `SIKE` rows) undecided. [Interchange and selection usage](../README.md#import-full-study-total-and-bilateral-interchange) · [ADR-0055](decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md)

The two NOAA commands are also thin wrappers: [build_noaa_slice](../gridforecast/management/commands/build_noaa_slice.py) calls `build_slice()` in [noaa_psv.py](../gridforecast/ingestion/noaa_psv.py); [import_noaa_slice](../gridforecast/management/commands/import_noaa_slice.py) calls `import_slice()` in [noaa_import.py](../gridforecast/ingestion/noaa_import.py). The builder reads saved originals and explicit expected hashes; ordinary import reads only the complete committed package. Neither downloads sources or selects usable weather.

For NOAA, `read_package()` verifies schemas, hashes, scope, mapping and original row evidence before any database write. `_station_run()` identifies one station transformation, records provenance/status and coordinates an atomic load. `_load_or_verify()` either saves raw records/candidates or compares every expected record, numeric value, member and summary on reuse. A later station failure preserves earlier succeeded stations and reports the package incomplete. These boundaries are specified in [ADR-0033](decisions/pr-phase1-noaa-import/0033-noaa-import-execution.md) and [failure/reuse tests](../gridforecast/tests/test_noaa_import.py).

A real weather trace is KOKC parent record 7026 at `2025-07-07T00:52Z`, raw temperature `27.8`. The builder retains its exact bytes in KOKC.psv.gz and parent/extract mapping in KOKC.records.json. Import saves locator `ghcnh-psv-v1:USW00013967:2025:parent-record:7026` and the original fields in SourceRecord, then a linked WeatherObservation storing 278. The import step registers a candidate; separate explicit W3 review selects it, and increment B links it through a StationHour/contributor to a persisted authority-hour proxy. AnalysisRun retains the paired-error result and weather context; the page displays them with contributor/source details.

For the full-study NOAA cohort, `read_noaa_study()` verifies all 68 files in `data/study/noaa-2025/` (`13` stations × 2024 Dec warm-up + 2025, `184,807` rows), projecting each `SourceRecord.raw_payload` to the 13 temperature-contract fields while keeping `raw_sha256` (exact 329-column PSV row digest) and parent line spans in `original_locator`. `import_noaa_study()` loads all 26 station-year runs in batches of 2,000 rows into `WeatherStation`, `SourceRecord`, and `WeatherObservation` while keeping selection untouched (`0` `WeatherSelectionDecision` rows). Tracing `ghcnh-psv-v1:USW00013967:2025:parent-record:7026` in the study database resolves the same `27.8` °C (`278` tenths) `FM15` candidate alongside `1,202` Dec 2024 warm-up rows for `KOKC`. [Full-study NOAA usage](../README.md#build-verify-and-import-full-study-noaa-weather) · [ADR-0056](decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)

Migration [0017_weather_proxy_erco_constraints](../gridforecast/migrations/0017_weather_proxy_erco_constraints.py) lifts `AuthorityWeatherHour` DB check constraints to allow 4-primary ERCO composites while enforcing definition-aware `>= definition.minimum_stations` rules in `clean()`. `apply_noaa_study_selection_approval()` batch-inserts `123,552` compact `WeatherSelectionDecision` rows bound to the streaming 13-station SHA-256 digest in `data/study/review_approvals.json`, and `build_study_weather_proxies()` constructs `WeatherProxyDefinition`, `WeatherProxyMembership`, `WeatherProxyRun`, `StationHour` (`95,040`), `AuthorityWeatherHour` (`28,512`), and `WeatherContributor` (`94,477`) across `SWPP` (min `2/3`), `MISO` (min `2/3`), and `ERCO` (min `3/4`), leaving backups (`KAMA`, `KIND`, `KAUS`) out of authority composites. `current_study_weather_proxy_runs()` verifies current runs across all three BAs with zero writes. [Study proxy usage](../README.md#select-annual-noaa-weather-and-build-3-authority-study-proxies)

W3 increment A adds the separate [WeatherSelectionDecision](../gridforecast/models/weather_review.py) table. Its key is station + UTC interval start + sequence. A selected event points to a WeatherObservation; excluded/unresolved events have no candidate. The stored evidence and digest record exactly what was reviewed, with reviewer/reason/time. Database constraints enforce unique sequences and pointer shapes; model `full_clean()` checks raw relationships, evidence/digest agreement and immutable history. Service checks establish complete current evidence and eligibility.

In [weather_selection.py](../gridforecast/weather_selection.py), `quality_diagnostics()` lists every applicable numeric/QC/report/measurement/range rejection. `ranked_proposal()` first detects conflicting logical report identities, then chooses the latest eligible point in the half-open UTC hour, with the approved tie rules. A point at 01:00 belongs to the next hour. This is a selected point, not a station-hour average. Diagnostics remain attached to each candidate in the review snapshot, including rejected alternatives.

`export_review()` verifies the saved package and retained database evidence and writes a deterministic 504-slot report without database writes. `apply_review()` requires the exact reviewed file digest and actual reviewer/reason, checks current evidence/history, and appends all events in one transaction. Failure rolls back the entire batch; exact replay verifies events without adding them. `record_decision()` handles an individual explicit review, including unresolved history. `current_selection()` returns a candidate and reason only while the latest event's complete evidence remains current. Equal-valued additions stale a decision too.

For the weather anchor, follow candidate -> SourceRecord's original locator/raw fields -> ImportRun -> extract/parent/mapping evidence; then follow the selected WeatherSelectionDecision back to that same candidate. Increment B now combines those reviewed station choices as described below. The [README](../README.md#review-weather-station-hour-choices-w3-increment-a) supplies review syntax. The isolated tests in [test_weather_selection.py](../gridforecast/tests/test_weather_selection.py) exercise synthetic review authorization; they do not approve the ordinary database.

### Reviewed station choices to an hourly proxy

`build_weather_proxies()` in [weather_proxies.py](../gridforecast/weather_proxies.py) calls A's read-only snapshot and requires a current selected/excluded decision for every station/hour. `_definition()` verifies or creates the three versioned primary memberships and original HOMR artifact links. `_inputs()` records the exact decision/source/configuration identities. `_projection()` applies `proxy_value()` to each hour's selected integer-tenths temperatures and constructs coverage/exclusion summaries.

`_write_graph()` saves StationHour rows referencing the review event and candidate, AuthorityWeatherHour rows for every expected authority hour, and WeatherContributor links for available points. Missing proxies retain NULL values and constituent evidence. `_verify_graph()` compares every retained row with freshly derived fields; matching reuse writes nothing. A changed review creates a separate run, preserving old results. Missing/stale/unresolved review or corrupt rows stop without repair. All creation happens in one transaction; the command rejects an enclosing transaction before writing.

Exact units matter: tenths `278 + 228 + 278` give numerator `784` and denominator `30`, representing Celsius `784/30`. `temperature_c` exposes that as a Fraction. Each effective station weight is `1/3`; with two stations it is `1/2`. With fewer than two stations, temperature and effective weights are NULL, including when one observed point remains traceable. `current_weather_proxy_run()` checks current source/review/configuration and graph integrity before returning a run; it does not choose an old result simply because its creation time is latest.

After preparing the reviewed database, trace the actual anchor with this read-only ORM example:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityWeatherHour, WeatherContributor
from gridforecast.weather_proxies import current_weather_proxy_run

run, status = current_weather_proxy_run()
print(status)
if run is not None:
    hour = AuthorityWeatherHour.objects.get(
        run=run, authority_hour__interval_start_utc=datetime(2025, 7, 7, tzinfo=UTC),
    )
    print(hour.temperature_numerator, hour.temperature_denominator, hour.temperature_c)
    for contributor in WeatherContributor.objects.filter(authority_weather_hour=hour).select_related(
        "station_hour__candidate__source_record", "station_hour__review_decision",
    ):
        slot = contributor.station_hour
        print(slot.review_decision_id, slot.candidate.observed_at_utc)
        print(slot.candidate.source_record.locator)
```

Always supply the verified run in analytical queries; historical runs can repeat the same hour. To debug a missing proxy, inspect selected station count, StationHour exclusion reasons and underlying reviewed diagnostics. Changes to an approved minimum/QC/weight policy need a separately reviewed decision; debugging a fixture does not authorize changing policy. [Proxy tests](../gridforecast/tests/test_weather_proxies.py) cover exact thirds, missingness, atomicity, corruption and the authentic trace. The reliability service consumes one verified run, and the page displays its saved context.

`python manage.py import_eia_slice --help` shows options without importing. Actual preparation commands and review instructions are in [the README](../README.md). Export is inspection; it does not approve evidence. This initial workflow blocks missing candidates, alternatives, issues or unrelated prior decisions rather than resolving them automatically ([ADR-0028](decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md)).

Inside the importer, `read_package()` verifies package consistency; `package_rows()` yields raw evidence and canonical starts. `_load_or_verify()` calls `register_candidate()` in [ingestion/electricity.py](../gridforecast/ingestion/electricity.py). `parse_whole_mw()` keeps integral values exact, rejects unsupported fractions and preserves missingness as issues rather than zeros.

`transaction.atomic()` commits a block together or rolls it back on failure. The importer records run/provenance separately from its atomic data load so failure can remain inspectable. Identical successful imports verify/reuse retained evidence; pending/failed runs stop for inspection. Details belong in [ADR-0027](decisions/pr-phase1-eia-import/0027-eia-import-execution.md) and [import tests](../gridforecast/tests/test_eia_import.py). For full-study reviewer startup, `python manage.py review_demo` ([preparation.py](../gridforecast/preparation.py)) orchestrates all 12 study stages once into `db.study.sqlite3` on cold start and verifies the persisted `PreparationState` fingerprint in under 1 second before calling `runserver` on warm launches.

### Selected pairs to persisted analysis

[AnalysisRun](../gridforecast/models/analysis.py) is one table with protected authority/weather-run relationships, scope and versioned JSON manifests. `input_evidence` freezes the exact candidate/review/source choices, including exclusions; `results` freezes 168 hourly entries and two sample summaries. JSON references are checked by the service, while protected foreign keys, unique run identity and ordered interval constraints also apply in SQLite.

The thin `analyze_reliability_slice` command calls `build_reliability_slice()` in [reliability.py](../gridforecast/reliability.py). `gather_inputs()` checks the complete UTC spine and obtains one verified current weather run. It loads D and DF candidates, quality issues and decisions in batches keyed by series and hour. `_family()` applies the same latest-decision, evidence and import-status rules used by the single-hour `current_selection()` helper. Applicable quality issues can exclude the chosen source. A reviewed conflict leaves the explicit choice eligible.

`paired_error(actual, forecast)` returns forecast minus actual and its absolute value. `summarize_pairs()` retains integer sums and exact fractions for MAE, bias and WAPE. `calculate_results()` separates eligible electricity pairs from the subset also having weather. A missing temperature affects only the latter sample. No averaging across missing hours or zero-filling occurs.

The build validates and commits one complete run atomically. An identical explicit build recalculates and verifies exact reuse. Changed inputs create a separate run. `current_reliability_run()` compares the live evidence with the saved run and checks its frozen references and digests before the selector can use the results. The weather lookup verifies the NOAA file hashes against the saved import identities, checks the live report payload fingerprints and decision identities, and compares the persisted station and contributor links in batches. Full PSV parsing and source-to-database comparison still run during explicit preparation. Each request reads fresh evidence. See the [README commands](../README.md#prepare-persisted-paired-error-analysis) and [reliability tests](../gridforecast/tests/test_reliability.py).

To trace one retained result after preparation:

```python
from gridforecast.reliability import current_reliability_run
run, reason = current_reliability_run()
if run is not None:
    hour_result = run.results["rows"][0]
    reviewed_inputs = run.input_evidence["entries"][0]
    print(hour_result["actual_mw"], hour_result["forecast_mw"], hour_result["error_mw"])
    print(reviewed_inputs["D"]["latest_decision"]["id"])
    print(hour_result["weather"]["temperature_numerator"], hour_result["weather"]["temperature_denominator"])
```

Continue from the candidate source_record_id to SourceRecord/ImportRun/SourceArtifact and its original locator/retrieval evidence. The page's "Trace this hour" control links to these source records and the weather contributors.

## 6. HTTP request lifecycle

Browser → Django middleware → [config/urls.py](../config/urls.py) → [views.py](../gridforecast/views.py) (`@require_safe`, rejecting non-GET/HEAD with `405`) → [selectors.py](../gridforecast/selectors.py) → server-rendered HTML template or Matplotlib PNG response.

- **Dashboard mode dispatch (`GRIDFORECAST_DASHBOARD_MODE`):**
  - Default `config.settings` sets `GRIDFORECAST_DASHBOARD_MODE = "slice"`: `reliability_results()` runs `reliability_page()` → `current_reliability_run()` → [reliability.html](../gridforecast/templates/gridforecast/reliability.html) (preserving the 168-hour SWPP Phase 1 verification path untouched).
  - Study `config.study_settings` sets `GRIDFORECAST_DASHBOARD_MODE = "study"`: `reliability_results()` runs `study_dashboard_page(request.GET)` → [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html).
- **Study dashboard, charts, and `/trace/` flow:**
  - `validate_http_filter_params()` validates GET keys and allow-listed values (`authority`, `month`, `date_from`, `date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`) strictly before querying SQLite (`400` with escaped error feedback on invalid params or unknown/repeated keys; zero silent coercion).
  - Within `transaction.atomic()`, selectors call `current_study_reliability_runs(verify_live_inputs=False)` (`study_reliability.py`) to verify `AnalysisRun` digests, `WeatherProxyRun` identity, `AnalysisHour` SQL sums, and immutable-table `(count, max_id)` watermarks in milliseconds (`503` on missing/stale/corrupt/development DB without fallback or writes).
  - `query_study_reliability()` aggregates `AnalysisHour` rows in SQL/Python while keeping per-authority **Available** metrics strictly separate from **Cross-Authority UTC Common Hours**, then passes the payload either to [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html) (side-by-side KPIs, breakdowns, top-25 errors, failed ADR-0009 gates, caveats) or to `render_reliability_chart()` in [charts.py](../gridforecast/charts.py) (`/charts/<slug>.png` using thread-safe `Figure` + `FigureCanvasAgg`, `Content-Type: image/png`, zero JS libraries).
  - `/trace/` and `/trace/<authority>/<YYYY-MM-DDTHH:00:00Z>/` invoke `hour_trace_lookup_page()` / `hour_trace_page()` to load one `AnalysisHour` plus batched D/DF candidates, `SelectionDecision`s, `QualityIssue`s, all primary `StationHour`s / `WeatherContributor`s (including excluded stations), `SourceRecord`s, `ImportRun`s, `SourceArtifact`s, and `SourceRetrieval`s into [hour_trace.html](../gridforecast/templates/gridforecast/hour_trace.html) without multiplying hourly rows.

`display_fraction()` converts exact integer rational fractions (`{"numerator", "denominator"}`) to two decimal places using decimal half-up rounding for display only. Missing values stay missing (`Unavailable`), real zeros display as `0.00`, expandable `<details>` retain exact fractions, and Django autoescaping protects every source string and URL (`|safe` is never used).

When debugging, follow the route (`config/urls.py`), view dispatch, selector status (`400`/`404`/`503`/`200`), and template in that order. [test_slice.py](../gridforecast/tests/test_slice.py) tests the default slice mode, while [test_study_dashboard.py](../gridforecast/tests/test_study_dashboard.py) uses `@override_settings(GRIDFORECAST_DASHBOARD_MODE="study")` alongside `SqlWriteBlocker` to verify HTTP responses, filter validation, PNG signatures, `/trace/` lineage, escaping, and zero SQLite writes.

## 7. Source-to-screen trace: SWPP July 7, 2025

This authentic [development package](../data/development/eia-swpp-2025-07-07_2025-07-14/README.md) contains 168 expected SWPP intervals, not the full three-authority year. Its first record anchors the trace:

| Stage | Concrete record or operation |
|---|---|
| Source | EIA July–December BALANCE parent logical record **216567**; locator `eia930-balance-csv-v1:parent-record:216567`. |
| Saved evidence | `balance.csv.gz` retains original selected row bytes; `records.json` maps parent/extract records and hashes; `retrieval.json` retains official acquisition evidence. |
| Time parsing | `interval_start()` converts raw `07/07/2025 1:00:00 AM` UTC ending to **2025-07-07T00:00Z**. The original label remains in `SourceRecord.raw_payload`. |
| SQLite | `import_slice()` retains the raw row and registers D=**43,926 MW** and DF=**46,798 MW** as separate candidates for the same authority-hour. |
| Selection | Explicit review records `SelectionDecision` events; `current_selection()` can then return each candidate if its evidence is still current. |
| Persisted analysis | `build_reliability_slice()` calculates forecast minus actual = **+2,872 MW**, retains the exact hourly error and sample summaries in AnalysisRun, and links the verified weather context. |
| Django interface | `/` calls `reliability_results()` → `reliability_page()` → `current_reliability_run()`. The selector passes saved values to the template; the anchor row displays 43926, 46798 and 2872 MW. Expand "Trace this hour" for exact weather and candidate/source links. |

Provenance follows candidate → `SourceRecord` → `ImportRun` → extract `SourceArtifact`. The configuration/locator manifest links that extract to the separate parent artifact and its `SourceRetrieval` URL/time. Content identity, acquisition and transformation are distinct; hashes identify bytes, not historical forecast issue times. See [ADRs 0022/0023](decisions/pr-phase1-task-b-provenance/README.md) and [ADR-0026](decisions/pr-phase1-eia-import/0026-eia-balance-csv-contract.md).

After importing and explicitly reviewing the week in **your** database, this shell example traces its selected anchor without assuming primary-key values:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour, SeriesDefinition
from gridforecast.selection import current_selection

hour = AuthorityHour.objects.get(
    authority__code="SWPP",
    interval_start_utc=datetime(2025, 7, 7, tzinfo=UTC),
)
for product in ("D", "DF"):
    series = SeriesDefinition.objects.get(authority=hour.authority, product=product)
    candidate, reason = current_selection(series=series, authority_hour=hour)
    print(product, reason)
    if candidate is not None:
        record = candidate.source_record
        print(candidate.value_mw, record.locator)
        print(record.raw_payload["UTC Time at End of Hour"])
```

Without import, `get()` raises `DoesNotExist`; without review, the service reports `no_decision`. The [authentic selection test](../gridforecast/tests/test_initial_selection.py) exercises this anchor and replay in an isolated test database. It does not establish this machine's ordinary database contents or a completed browser path. Archived DF may contain revisions; the target hour is not verified as-issued timing.

## 8. Common Modifications

These are instructions for future approved changes; no schema or application change is made by this guide. Run commands from `prototype/` after the README's environment setup.

| Change | Where and how | Verification to run |
|---|---|---|
| Add a model field | For an approved optional analyst note on `Authority`, add a field such as `analyst_note = models.CharField(max_length=200, blank=True, default="")` in [authorities.py](../gridforecast/models/authorities.py). This field does not exist today. Decide how existing rows receive values; generate and inspect the migration before applying it. | Add field/default/validation coverage in [test_authority_spine.py](../gridforecast/tests/test_authority_spine.py); run `python manage.py makemigrations gridforecast`, inspect `python manage.py migrate --plan`, then `python manage.py migrate` against the intended local database. Run the test module and the drift check below. |
| Modify an ORM filter | Change the bounded query in `_hours()` in [eia_import.py](../gridforecast/ingestion/eia_import.py) only when the input scope permits it. For practice, change the read-only shell query above to one day's `[start, end)` bounds. A different import window also affects package scope and review assumptions; changing one filter alone is insufficient. | Run `python manage.py test gridforecast.tests.test_authority_spine gridforecast.tests.test_eia_import gridforecast.tests.test_initial_selection`; check included/excluded boundaries and missing hours. |
| Change a forecast-error calculation | `paired_error()` and `summarize_pairs()` in [reliability.py](../gridforecast/reliability.py) define the calculation; `calculate_results()` applies the sample masks. Edit tests first for an approved behavior change. The forecast-minus-actual sign is governed by ADRs 0012/0037; changed methodology also needs an algorithm/configuration version so old evidence is retained. | Run `python manage.py test gridforecast.tests.test_reliability`; check hand-calculated metrics, missing/zero denominators, historical runs and exact reuse. |
| Add or modify page or chart information | For study dashboard layout/labels, edit [study_dashboard.html](../gridforecast/templates/gridforecast/study_dashboard.html) or [hour_trace.html](../gridforecast/templates/gridforecast/hour_trace.html); for chart visual formatting, edit [charts.py](../gridforecast/charts.py); for new context fields, project them in [selectors.py](../gridforecast/selectors.py) using read-only queries inside `transaction.atomic()`. Keep Phase 1 `reliability_page()` and `display_fraction()` rounding behavior intact unless explicitly changing policy. | Run `python manage.py test gridforecast.tests.test_study_dashboard gridforecast.tests.test_slice`; check `200`/`400`/`404`/`503`/`405` codes, PNG signatures, autoescaping, and zero SQL writes. |

After a model change, run `python manage.py makemigrations --check --dry-run` to catch unrecorded schema changes. For a complete existing regression check, use `python manage.py test gridforecast.tests`; tests use a separate database. These are suggested commands, not results of this documentation edit.

## 9. What I Should Be Able to Explain

1. What happens between `manage.py` and a registered `gridforecast` model, and why does registration not create tables?
2. How does `AuthorityHour.authority` become a database relationship, and why is UTC part of the unique key?
3. Which checks run in `full_clean()`, and which still protect the database when it is bypassed?
4. How would I restrict the ORM example to one day and distinguish expected hours from selected demand coverage?
5. How does parent record 216567 become two candidates, and how can I recover its raw label and acquisition evidence?
6. Why does successful import not select observations, and what makes an existing decision stale?
7. How does `/` switch between Phase 1 `slice` and Phase 3 `study` modes, why do invalid GET filters return `400` without touching SQLite, and why do unavailable/stale runs return `503` instead of rebuilding automatically?
8. Why does the study dashboard separate per-authority **Available** metrics from **Cross-Authority UTC Common Hours** rather than matching on `local_hour`, and how does `/trace/` display both selected contributors and excluded primary stations without multiplying hourly demand rows?

Use these for separate interactive practice. Implementation history, actual verification and review evidence remain in [AI_LOG.md](../../AI_LOG.md), task plans and ADRs; this guide does not certify developer understanding.
