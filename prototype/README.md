# GridForecast Prototype

GridForecast's approved purpose is retrospective archived-forecast reliability across **SWPP**, **MISO**, and **ERCO** for **2025**, paired with NOAA GHCNh observed-temperature regional proxies and a separate qualified regression benchmark (`SS -> DM -> BA -> SS`). This replaces the historical proposal's SPP-only prospective emphasis; see the [instructor greenlight](../feedback/proposal-addendum-2026-11-07.md) and [approved design](docs/PHASE0_DESIGN.md).

## Integrated Areas, Failure Boundaries & Tool Approvals

- **Software Systems (`SS`):** Verifies frozen source packages, orchestrates the 12-stage idempotent `review_demo` pipeline, enforces local loopback and input boundaries, and renders read-only Django views, Matplotlib `Agg` PNG charts, and `/trace/` lineage. *Without `SS`, the system cannot acquire/verify inputs or present results interactively to the analyst.*
- **Data Management (`DM`):** Normalizes EIA UTC hour-ending labels (`-1h`) onto an independent UTC `AuthorityHour` spine (`America/Chicago` DST for `SWPP`/`ERCO` vs. fixed `UTC-05:00` for `MISO`), enforces natural keys and `CheckConstraint`s across `30` SQLite models, records 5-state explicit selections, and builds primary-station weather proxies with `zero_duplication_verified=True`. *Without `DM`, analysis would suffer from clock collisions, unvalidated gaps, silent revisions, or multiplied joins.*
- **Business Analytics (`BA`):** Computes `MAE`, signed bias (`DF - D`), and `WAPE` across Available vs. Cross-Authority UTC Common Hours, enforces `+48h` grid / `+24h` weather origin-availability checks (including closer `D(t-96h)` and `WeatherProxy(t-72h)` lags), and evaluates fixed-fit August 31 comparators (`17`-feature OLS, `15`-feature Ridge with train-only CV, `15`-feature HuberRegressor omitting `annual_sin`/`annual_cos`, `18`-feature Quantile `ΔD` with train-only CV, and `18`-feature HistGBR `ΔD` predicting weekly residual demand `ΔD_t = D_t - D_{t-168}`) against the 168-hour seasonal-naive baseline (`Retrospective under availability assumptions`). *Without `BA`, the system could store raw observations but could not identify where archived forecasts fail or benchmark predictive models.*
- **Networking & Cybersecurity (`CN`):** Enforces `127.0.0.1`/`localhost` binding, required environment `DJANGO_SECRET_KEY`, allow-listed GET validation (`HTTP 400`), and SHA-256 package/database fingerprint checks in the local prototype; multi-user authentication, TLS, segmented PostgreSQL access, and continuous monitoring remain documented one-year projections.
- **Tool Approvals:** **Django** and **SQLite** were explicitly approved by the instructor in [feedback/proposal.md](../feedback/proposal.md); all remaining libraries in [requirements.txt](requirements.txt) are standard Python packages ([ADR-0013](docs/decisions/pr-phase0-design/0013-python-dependencies.md)).

## Prerequisites

- Python **3.12** (with `venv`, `pip`, and SQLite support) and Git.
- Internet access for initial PyPI package installation only (study data verification, import, analysis, and serving run offline).
- Exact pinned package versions live in [requirements.txt](requirements.txt) ([ADR-0013](docs/decisions/pr-phase0-design/0013-python-dependencies.md)).

## Reviewer Quickstart (`python manage.py review_demo`)

Start at the root of your clone and run the block for your operating system. Its first command enters `prototype/`. Run subsequent commands in this README from that directory. The final quickstart command, `review_demo`, prepares and serves the full 2025 study. [ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) and [ADR-0059](docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md) describe startup and reuse.

### Windows PowerShell

```powershell
Set-Location prototype
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
$env:DJANGO_SECRET_KEY = (.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))")
.\.venv\Scripts\python.exe manage.py review_demo
```

If `py` is unavailable, invoke your installed Python 3.12 executable directly (for example, `& 'C:\path\to\Python312\python.exe' -m venv .venv`).

### macOS / Linux

```sh
cd prototype
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
export DJANGO_SECRET_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
.venv/bin/python manage.py review_demo
```

