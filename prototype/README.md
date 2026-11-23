# GridForecast Prototype

GridForecast's approved purpose is retrospective archived-forecast reliability across **SWPP**, **MISO**, and **ERCO** for **2025**, paired with NOAA GHCNh observed-temperature regional proxies and a separate qualified regression benchmark (`SS -> DM -> BA -> SS`). This replaces the historical proposal's SPP-only prospective emphasis; see the [instructor greenlight](../feedback/proposal-addendum-2026-11-07.md) and [approved design](docs/PHASE0_DESIGN.md).

## Prerequisites

- Python **3.12** (with `venv`, `pip`, and SQLite support) and Git.
- Internet access for initial PyPI package installation only (study data verification, import, analysis, and serving run offline).
- Run all commands below from `prototype/` in your clone. Exact pinned package versions live in [requirements.txt](requirements.txt) ([ADR-0013](docs/decisions/pr-phase0-design/0013-python-dependencies.md)).

## Reviewer Quickstart (`python manage.py review_demo`)

Run the full-study 2025 application from `prototype/` with zero extra flags ([ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0059](docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md)):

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

On Linux, install your distribution's `python3.12-venv` package if `venv` creation reports it missing.

*(Honest OS disclosure: clean-clone end-to-end verification was executed on **Windows / Python 3.12.14**; separate-OS **macOS / Linux** clean-clone execution remains unverified.)*

### Cold Preparation vs. Warm Reuse

- **Zero-flag study dispatch:** [manage.py](manage.py) defaults `DJANGO_SETTINGS_MODULE` to `config.study_settings` (`db.study.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "study"`) when invoking `review_demo` without `--settings`, keeping `config.settings` (`db.sqlite3`) and automated tests untouched.
- **Cold start (empty `db.study.sqlite3`):** Verifies the frozen EIA-2025 and NOAA-2025 packages offline, applies migrations `0001_initial`–`0020_preparation_state`, executes all 12 idempotent study stages, persists `PreparationState` (`sequence=1`, SHA-256 fingerprint), and serves `http://127.0.0.1:8000/`.
  - *Measured clean-clone Windows benchmark (`Python 3.12.14`):* **`750.352s`** wall-clock (`748,158 ms` internal), producing a **`1,293,799,424`-byte (`1,233.86 MiB`)** `db.study.sqlite3` with `3` authorities (`SWPP`, `MISO`, `ERCO`), `28,512` `AuthorityHour` rows (`26,280` 2025 + `2,232` Dec 2024 warm-up), `26,280` `AnalysisHour` rows, `26,280` `AvailabilityCheck` rows, `17,182` `Prediction` rows, and `1` completed `PreparationState`.
- **Warm start (subsequent launches):** Verifies zero pending migrations, disk SHA-256 digests, configuration digests, run IDs, and `(count, max_id)` watermarks with **zero** reimport, recomputation, or model refitting, then serves immediately.
  - *Measured clean-clone Windows warm benchmark:* **`747–943 ms`** internal (`2.654s` warm relaunch / `3.776s` post-cold wall-clock; `--verify-only` `785 ms` internal / `2.764s` wall-clock), preserving bit-for-bit identical `db.study.sqlite3`.
- **Fail-closed invalid-state handling:** Incomplete (`in_progress`), `failed`, untracked, slice, missing-source, stale-schema/config, or corrupt-watermark databases stop with an actionable `CommandError` without deleting `db.study.sqlite3`, falling back to a sample, or downloading upstream data.
- **CLI flags:** `--addrport 127.0.0.1:8000` (strictly loopback `127.0.0.1:<port>` or `localhost:<port>` per [ADR-0014](docs/decisions/pr-phase0-design/0014-local-security.md)), `--no-server`, `--verify-only`, and `--prepare-new-run`.

## Local Application Endpoints

Open `http://127.0.0.1:8000/` while `review_demo` (or `runserver --settings=config.study_settings`) is running:

- `/` — Three-authority 2025 reliability dashboard with allow-listed GET filters (`authority`, `month`, `date_from`/`date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`), side-by-side **Available** vs. **Cross-Authority UTC Common Hour** KPIs, breakdowns, top-25 highest-error hours, failed ADR-0009 gates, and caveats.
- `/charts/monthly_error.png`, `/charts/diurnal_profile.png`, `/charts/temp_regime.png` — Server-rendered Matplotlib `Agg` PNG charts matching the active GET filters.
- `/trace/` and `/trace/<authority>/<YYYY-MM-DDTHH:00:00Z>/` — Single-hour candidate, selection, weather contributor, and raw source-record lineage.
- `/models/` — Phase 4 fixed-fit August 31 OLS vs. elapsed-168h seasonal-naive baseline evaluation labeled **Retrospective under availability assumptions**.