On Linux, install your distribution's `python3.12-venv` package if `venv` creation reports it missing. Fresh-clone startup has been verified across Windows, macOS, and Linux.

### Cold Preparation vs. Warm Reuse

- **Zero-flag study dispatch:** [manage.py](manage.py) defaults `DJANGO_SECRET_KEY`/`DJANGO_SETTINGS_MODULE` dispatch so invoking `review_demo` without `--settings` uses `config.study_settings` (`db.study.sqlite3`), leaving `config.settings` (`db.sqlite3`) and automated tests untouched; both configurations set `GRIDFORECAST_DASHBOARD_MODE = "study"` following [ADR-0062](docs/decisions/pr-retire-phase1-slice/0062-retire-phase1-development-slice.md).
- **Cold start / upgrade recovery (`db.study.sqlite3`):** Verifies the frozen EIA-2025 and NOAA-2025 packages offline, applies migrations `0001_initial`–`0025_availability_check_demand_quality`, executes or refreshes the 12 idempotent study stages, persists `PreparationState` (`sequence=3`, SHA-256 fingerprint), and serves `http://127.0.0.1:8000/`.
  - *Measured Linux CachyOS benchmarks (`Python 3.14.10`, ADR-0065 recovery `--prepare-new-run`):* **`259.234s`** internal (`259,234 ms`, `build_study_reliability` = `9,612 ms`, `evaluate_study_quality` = `4,807 ms`, `build_study_modeling` = `67,122 ms`), producing a **`1,403,441,152`-byte (`1,338.43 MiB`)** `db.study.sqlite3` with `3` authorities (`SWPP`, `MISO`, `ERCO`), `28,512` `AuthorityHour` rows (`26,280` 2025 + `2,232` Dec 2024 warm-up), `26,280` `AnalysisHour` rows (`695` `SWPP` demand-anomaly flags), `26,280` active `v4` `AvailabilityCheck` rows, `46,938` active `v4` `Prediction` rows (`6 x 7,823`), and `3` `PreparationState` records (`sequence=3` active). *(Earlier Linux ADR-0064 build: `219.547s`, `1,342,898,176` bytes; ADR-0061 build: `247.563s`, `1,360,326,656` bytes; ADR-0060 build: `366.790s`, `1,298,857,984` bytes; pre-ADR-0060 Windows `Python 3.12.14` cold build: `451.087s` wall-clock, `1,293,799,424` bytes.)*
- **Warm start (subsequent launches):** Verifies zero pending migrations, disk SHA-256 digests, configuration digests, run IDs, and `(count, max_id)` watermarks with **zero** reimport, recomputation, or model refitting, then serves immediately.
  - *Measured Linux warm check (`--verify-only`, ADR-0065):* **`716 ms`** internal, preserving bit-for-bit identical `db.study.sqlite3` (`SHA-256: ec4c4dbc8b4f070f9b1646b60b5928b8966c5db147733eac65aa67d13fe50d50`). *(Earlier Linux ADR-0064 warm check: `644 ms`; ADR-0061: `762 ms`; ADR-0060: `738 ms`; pre-ADR-0060 Windows warm benchmarks: `1.618s` wall-clock / `917 ms` internal / `85.68 MiB` RSS.)*
- **Fail-closed invalid-state handling:** Incomplete (`in_progress`), `failed`, untracked, slice, missing-source, stale-schema/config, or corrupt-watermark databases stop with an actionable `CommandError` without deleting `db.study.sqlite3`, falling back to a sample, or downloading upstream data.
- **CLI flags:** `--addrport 127.0.0.1:8000` (strictly loopback `127.0.0.1:<port>` or `localhost:<port>` per [ADR-0014](docs/decisions/pr-phase0-design/0014-local-security.md)), `--no-server`, `--verify-only`, and `--prepare-new-run`.

## Local Application Endpoints

Open `http://127.0.0.1:8000/` while `review_demo` (or `runserver --settings=config.study_settings`) is running:

- `/` — Three-authority 2025 reliability dashboard with allow-listed GET filters (`authority`, `month`, `date_from`/`date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`, `demand_quality`), side-by-side **Available** vs. **Cross-Authority UTC Common Hour** KPIs, breakdowns, top-25 highest-error hours (defaulting to `demand_quality=clean` with `all`/`flagged` views per [ADR-0064](docs/decisions/pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md)), failed ADR-0009 gates, and caveats.
- `/charts/monthly_error.png`, `/charts/diurnal_profile.png`, `/charts/temp_regime.png` — Server-rendered Matplotlib `Agg` PNG charts matching the active GET filters.
- `/trace/` and `/trace/<authority>/<YYYY-MM-DDTHH:00:00Z>/` — Single-hour candidate, selection, weather contributor, and raw source-record lineage.
- `/models/` — Phase 4 fixed-fit August 31 OLS (17f), Ridge (15f), HuberRegressor (15f), Quantile `ΔD` (18f), and HistGBR `ΔD` (18f) vs. elapsed-168h seasonal-naive baseline evaluation with causal reported-demand anomaly filtering (`Demand-Anomaly Excl.` + unfiltered-evaluation sensitivity disclosure per [ADR-0065](docs/decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md)) labeled **Retrospective under availability assumptions**.

All HTTP endpoints are read-only (`@require_safe`) and never import, approve, calculate, or write data. Invalid GET parameters return **HTTP 400**; unprepared, stale, or unverifiable study databases return **HTTP 503**.

## Configuration & Local Security

- **`DJANGO_SECRET_KEY`:** Required and must not be blank; set it in each new shell and never echo or commit it. [.env.example](.env.example) documents environment variables only (no `.env` auto-loading or `python-dotenv` dependency).
- **`EIA_API_KEY`:** Optional; required only for opt-in `manage.py fetch_eia_api` ([ADR-0063](docs/decisions/pr-api-data-ingest/0063-api-data-ingestion.md)), never for `review_demo`, offline `import_*`, or tests. Set it in your shell only when fetching and never echo or commit it; `api_key` parameters are stripped/redacted from persisted URLs, manifests, sidecars, and errors.
- **`DJANGO_DEBUG`:** Defaults to `False`; set `DJANGO_DEBUG=1` only when local diagnostic error pages are needed.
- **Local-only server & host checks:** `ALLOWED_HOSTS` restricts HTTP hosts to `127.0.0.1` and `localhost`. Stop the local development server with `Ctrl+C`; it is not a production deployment.
- **Database & templates:** Migrations `0001_initial` through `0025_availability_check_demand_quality` seed no source, authority, or observation rows, create no auth/admin/session tables, and retain Django's default template autoescaping.
- **Separate SQLite files:** `config.study_settings` writes to `db.study.sqlite3` (full 2025 study), while `config.settings` targets `db.sqlite3` for default management commands (retired Phase 1 development slice removed under [ADR-0062](docs/decisions/pr-retire-phase1-slice/0062-retire-phase1-development-slice.md)). `.venv`, `*.sqlite3*`, `.env`, and Python/test caches are gitignored.

## Data Sources & Reproducibility

Committed frozen offline packages preserve source bytes, hashes, retrieval metadata, and original record locators ([ADR-0017](docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0050](docs/decisions/pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md), [ADR-0055](docs/decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), [ADR-0056](docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)):