All HTTP endpoints are read-only (`@require_safe`) and never import, approve, calculate, or write data. Invalid GET parameters return **HTTP 400**; unprepared, stale, or unverifiable study databases return **HTTP 503**.

## Configuration & Local Security

- **`DJANGO_SECRET_KEY`:** Required and must not be blank; set it in each new shell and never echo or commit it. [.env.example](.env.example) documents environment variables only (no `.env` auto-loading or `python-dotenv` dependency).
- **`DJANGO_DEBUG`:** Defaults to `False`; set `DJANGO_DEBUG=1` only when local diagnostic error pages are needed.
- **Local-only server & host checks:** `ALLOWED_HOSTS` restricts HTTP hosts to `127.0.0.1` and `localhost`. Stop the local development server with `Ctrl+C`; it is not a production deployment.
- **Database & templates:** Migrations `0001_initial` through `0020_preparation_state` seed no source, authority, or observation rows, create no auth/admin/session tables, and retain Django's default template autoescaping.
- **Separate SQLite files:** `config.study_settings` writes to `db.study.sqlite3` (full 2025 study), while `config.settings` writes to `db.sqlite3` (bounded SWPP development week). `.venv`, `*.sqlite3*`, `.env`, and Python/test caches are gitignored.

## Data Sources & Reproducibility

Committed frozen offline packages preserve source bytes, hashes, retrieval metadata, and original record locators ([ADR-0017](docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0050](docs/decisions/pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md), [ADR-0055](docs/decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), [ADR-0056](docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)):

- [data/study/eia-2025/](data/study/eia-2025/README.md) — Frozen 2025 + December 2024 warm-up EIA-930 BALANCE/INTERCHANGE CSV extracts and BA workbook supplements across SWPP, MISO, and ERCO (`26,280` 2025 + `2,232` warm-up expected authority-hours).
- [data/study/noaa-2025/](data/study/noaa-2025/README.md) — Frozen 13-station (`10` primary + `3` backup) GHCNh v1.1 PSV extracts (`184,807` rows) and NCEI HOMR responses with CC0-1.0 attribution.
- [data/study/review_approvals.json](data/study/review_approvals.json) — Reviewed streaming-digest approvals (`543,685` EIA selections + `123,552` NOAA station-hour decisions), leaving verified blanks and declared absent hours undecided.

### Verify or Rebuild Frozen Packages Offline

From `prototype/` (use `.venv/bin/python` on macOS/Linux):

```powershell
.\.venv\Scripts\python.exe manage.py verify_eia_study
.\.venv\Scripts\python.exe manage.py verify_noaa_study
.\.venv\Scripts\python.exe manage.py build_eia_study --source-dir PATH_TO_SAVED_EIA_PARENTS --output-dir PATH_TO_OUTPUT_DIR
.\.venv\Scripts\python.exe manage.py build_noaa_study --psv-dir PATH_TO_26_PSVS --homr-dir PATH_TO_SWPP_HOMR --homr-dir PATH_TO_OTHER_10_HOMR --output-dir PATH_TO_OUTPUT_DIR
```

Upstream revisions with differing hashes stop package rebuilds rather than silently substituting changed source vintages.

### Manual Study Pipeline (Equivalent to `review_demo`)

Every preparation command below is idempotent and reports `"reused": true` on matching replay:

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

### Bounded SWPP Development-Week Mode (`config.settings` / `db.sqlite3`)

The earlier 168-hour July 7–13, 2025 SWPP slice ([EIA BALANCE](data/development/eia-swpp-2025-07-07_2025-07-14/README.md), [EIA INTERCHANGE](data/development/eia-interchange-swpp-2025-07-07_2025-07-14/README.md), [NOAA](data/development/noaa-swpp-2025-07-07_2025-07-14/README.md)) remains supported under default `config.settings` via `migrate --noinput`, `import_*_slice`, `review_*`, `build_weather_proxies`, `analyze_reliability_slice`, and `runserver 127.0.0.1:8000`. Run `python manage.py <command> --help` or see [DJANGO_GUIDE.md](docs/DJANGO_GUIDE.md) for command arguments.

## Verification & Tests

From `prototype/`, after creating `.venv` and setting `DJANGO_SECRET_KEY` (use `.venv/bin/python` on macOS/Linux):

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py check --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test gridforecast.tests
```

The full automated suite (`563` tests verified on Windows) runs against an isolated test database and does not modify `db.sqlite3` or `db.study.sqlite3`.

## Analytical Findings & Honest Limitations

- **Data coverage & quality ([reports/ingestion_summary.md](reports/ingestion_summary.md)):** `16` disclosed failed [ADR-0009](docs/decisions/pr-phase0-design/0009-quality-gates.md) gates and `65` contiguous `>24h` gaps remain transparently retained without interpolation or zero-filling (including `ERCO` Dec 2025 `D`/`DF` at `93.55%` and `KMAF` Oct 2025 at `83.47%`).
- **Forecast reliability:** Reported side-by-side across available paired hours (`SWPP` `8,736`, `MISO` `8,737`, `ERCO` `8,688`) and the matched cross-authority UTC common-hour intersection (`8,641` paired / `8,619` weather-matched).
- **Regression experiment ([reports/model_evaluation.md](reports/model_evaluation.md)):** Labeled **Retrospective under availability assumptions** (`48h` grid / `24h` weather assumed delays, single Aug 31 fixed-fit OLS with `55h` embargo). The `168h` seasonal-naive baseline achieved lower MAE than fixed-fit OLS across all three authorities in both validation (Sep–Oct) and holdout (Nov–Dec), and ADR-0009 monthly `>=90%` conditional sample gates flagged `MISO 2025-08` (`88.84%`) and `ERCO 2025-12` (`83.87%`).
- **Archival & scope caveats:** Archived EIA-930 forecast issue times and release vintages are unverified (archived values may reflect revisions); NOAA airport combinations are unweighted observed regional proxies (not historical weather forecasts or authority-wide measurements); no operationally validated next-day alerts or utility-forecast improvements are claimed; Networking and Cybersecurity (CN) deployment/authentication capabilities remain documented one-year projections.

## Project Documentation

| Document | Purpose |
|---|---|
| [docs/DJANGO_GUIDE.md](docs/DJANGO_GUIDE.md) | Code-grounded walkthrough of models, commands, selectors, views, and common edits |
| [docs/PHASE0_DESIGN.md](docs/PHASE0_DESIGN.md) | Approved architecture, data-integrity rules, and evaluation design |
| [docs/decisions/README.md](docs/decisions/README.md) | Index of Architecture Decision Records (ADRs `0001`–`0059`) |
| [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | Phase roadmap and acceptance criteria |
| [docs/PR_PLAN.md](docs/PR_PLAN.md) | Consolidated PR sequence, measured benchmarks, and schedule |
| [reports/ingestion_summary.md](reports/ingestion_summary.md) | Full-study ADR-0009 quality gates, gaps, and balance residuals |
| [reports/model_evaluation.md](reports/model_evaluation.md) | Phase 4 OLS vs. 168h seasonal-naive evaluation report |
| [AI_LOG.md](../AI_LOG.md) | Contemporaneous AI tool/model activity, approvals, and verification log |

## AI Use

Two AI coding tools assisted under developer supervision, ADR checkpoints, staged-diff inspection, and comprehension checks recorded in [AI_LOG.md](../AI_LOG.md):

- **Codex (GPT-6):** Phase 0 governance/ADRs (`0001`–`0021`), Phase 1 runtime/schema/provenance/import/selection/weather/slice Django delivery (`ADRs 0022`–`0037`), and early Phase 2 record-family slices (`ADRs 0038`–`0054`).
- **Antigravity (Gemini 4 Neon):** Phase 2 full-study EIA selection/interchange, 13-station NOAA package/selection/proxies, and ADR-0009 quality audit (`ADRs 0055`–`0056`, PRs #37–#40); Phase 3 three-authority reliability engine, dashboard, Matplotlib charts, and `/trace/` lineage (`ADR-0057`, PRs #41–#42); Phase 4 availability ledger, August 31 OLS vs. 168h seasonal-naive evaluation, and `/models/` (`ADR-0058`, PRs #43–#44); Phase 5 `review_demo` persistent startup (`ADR-0059`, PR #45); and this README refresh.