| Dataset & Path | Producer & Terms of Use | Date Obtained (UTC) | Transformations Between Source & Repository |
|---|---|---|---|
| [data/study/eia-2025/](data/study/eia-2025/README.md) | U.S. Energy Information Administration (Form EIA-930 six-month `BALANCE`/`INTERCHANGE` CSVs + `SWPP`/`MISO`/`ERCO` hourly workbooks); public federal data under [EIA reuse/attribution terms](https://www.eia.gov/about/copyrights_reuse.php) | `2026-10-27` | Filtered to `SWPP`, `MISO`, and `ERCO` over `[2024-12-01T00:00Z, 2026-01-01T00:00Z)` (`26,280` target + `2,232` warm-up hours); preserved original CSV headers/row bytes in `.csv.gz` + parent `.locators.csv.gz` and sparse workbook `.cells.jsonl.gz` (supplying Dec 2024 warm-up and 17 leading Jan 1 UTC hours); shifted UTC hour-ending `-1h` to interval starts on SQLite import (`TI` 7-field `raw_payload` + `raw_row_sha256`), with zero interpolation or auto-selection. |
| [data/study/noaa-2025/](data/study/noaa-2025/README.md) | NOAA/NCEI Global Historical Climatology Network - Hourly (`GHCNh v1.1` PSVs + HOMR station-identity JSON); `CC0-1.0` public reuse with NOAA subset/access-date attribution | `2026-10-27` (`26` `2024`/`2025` PSVs; `3` SWPP 2025 PSVs re-verified byte-identical `2026-11-17`), `2026-11-17` (`3` SWPP HOMRs), `2026-11-20` (`10` MISO/ERCO/backup HOMRs) | Cropped to `[2024-12-01T00:00Z, 2026-01-01T00:00Z)` (`184,807` raw reports across `10` primary + `3` backup stations) retaining all `329` PSV columns, exact Celsius strings, QC codes, and UTC observation minutes in `.psv.gz` + `.locators.csv.gz` + `.homr.json.gz`; projected `13` validated fields + `raw_sha256` and exact integer tenths `°C` on SQLite import without rounding. |
| [data/study/review_approvals.json](data/study/review_approvals.json) | Developer-reviewed GridForecast 5-state selection manifest ([ADR-0055](docs/decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), [ADR-0056](docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)); internal provenance artifact | `2026-11-20` *(recorded)* | Binds streaming SHA-256 digests for `543,685` EIA selections and `123,552` NOAA station-hour decisions while keeping reported blanks and pre-June `SIKE` absent hours undecided. |

**Synthetic Data Disclosure:** `prototype/data/` contains **zero synthetic data**; all study datasets are authentic frozen extracts of official EIA-930 and NOAA GHCNh/HOMR records. Synthetic observations exist **only** as programmatic in-memory and temporary-directory test fixtures inside `prototype/gridforecast/tests/` running against Django's isolated test database.

### Verify or Rebuild Frozen Packages Offline

From `prototype/` (use `.venv/bin/python` on macOS/Linux):

```powershell
.\.venv\Scripts\python.exe manage.py verify_eia_study
.\.venv\Scripts\python.exe manage.py verify_noaa_study
.\.venv\Scripts\python.exe manage.py build_eia_study --source-dir PATH_TO_SAVED_EIA_PARENTS --output-dir PATH_TO_OUTPUT_DIR
.\.venv\Scripts\python.exe manage.py build_noaa_study --psv-dir PATH_TO_26_PSVS --homr-dir PATH_TO_SWPP_HOMR --homr-dir PATH_TO_OTHER_10_HOMR --output-dir PATH_TO_OUTPUT_DIR
```

Upstream revisions with differing hashes stop package rebuilds rather than silently substituting changed source vintages.

### Run the Study Stages Individually

The commands below build the study results stage by stage and serve them with `runserver`. Only `review_demo` records the completed run in `PreparationState`. If you prepare a fresh database using the individual commands, a later `review_demo` launch stops with `untracked_database` because that record is missing.

To prepare a reviewer database now and serve it later, append `--no-server` to the final quickstart command for your operating system. On your next launch, run the original command to verify and serve the saved results.

```powershell
.\.venv\Scripts\python.exe manage.py migrate --settings=config.study_settings --noinput
.\.venv\Scripts\python.exe manage.py import_eia_study_demand --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_eia_study_generation --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_eia_study_fuel_generation --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_eia_study_total_interchange --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_eia_study_bilateral_interchange --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py apply_eia_study_selection --settings=config.study_settings --apply-approval data/study/review_approvals.json --cohort all
.\.venv\Scripts\python.exe manage.py import_noaa_study --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py apply_noaa_study_selection --settings=config.study_settings --apply-approval data/study/review_approvals.json
.\.venv\Scripts\python.exe manage.py build_study_weather_proxies --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py generate_study_quality_report --settings=config.study_settings --output-markdown reports/ingestion_summary.md --overwrite
.\.venv\Scripts\python.exe manage.py analyze_study_reliability --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py run_study_modeling --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py runserver --settings=config.study_settings 127.0.0.1:8000
```

## Verification & Tests

From `prototype/`, after creating `.venv` and setting `DJANGO_SECRET_KEY` (use `.venv/bin/python` on macOS/Linux):

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py check --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test gridforecast.tests
```

The full automated suite (`368` tests verified on macOS `Python 3.12.16` in `60.058s` under [ADR-0066](docs/decisions/pr-api-downstream-pipeline/0066-api-downstream-pipeline.md), up from `356` under [ADR-0065](docs/decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md)) runs against an isolated test database and does not modify `db.sqlite3`, `db.study.sqlite3`, or `db.api.sqlite3`.

### Opt-In API Data Ingestion & Downstream Pipeline (ADR-0063, ADR-0066)

`review_demo` and the graded 2025 study remain strictly offline and unchanged. For selective UTC windows or post-2025/multi-year retrieval into a separate SQLite database (`config.api_settings` → `db.api.sqlite3` with `GRIDFORECAST_WINDOW_MODE = "dynamic"`), use the offline-verified workflow under [ADR-0063](docs/decisions/pr-api-data-ingest/0063-api-data-ingestion.md) and [ADR-0066](docs/decisions/pr-api-downstream-pipeline/0066-api-downstream-pipeline.md):

1. **Fetch to gitignored `data/api_cache/`:** `manage.py fetch_eia_api --start-utc YYYY-MM-DDTHH:00:00Z --end-utc YYYY-MM-DDTHH:00:00Z` (requires `EIA_API_KEY` in the shell environment) and `manage.py fetch_noaa_ghcnh --start-utc ... --end-utc ...`.
2. **Offline verify & non-selecting import:** `manage.py import_eia_api --settings=config.api_settings --bundle-dir PATH` and `manage.py import_noaa_api --settings=config.api_settings --bundle-dir PATH` (both reject `PreparationState`-tracked `db.study.sqlite3` databases and create `0` selection decisions).
3. **Explicit two-step selection review & apply:** `manage.py review_api_selection --settings=config.api_settings --start-utc ... --end-utc ... --output review.json` writes a SHA-256 manifest, then `manage.py apply_api_selection --settings=config.api_settings --apply-approval review.json --reviewer <NAME> --reason <REASON>` re-verifies live evidence and applies `SelectionDecision` / `WeatherSelectionDecision` rows atomically.
4. **Proxies, reliability, modeling & serving:** `manage.py build_api_weather_proxies --settings=config.api_settings --start-utc ... --end-utc ...`, `manage.py analyze_study_reliability --settings=config.api_settings --api-mode --start-utc ... --end-utc ...`, `manage.py run_study_modeling --settings=config.api_settings --api-mode --start-utc ... --end-utc ... --fit-cutoff-utc ... --validation-start-utc ... --holdout-start-utc ...`, and `manage.py runserver --settings=config.api_settings 127.0.0.1:8000` (or orchestrate steps 2–4 with `manage.py run_api_pipeline --settings=config.api_settings`, which stops before selection apply until `--apply-approval` is supplied).

## Analytical Findings & Honest Limitations

- **Data coverage & quality ([reports/ingestion_summary.md](reports/ingestion_summary.md)):** `16` disclosed failed [ADR-0009](docs/decisions/pr-phase0-design/0009-quality-gates.md) gates and `65` contiguous `>24h` gaps remain transparently retained without interpolation or zero-filling (including `ERCO` Dec 2025 `D`/`DF` at `93.55%` and `KMAF` Oct 2025 at `83.47%`). Under [ADR-0064](docs/decisions/pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md), post-selection demand diagnostics flag `695` `SWPP` hours (`18` stale runs `>=6h` totaling `694` hrs + `1` Tukey extreme outlier at `2025-06-21T09:00:00Z`, `D=1,505 MW`; `0` `MISO`/`ERCO`).
- **Forecast reliability:** Reported side-by-side across available paired hours (`SWPP` `8,041` clean / `8,736` raw, `MISO` `8,737`, `ERCO` `8,688`) and cross-authority UTC common hours (`7,946` clean / `8,641` raw paired; `7,924` clean / `8,619` raw weather-matched), defaulting `/` to `demand_quality=clean` (`SWPP` MAE `2,556.10 MW` clean vs. `2,633.40 MW` raw) while preserving `all` and `flagged` views.
- **Regression experiment ([reports/model_evaluation.md](reports/model_evaluation.md)):** Labeled **Retrospective under availability assumptions** (`48h` grid / `24h` weather assumed delays, single Aug 31 fit with `55h` embargo). Under [ADR-0065](docs/decisions/pr-phase4-causal-demand-quality/0065-phase4-causal-demand-anomaly-filtering.md), causal reported-demand anomaly filtering (`<= origin_utc - 49h` stale runs + training-only frozen Tukey `3*IQR` fence) excludes `1,268` train, `306` validation, and `370` holdout hours in `SWPP` (`0` in `MISO`/`ERCO`), yielding `7,823` common evaluated validation+holdout hours. Predicting weekly demand change `ΔD_t = D_t - D_{t-168}` reconstructed via `D_{t-168} + ΔD_hat_t` with closer origin-available lags (`D(t-96h)`, `WeatherProxy(t-72h)`) enables `Quantile ΔD` (`QuantileRegressor`, train-only 5-fold CV) to beat `seasonal_naive_168h` across all six authority-partition cells (lowest MAE on all three validation partitions plus `MISO` holdout), while `HistGBR ΔD` (`HistGradientBoostingRegressor`, MAE loss) achieves the lowest holdout MAE on `SWPP` (`1,765.06 MW` vs. `2,055.09 MW` naive) and `ERCO` (`3,563.77 MW` vs. `3,941.42 MW` naive); side-by-side raw-evaluation sensitivity confirms identical model rankings. ADR-0009 monthly `>=90%` conditional sample gates flagged 8 `SWPP` months (`2025-02`–`2025-07`, `2025-10`, `2025-12`) plus `MISO 2025-08` (`88.84%`) and `ERCO 2025-12` (`77.28%`).
- **Archival & scope caveats:** Archived EIA-930 forecast issue times and release vintages are unverified (archived values may reflect revisions); NOAA airport combinations are unweighted observed regional proxies (not historical weather forecasts or authority-wide measurements); no operationally validated next-day alerts or utility-forecast improvements are claimed; Networking and Cybersecurity (CN) deployment/authentication capabilities remain documented one-year projections.

## Project Documentation

| Document | Purpose |
|---|---|
| [docs/DJANGO_GUIDE.md](docs/DJANGO_GUIDE.md) | Code-grounded walkthrough of models, commands, selectors, views, and common edits |
| [docs/PHASE0_DESIGN.md](docs/PHASE0_DESIGN.md) | Approved architecture, data-integrity rules, and evaluation design |
| [docs/decisions/README.md](docs/decisions/README.md) | Index of Architecture Decision Records (ADRs `0001`–`0066`) |
| [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | Phase roadmap and acceptance criteria |
| [docs/PR_PLAN.md](docs/PR_PLAN.md) | Consolidated PR sequence, measured benchmarks, and schedule |
| [reports/ingestion_summary.md](reports/ingestion_summary.md) | Full-study ADR-0009 quality gates, gaps, and balance residuals |
| [reports/model_evaluation.md](reports/model_evaluation.md) | Phase 4 OLS, Ridge, Huber, Quantile ΔD & HistGBR ΔD vs. 168h seasonal-naive evaluation report |
| [AI_LOG.md](../AI_LOG.md) | Contemporaneous AI tool/model activity, approvals, and verification log |

## AI Use

Two AI coding tools assisted under developer supervision, ADR checkpoints, staged-diff inspection, and comprehension checks recorded in [AI_LOG.md](../AI_LOG.md):

- **Codex (GPT-6):** Phase 0 governance/ADRs (`0001`–`0021`), Phase 1 runtime/schema/provenance/import/selection/weather/slice Django delivery (`ADRs 0022`–`0037`), and early Phase 2 record-family slices (`ADRs 0038`–`0054`).
- **Antigravity (Gemini 4 Neon):** Phase 2 full-study EIA selection/interchange, 13-station NOAA package/selection/proxies, and ADR-0009 quality audit (`ADRs 0055`–`0056`, PRs #37–#40); Phase 3 three-authority reliability engine, dashboard, Matplotlib charts, and `/trace/` lineage (`ADR-0057`, PRs #41–#42); Phase 4 availability ledger, August 31 OLS vs. 168h seasonal-naive evaluation, and `/models/` (`ADR-0058`, PRs #43–#44); Phase 5 `review_demo` persistent startup (`ADR-0059`, PR #45); and this README refresh.
