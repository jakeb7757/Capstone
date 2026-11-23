# GridForecast prototype

GridForecast's approved purpose is retrospective archived-forecast reliability across SWPP, MISO, and ERCO for 2025, with NOAA observed-temperature proxies and a separate qualified regression benchmark. This replaces the historical proposal's SPP-only prospective emphasis; see the [instructor greenlight](../feedback/proposal-addendum-2026-11-07.md) and [approved design](docs/PHASE0_DESIGN.md).

## Reviewer Quickstart (`python manage.py review_demo`)

Run the full-study 2025 application from `prototype/` in a clean Python **3.12** environment with zero extra flags ([ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0059](docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md)):

### Windows PowerShell

```powershell
Set-Location prototype
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
$env:DJANGO_SECRET_KEY = (.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))")
.\.venv\Scripts\python.exe manage.py review_demo
```

### macOS / Linux

```sh
cd prototype
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
export DJANGO_SECRET_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
.venv/bin/python manage.py review_demo
```

*(Note: Clean-clone end-to-end verification was executed on **Windows / Python 3.12.14**; separate-OS **macOS / Linux** clean-clone verification remains unverified on this host.)*

### Cold Preparation vs. Warm Reuse

- **Zero-flag study dispatch:** `manage.py` defaults `DJANGO_SETTINGS_MODULE` to `config.study_settings` (`db.study.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "study"`) only when invoking `review_demo` without `--settings` or `DJANGO_SECRET_KEY`-incompatible overrides, keeping Phase 1 slice commands (`config.settings`, `db.sqlite3`) and tests untouched.
- **Cold start (empty `db.study.sqlite3`):** Verifies the frozen [EIA-2025](data/study/eia-2025/README.md) and [NOAA-2025](data/study/noaa-2025/README.md) packages offline, applies migrations (`0001`–`0020`), runs all 12 idempotent study stages (`import_study_*`, `apply_eia_study_selection`, `import_noaa_study`, `apply_noaa_study_selection`, `build_study_weather_proxies`, read-only `evaluate_study_quality`, `build_study_reliability`, `build_study_modeling`), writes `PreparationState` (`sequence=1`, SHA-256 fingerprint), and serves `http://127.0.0.1:8000/`.
  - *Measured clean-clone Windows benchmark (`Python 3.12.14`):* **`750.352s`** wall-clock (`748,158 ms` internal across all 12 stages), producing a **`1,293,799,424`-byte (`1,233.86 MiB`)** `db.study.sqlite3` containing `3` authorities (`SWPP`, `MISO`, `ERCO`), `28,512` `AuthorityHour` rows (`26,280` 2025 + `2,232` Dec 2024 warm-up), `26,280` `AnalysisHour` rows, `26,280` `AvailabilityCheck` rows, `17,182` `Prediction` rows, and `1` completed `PreparationState`.
- **Warm start (subsequent launches):** Verifies zero pending migrations, file-level SHA-256 digests of frozen manifests/artifacts on disk, configuration digests, run IDs, and table `(count, max_id)` watermarks with **zero** reimport, recomputation, or model refitting, then serves immediately.
  - *Measured clean-clone Windows warm benchmark:* internal fingerprint verification **`747–943 ms`** (`2.654s` warm relaunch wall-clock / `3.776s` post-cold wall-clock including Python/Django/scikit-learn imports; `--verify-only` `785 ms` internal / `2.764s` wall-clock), preserving bit-for-bit identical `db.study.sqlite3`.
- **Fail-closed invalid-state stop:** Incomplete (`in_progress`), `failed`, untracked, development-slice, missing-source, stale-schema, stale-configuration, or corrupt-watermark databases stop cleanly with an actionable `CommandError` diagnostic and never fall back to a sample, download upstream data, or delete `db.study.sqlite3`.
- **CLI flags:** `--addrport 127.0.0.1:8000` (strictly loopback `127.0.0.1:<port>` or `localhost:<port>` per ADR-0014), `--no-server` (JSON summary without serving), `--verify-only` (strict zero-write read-only check), and `--prepare-new-run` (explicit non-destructive recovery preserving prior lineage). No sample/full dataset toggle exists.

### Local Endpoints & Honest Disclosures

- **Browser routes on `http://127.0.0.1:8000/`:**
  - `/` — Three-authority 2025 reliability dashboard (validated GET filters, side-by-side **Available** vs. **Cross-Authority UTC Common Hour** KPIs, top-25 errors, failed ADR-0009 gates, caveats).
  - `/charts/monthly_error.png`, `/charts/diurnal_profile.png`, `/charts/temp_regime.png` — Server-rendered Matplotlib `Agg` PNG charts.
  - `/trace/` and `/trace/<authority>/<YYYY-MM-DDTHH:00:00Z>/` — Single-hour candidate, selection, weather contributor, and raw source-record lineage.
  - `/models/` — Phase 4 August 31 fixed-fit OLS vs. elapsed-168h seasonal-naive baseline evaluation labeled **Retrospective under availability assumptions**.
- **Key study limitations:** Archived EIA-930 forecast issue times and release vintages are unverified; NOAA airport combinations are unweighted observed proxies (not historical weather forecasts); **`16` failed ADR-0009 coverage gates** and **`65` contiguous `>24h` gaps** remain honestly retained without interpolation ([ingestion_summary.md](reports/ingestion_summary.md)); and in Phase 4 evaluation ([model_evaluation.md](reports/model_evaluation.md)), the `168h` seasonal-naive baseline achieved lower MAE than fixed-fit OLS across all three authorities in both validation and holdout while ADR-0009 monthly `>=90%` conditional sample gates flagged `MISO 2025-08` (`88.84%`) and `ERCO 2025-12` (`83.87%`).

## Current status

The Python/Django/SQLite runtime now includes `Authority` and `AuthorityHour`, with an initial schema migration and synthetic database/time tests under the approved [Task A plan](docs/PHASE1_ELECTRICITY_SCHEMA_PLAN.md). These tables represent authority identity and expected UTC intervals; observations live in separate families and migrations seed no data. The student reviewed the Task A diff and explicitly authorized its supplied staged package for commit.

Approved [Task B](docs/PHASE1_PROVENANCE_PLAN.md) adds `SourceArtifact`, `SourceRetrieval`, `ImportRun` and `SourceRecord`, migration `0002_source_provenance`, and a pure configuration identity helper under ADRs 0022/0023. At Task B verification, 48 combined synthetic tests passed on Windows and the ordinary database was empty. Scoped student answers and a changed-fixture/restored 48-test pass are recorded. The student reviewed the full and staged diffs and explicitly authorized commit/push.

Approved [Task C](docs/PHASE1_OBSERVATION_SELECTION_PLAN.md) adds separate demand/archived-forecast candidates, SeriesDefinition, QualityIssue and SelectionDecision, migration `0003_electricity_selection`, exact whole-MW registration and explicit revision review under ADRs 0024/0025. At Task C verification, **92 synthetic tests passed on Windows** and all eleven ordinary tables were empty. Scoped student answers and a changed-fixture/restored **92-test student pass in 1.256s** are recorded separately from agent verification. The student confirmed full/staged diff inspection and explicitly authorized commit, push and draft PR publication; actual outcomes follow in Git/PR records.

The bounded EIA development package and build/import commands are implemented under approved [ADRs 0026/0027 and plan](docs/PHASE1_EIA_IMPORT_PLAN.md). **124 tests passed on Windows**. The ordinary database now holds 168 source-linked demand and 168 archived-forecast candidates; an identical rerun preserved all counts/timestamps. No revisions were selected automatically. Scoped student answers, the explained changed-fixture failure and a restored **124-test student pass in 11.152s** are recorded; full generated diff review is confirmed; staged follow-up inspection is confirmed.

Initial electricity selection is implemented under [ADR-0028](docs/decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md). Jake Burleson reviewed the full diff and explicitly authorized the exported evidence report. Application created 336 decisions, producing 168 selected D/DF pairs; exact replay reused all events without changes. Agent and restored student suites both passed 153 tests. Staged-diff inspection and commit/push authorization are confirmed; actual Git outcomes are reported separately.

Approved [W1 / ADR-0029](docs/decisions/pr-phase1-weather-schema/0029-weather-report-schema.md) adds WeatherStation and source-linked WeatherObservation candidates with schema migration `0004_weather_reports`. These retain station/report identity and UTC observation points; temperature values and flags remain original SourceRecord text. Candidate registration does not select an hourly report or certify its quality. B2 imports weather candidates as documented below; W3 now reviews them and persists hourly proxies. Persisted paired-error analysis is implemented under ADR-0037; the root page now displays its verified results.

B1 now aligns weather candidates with original NOAA `STATION` fields and adds nullable exact `temperature_tenths_c` storage under Approved ADRs 0031-0033. Migration `0005_weather_temperature` adds only that column; source text/QC remains unchanged, and parsing success does not select a report or certify weather quality. The [NOAA plan](docs/PHASE1_NOAA_IMPORT_PLAN.md) separates this candidate step from B2 package construction/import.

Under `config.settings` (`GRIDFORECAST_DASHBOARD_MODE = "slice"`), the root page `/` displays verified saved reliability results for the SWPP development week, including both sample summaries, hourly comparisons and expandable source/weather evidence. Under `config.study_settings` (`GRIDFORECAST_DASHBOARD_MODE = "study"`), `/` renders the full-study 2025 three-authority analyst dashboard (`SWPP`, `MISO`, `ERCO`) with validated GET filters (`authority`, `month`, `date_from`/`date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`), side-by-side available vs. UTC common-hour KPIs, server-rendered Matplotlib `Agg` PNG charts (`/charts/*.png`), `/trace/` single-hour source lineage, and surfaced ADR-0009 failed gates alongside analytical caveats. Schema migration `0018_analysis_hour` retains the normalized reliability row design without modifying Phase 1 delivery, while migration `0019_modeling`, `gridforecast/availability.py`, `gridforecast/modeling.py`, `run_study_modeling`, [reports/model_evaluation.md](reports/model_evaluation.md), and `/models/` (`study_models.html`) deliver the Phase 4 single-fit August 31 OLS vs. 168h seasonal-naive baseline evaluation labeled **Retrospective under availability assumptions** under [ADR-0058](docs/decisions/pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md). Missing/stale/unverifiable prepared results produce a clear **503** page and invalid GET query parameters return **400**; requests never import, approve, calculate, or write data. Phase 5 adds `PreparationState` (migration `0020_preparation_state`), `gridforecast/preparation.py`, zero-flag `manage.py` study dispatch, and `python manage.py review_demo` under [ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) and [ADR-0059](docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md).

The prototype connects official sources → validated relational data → persisted reliability analysis → Django output (SS → DM → BA → SS). Actual task verification and developer review status are recorded in [PR_PLAN.md](docs/PR_PLAN.md) and [AI_LOG.md](../AI_LOG.md). CN deployment/authentication remain one-year projections.

## Prerequisites

- Python **3.12** with venv, pip, and SQLite support, plus Git to clone the repository.
- Internet access for the initial installation from PyPI.
- Run all commands below from `prototype/` in your clone. Do not reuse a coursework/audit environment.

Exact reviewed package pins, including supporting dependencies, are in [requirements.txt](requirements.txt), governed by [ADR-0013](docs/decisions/pr-phase0-design/0013-python-dependencies.md). Review evidence and execution results are in the [runtime plan](docs/PHASE1_RUNTIME_PLAN.md) and [AI log](../AI_LOG.md).

## Windows PowerShell setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
$env:DJANGO_SECRET_KEY = (.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))")
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

If `py` is unavailable, find your installed Python 3.12 executable, check its version, and use its full path for environment creation:

```powershell
& 'C:\path\to\Python312\python.exe' --version
& 'C:\path\to\Python312\python.exe' -m venv .venv
```

Replace the example path with your own interpreter. Use the remaining `.venv\Scripts\python.exe` commands above. Explicit executable paths avoid PowerShell activation-script policy changes and PATH aliases. The key-generation command captures the generated value in the process environment; do not echo it, save it in the repository, or commit it.

## macOS / Linux setup

```sh
python3.12 -m venv .venv
.venv/bin/python --version
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
export DJANGO_SECRET_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
.venv/bin/python manage.py check
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

On Linux, install your distribution's Python 3.12 venv support if environment creation reports it missing. Cross-platform instructions are provided; actual operating systems checked are recorded in the runtime plan. Windows verification does not certify macOS/Linux execution.

## Local configuration and expected results

Open `http://127.0.0.1:8000/` while the server runs. A prepared current development-week analysis returns the results page; missing/stale/unverifiable preparation returns **503** with its reason. Stop the server with Ctrl+C. The explicit loopback address keeps this development server local. Allowed HTTP hosts are `127.0.0.1` and `localhost`; the development server is not a production deployment.

`DJANGO_SECRET_KEY` is required and must not be blank. Set it again in a new shell. The [.env.example](.env.example) file describes variables only; neither it nor a copied `.env` is automatically loaded. There is no dotenv dependency. `DEBUG` defaults to false. To opt into local diagnostic pages, set `$env:DJANGO_DEBUG = '1'` in PowerShell or `export DJANGO_DEBUG=1` in a POSIX shell before starting the server. Only the exact value `1` enables it.

`check` should report no issues. On a clean database, `migrate --noinput` applies the GridForecast migrations from `0001_initial` through `0019_modeling` and creates Django's migration bookkeeping. Subsequent runs report no migrations to apply. The migrations insert no source, authority, hour, weather or selection records. SQLite is the ignored local `db.sqlite3`; no admin account/session/auth tables are created. Templates retain Django's default autoescaping.

The local `.venv`, SQLite files/journals, `.env` files, and Python/test caches are ignored. `.env.example` remains tracked. Do not commit a prebuilt database or generated environment.

## Authority/hour verification

After setup and setting the process secret, run from prototype/ (POSIX):

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test gridforecast.tests.test_authority_spine --verbosity 2
```

On Windows, use `.venv/Scripts/python.exe` for the same commands. The 15 tests use Django's isolated test database with synthetic fixtures, covering unique UTC identities, invalid authority/clock combinations, Central DST, MISO fixed EST, whole-hour validation, protected relationships and the 168-hour slice boundary. They neither populate the ordinary database nor prove source-data coverage.

Call `full_clean()` to validate a model before saving it: `save()`/`bulk_create()` do not call it automatically. Database constraints enforce unique authority codes, approved authority/clock pairs and unique authority/hour keys. Aware whole-hour validation is an application boundary; future import services must enforce it. The [Django guide](docs/DJANGO_GUIDE.md) explains the actual code and an ORM query.

## Provenance and configuration identity

| Model | Identity and purpose |
|---|---|
| SourceArtifact | Unique SHA-256 of exact stored file bytes, including compression; size and optional relative location |
| SourceRetrieval | Artifact + URL + retrieval instant; product, original time convention and acquisition evidence |
| ImportRun | Artifact + parser name/version + configuration SHA-256; full configuration and logical-import bookkeeping |
| SourceRecord | ImportRun + deterministic parser-declared locator; original labels/values and locator evidence |

The same bytes obtained twice share content identity and retain both retrieval events. Their logical import is independent of retrieval/execution times. [configuration_identity](gridforecast/ingestion/identity.py) returns canonical JSON and a domain-prefixed digest. It accepts JSON objects/arrays with string keys and string/boolean/null/integer values; fractional settings use decimal strings. Object order is immaterial, while array order and value types matter. Store the complete configuration beside its digest and compare both on reuse. The bounded EIA import below now implements verified successful reuse; failed/pending recovery remains intentionally unimplemented.

Raw record payloads preserve string/null leaves, including `"0"`, empty strings and original number formatting. They provide evidence for the separate observation candidates. Full_clean validates hashes, paths, timestamps, digest agreement and changes to persisted evidence. It does not verify files or run automatically on save/update/bulk operations. Database keys and declared constraints remain enforced when application validation is bypassed; this is not universal database immutability.

Task B's original verification command, from prototype/ after setting the process secret (POSIX):

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

Windows uses `.venv/Scripts/python.exe` with the same arguments. The **48 tests** comprise 33 provenance/identity tests and 15 authority/hour tests; they use isolated synthetic fixtures. Task B's [plan/results](docs/PHASE1_PROVENANCE_PLAN.md) records the initial corrected test-fixture error and the final passing run. No real-source import, HTTP or full-study check is implied.

## Electricity candidates and revision review

| Model | Role |
|---|---|
| SeriesDefinition | Authority + family + product for D, DF, and NG in MW |
| DemandObservation / PublishedForecastObservation | Separate source-linked candidate revisions for a series/UTC hour |
| QualityIssue | Retained missing/invalid/precision/conflict/anomaly evidence, including records without a numeric candidate |
| SelectionDecision | Numbered, append-only explicit reviews with the complete reviewed candidate/issue ID sets |

[parse_whole_mw](gridforecast/ingestion/electricity.py) accepts exact signed integer text and zero-only fractional spellings; it retains the original token in SourceRecord. It rejects nonzero fractions without rounding, out-of-range values, grouping, exponents and non-finite/malformed inputs. Blank/null remains missing. This integer contract applies to inspected demand/archived DF, not all EIA families or derived metrics.

`register_candidate(...)` accepts existing validated series/hour/raw-record identities and a named source field. It reuses identical candidate identities, retains conflicts and records idempotent issues for rejected values. It returns a candidate or None; it neither imports files nor selects a revision or changes ImportRun status.

[evidence_snapshot, record_decision and current_selection](gridforecast/selection.py) implement explicit review. Inspect the actual candidate/issue evidence before passing its reviewed IDs, reason and reviewer to record_decision. Current selection uses only the latest sequence and returns `(candidate_or_none, reason)`. New candidate **or issue** evidence makes a selected event stale, even for an equal-valued revision. A pending/failed chosen import is ineligible; no older event is silently substituted. A selected revision does not waive quality gates or prove historical issue time. Local writes are serialized; full_clean and supported services are not protection against arbitrary SQL/ORM edits.

Task C's original combined verification command (before the EIA import), from prototype/ after the process-secret setup:

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

POSIX uses `.venv/bin/python`. All **92 tests** passed on Windows in **1.305 seconds**, using an isolated in-memory test database migrated from empty. Task C adds 44 tests to the prior 48. Migration 0003, its generated SQL, forward migration and no-drift check passed; all eleven ordinary tables remained empty. Actual commands/results are in the [Task C plan](docs/PHASE1_OBSERVATION_SELECTION_PLAN.md). No real-source/hour-ending parser, HTTP, weather, regression, full-study or macOS/Linux Task C execution is claimed.

## Bounded authentic EIA import

The [development package](data/development/eia-swpp-2025-07-07_2025-07-14/README.md) contains original SWPP BALANCE CSV row bytes for UTC starts July 7–13, 2025: 168 expected hours. Its 36,633 input bytes include the gzip extract and separate scientific/acquisition sidecars. The package README records source URL/retrieval, all hashes, terms, parent row locators and reconstruction instructions. It is not the complete final study dataset.

After the existing setup and secret configuration, run from prototype/:

```powershell
.venv/Scripts/python.exe manage.py migrate --noinput
.venv/Scripts/python.exe manage.py import_eia_slice
.venv/Scripts/python.exe manage.py import_eia_slice
```

POSIX uses `.venv/bin/python`. The command's defaults use Django BASE_DIR, so no parent file, external audit directory, API key or network is required. The second call verifies retained evidence and returns `reused: true`; it preserves run identity, timestamps, original summary and data counts. Explicit file options are `--source`, `--manifest` and `--retrieval`. Constructing the package from a saved parent is a separate `build_eia_slice` command; use the package README's exact expected-hash arguments. Changed parent bytes or conflicting outputs stop rather than overwrite the frozen input. No downloader is implemented here.

At the EIA-import milestone, ordinary-database results were one SWPP authority, 168 expected hours, two artifacts, one actual parent retrieval, one succeeded logical run, two series, 168 SourceRecords and 168 candidates per D/DF family. This saved week produced no numeric issues/conflicts/gaps and **zero SelectionDecisions** from import. Later explicit selection is recorded below. Import success means input processing completed, not that the data passed all scientific quality gates or were reviewed for selection. The anchor is D=43,926 / DF=46,798 MW at 2025-07-07T00:00Z, parent logical record 216567; original ending `07/07/2025 1:00:00 AM` is retained.

The executor commits pending run/provenance before an atomic load. Catchable load failures roll back new data and retain failed-run evidence when status recording is available. Interrupted/unavailable status recording can leave pending. Existing failed/pending runs stop with no automatic retry/reset/delete. Successful reuse detects missing/contradictory raw/candidate evidence without repair or rewriting later quality/selection history. Call the executor outside an enclosing atomic block; serialized local writes are the supported scope.

Run the **EIA import's six-module 124-test suite** from prototype/ after secret setup:

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

The agent ran all 124 tests on Windows in **13.341s**, OK: 32 new source/lifecycle tests plus prior 92. The suite includes one authentic-bundle acceptance test; other fixtures are explicitly synthetic. The isolated database was migrated from empty and destroyed by Django. Ordinary real import/reimport and an independent parent byte-span/hash audit also passed. No new schema migration or dependency was added. The student supplied scoped answers, explained the deliberate fixture failure and reported a restored **124-test pass in 11.152s**, separately from agent verification. Full generated diff review is confirmed; staged follow-up inspection is confirmed. No weather, persisted analytical metric, HTTP/browser, regression, annual/cross-authority or macOS/Linux importer execution is claimed.

### Import aggregate net generation for the development week

After applying migrations through `0009_aggregate_generation`, use the same EIA development package to load reported `NG`. From `prototype/` on Windows:

```powershell
.venv/Scripts/python.exe manage.py import_eia_generation_slice
```

On macOS/Linux, use `.venv/bin/python`. The command accepts the same `--source`, `--manifest`, and `--retrieval` options as `import_eia_slice`. It can run before or after that command. Both share the package artifacts and 168 expected authority-hours. Each records its own logical run and source rows.

The command reads the reported `Net Generation (MW)` field and records the counts of represented hours, candidates, missing or invalid values, and conflicting keys. It creates candidates for later review. The committed slice yields 168 candidates, including 43,941 MW at `2025-07-07T00:00Z` from EIA parent record 216567. A matching repeat verifies the retained records and reports `reused: true`. Failed or inconsistent runs stop for inspection. [ADR-0039](docs/decisions/pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md) describes the run identity and lifecycle.

### Review aggregate net generation for the development week

After applying migration `0010_aggregate_generation_selection` and running the generation import, export the 168-key NG review to a new temporary file:

```powershell
.venv/Scripts/python.exe manage.py review_eia_generation_selection --export "$env:TEMP/gridforecast-ng-review.json"
```

Inspect the report's candidate values, locators, import provenance, quality issues, and `blocked_keys`. Each hour needs one candidate from a succeeded import and a clear review history for initial application. Export leaves SQLite unchanged. To apply the review, supply the SHA-256 printed for the inspected file and your own reviewer details:

```powershell
.venv/Scripts/python.exe manage.py review_eia_generation_selection --apply "$env:TEMP/gridforecast-ng-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

The command either appends all 168 decisions or rolls back the batch. Keep the original report for exact replay with the same arguments. A matching replay verifies the existing decisions without appending new ones. New evidence or intervening review requires fresh inspection. Agent application to the ordinary database requires explicit authorization of the actual report digest and reviewer details. [ADR-0040](docs/decisions/pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md)

### Import reported generation by fuel for the development week

After applying migrations through `0011_fuel_generation`, run this command from `prototype/` on Windows.

```powershell
.venv/Scripts/python.exe manage.py import_eia_fuel_generation_slice
```

On macOS or Linux, use `.venv/bin/python`. The command accepts the same `--source`, `--manifest`, and `--retrieval` options as `import_eia_slice`. It uses the shared SWPP development package and hour spine. Its dedicated run records the exact mapping of 16 fuel products to reported source columns.

The committed week yields 168 source rows, 1,344 fuel candidates including 204 reported zeros, and 1,344 blank-field diagnostics. The JSON summary includes per-product candidate and blank counts, numeric issues, conflicting keys, and absent hours. A blank diagnostic records the source token. Coverage eligibility requires a separate review. A matching repeat verifies retained evidence and returns `reused: true`. Fuel candidates remain unselected after import. [ADR-0042](docs/decisions/pr-phase2-fuel-generation-import/0042-bounded-fuel-generation-import.md)

### Review reported generation by fuel for the development week

Apply migration `0012_fuel_generation_selection`, run the fuel import, and export the fuel review to a new temporary file.

```powershell
.venv/Scripts/python.exe manage.py review_eia_fuel_generation_selection --export "$env:TEMP/gridforecast-fuel-review.json"
```

The report covers all 2,688 fuel-hour keys and includes candidates, original source records, quality issues, import status, and prior decisions. Inspect `proposed_selections`, `reported_blank_keys`, `blocked_keys`, and the `by_product` counts. The committed week has 1,344 proposed selections and 1,344 verified blanks. A verified blank retains its raw field and diagnostic and receives no decision. Missing hours, additional revisions, conflicting or invalid evidence, and unrelated review history block the initial batch. Full-study coverage eligibility is a separate task.

Supply the printed SHA-256 for the inspected report, your reviewer name, and your review reason to apply the batch.

```powershell
.venv/Scripts/python.exe manage.py review_eia_fuel_generation_selection --apply "$env:TEMP/gridforecast-fuel-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

Application writes every proposed selection in one transaction. Keep the original report and arguments for exact replay, which verifies the selections and blank keys. For agent application to the ordinary database, explicitly authorize the inspected report digest and reviewer details. On macOS or Linux, use `.venv/bin/python` and an explicit new temporary path. [ADR-0043](docs/decisions/pr-phase2-fuel-generation-selection/0043-reviewed-fuel-generation-selection.md)

### Import reported total interchange for the development week

After applying migration `0013_total_interchange`, run this command from `prototype/` on Windows.

```powershell
.venv/Scripts/python.exe manage.py import_eia_total_interchange_slice
```

On macOS or Linux, use `.venv/bin/python`. The command uses the committed SWPP package and accepts `--source`, `--manifest`, and `--retrieval` path overrides. It registers signed whole-MW candidates from `Total Interchange (MW)` under a dedicated run. Adjusted and imputed totals and the sum of bilateral reports stay in the raw source record for inspection.

The committed week yields 168 candidates, including 59 negative values. The first is 15 MW at `2025-07-07T00:00Z` from EIA parent record 216567. The JSON summary reports `total_interchange_candidates`, represented and absent hours, numeric issues, and conflicting keys. A matching repeat verifies saved evidence and returns `reused: true`. Candidates remain available for later review. [ADR-0045](docs/decisions/pr-phase2-total-interchange-import/0045-bounded-total-interchange-import.md)

### Review reported total interchange for the development week

Apply migration `0014_total_interchange_selection`, run the total-interchange import, then export its evidence to a new file from `prototype/`.

```powershell
.venv/Scripts/python.exe manage.py review_eia_total_interchange_selection --export "$env:TEMP/gridforecast-ti-review.json"
```

Inspect all 168 `TI` keys, including signed values, original source records and locators, import identities, quality issues, and prior decisions. The committed week has 168 numeric candidates and 59 negative values. A clean initial report has zero `blocked_keys`. A missing hour, blank field, additional candidate, quality issue, or candidate outside the succeeded bounded BALANCE import blocks the batch.

After reviewing the report, supply its printed SHA-256, your reviewer name, and your review reason.

```powershell
.venv/Scripts/python.exe manage.py review_eia_total_interchange_selection --apply "$env:TEMP/gridforecast-ti-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

Application writes all 168 decisions in one transaction. Keep the original report and arguments for exact replay, which verifies the saved decisions and preserves their IDs and timestamps. Agent application to the ordinary database requires explicit authorization of the inspected report digest and reviewer details. On macOS or Linux, use `.venv/bin/python` and an explicit new temporary path. [ADR-0046](docs/decisions/pr-phase2-total-interchange-selection/0046-reviewed-total-interchange-selection.md)

### Import reported bilateral interchange for the development week

After applying migration `0015_bilateral_interchange`, run the following command from `prototype/` on Windows. Use `.venv/bin/python` on macOS or Linux.

```powershell
.venv/Scripts/python.exe manage.py import_eia_bilateral_interchange_slice
```

The command uses the [frozen INTERCHANGE package](data/development/eia-interchange-swpp-2025-07-07_2025-07-14/README.md) offline and accepts `--source`, `--manifest`, and `--retrieval` path overrides. The authentic extract yields 1,848 signed candidates across 11 counterparties and 168 shared SWPP hours. The summary includes per-counterparty coverage and absent UTC hours, numeric issues, and the distinct conflicting-key count. Replay verifies the retained source records, candidates, and diagnostics, then returns `reused: true`.

To rebuild the extract from the saved official parent and its original retrieval metadata, run the builder with the archived parent digest. An upstream revision with a different digest stops the rebuild.

```powershell
.venv/Scripts/python.exe manage.py build_eia_bilateral_interchange_slice --parent-csv PATH_TO_PARENT_CSV --retrieval-metadata PATH_TO_RETRIEVAL_METADATA --expected-parent-sha256 6e9a627d9266975a65cf6a14f39a532332288d06c0ec1c228200585beecf13be --output-dir PATH_TO_OUTPUT_DIRECTORY
```

[ADR-0048](docs/decisions/pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md)

### Review reported bilateral interchange for the development week

After applying `0016_bilateral_interchange_selection` and importing the bilateral candidates, export the report to a new file from `prototype/`.

```powershell
.venv/Scripts/python.exe manage.py review_eia_bilateral_interchange_selection --export "$env:TEMP/gridforecast-bi-review.json"
```

Inspect the per-counterparty counts, source values and locators, quality issues, and decision history. The committed week has 1,848 candidates, including 583 negatives and 200 reported zeros. A clean initial report has zero `blocked_keys`. A missing series or candidate, blank value, additional candidate, quality issue, or ineligible import blocks the batch.

After reviewing the report, supply its printed SHA-256, your reviewer name, and your review reason.

```powershell
.venv/Scripts/python.exe manage.py review_eia_bilateral_interchange_selection --apply "$env:TEMP/gridforecast-bi-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

Application verifies the report against live evidence and writes all 1,848 decisions in one transaction. Keep the original report and arguments for exact replay, which preserves the decision IDs and timestamps. Agent application to the ordinary database requires explicit authorization of the inspected report digest and reviewer details. On macOS or Linux, use `.venv/bin/python` and an explicit new temporary path. [ADR-0049](docs/decisions/pr-phase2-bilateral-interchange-selection/0049-reviewed-bilateral-interchange-selection.md)

## Verify the full-study EIA source package

[ADR-0050](docs/decisions/pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md) adds a frozen electricity package for SWPP, MISO, and ERCO. From `prototype/`, after local environment setup, verify the package without the original source files or a prepared database.

```powershell
.venv/Scripts/python.exe manage.py verify_eia_study
```

The command verifies hashes, original record locators, and scope. It reports source rows and the 26,280 expected UTC authority-hours for 2025, plus 2,232 December 2024 warm-up hours. The SQLite imports below count each reported series separately.

To reproduce the package from the original saved acquisition, put the four official 2025 BALANCE/INTERCHANGE CSVs, three BA workbooks, and their seven matching `<filename>.metadata.json` files in one directory. The [package README](data/study/eia-2025/README.md) and [manifest](data/study/eia-2025/manifest.json) describe the source identities and locator formats. Supply a new output directory for a fresh rebuild.

```powershell
.venv/Scripts/python.exe manage.py build_eia_study --source-dir /path/to/saved-parents --output-dir /path/to/rebuilt-eia-2025
.venv/Scripts/python.exe manage.py verify_eia_study --package-dir /path/to/rebuilt-eia-2025
```

On macOS or Linux, use `.venv/bin/python` for the same commands. A rebuild checks the recorded hashes of the parent files and the saved acquisition sidecars and refuses to replace differing outputs. If EIA supplies a revised parent, retain it for a separate snapshot review. The frozen files remain available for offline verification.

## Import full-study demand and archived forecasts

From `prototype/`, use the study settings to prepare a dedicated SQLite file named `db.study.sqlite3`. Use these commands after the same Python and environment setup as the development week.

```powershell
.venv/Scripts/python.exe manage.py migrate --settings=config.study_settings --noinput
.venv/Scripts/python.exe manage.py import_eia_study_demand --settings=config.study_settings
```

On macOS or Linux, use `.venv/bin/python`. The import verifies the committed study package and loads two BALANCE extracts and three workbook supplements in one transaction. To use a verified rebuilt package, pass `--package-dir /path/to/rebuilt-eia-2025`. The importer rejects a database with a development demand and forecast import because adding the annual copy of that evidence would stale the existing SWPP reviews.

The JSON summary reports expected hours, source rows, represented hours, missing or invalid fields, conflicts, and candidate counts by authority and period. The frozen inputs yield 26,209 demand and 26,208 archived forecast candidates in 2025, plus 2,232 candidates per product in the warm-up period. After a successful first import, repeat the command to verify the recorded evidence and get `"reused": true`. A failed or pending import stops for inspection. [ADR-0051](docs/decisions/pr-phase2-full-study-eia-import/0051-full-study-demand-and-forecast-import.md)

## Review full-study demand and archived forecasts

After importing into the study database, export the initial review to a new file outside the repository.

```powershell
.venv/Scripts/python.exe manage.py review_eia_study_demand_selection --settings=config.study_settings --export "$env:TEMP/gridforecast-study-demand-review.json"
```

On macOS or Linux, use `.venv/bin/python` and a new local report path. If the import used `--package-dir`, pass that same directory to the review commands. The export reads the five import runs without modifying SQLite and prints the report path, digest, and summary. The report is about 125 MB for the frozen snapshot. It includes 52,560 target keys and 4,464 December 2024 warm-up keys, with candidate and issue IDs that link back to original source records. Inspect `summary.by_period` for the per-authority counts and `entries` for the evidence at individual keys. The frozen snapshot has 56,881 proposed selections, 143 reported blanks, and 26,161 target hours with both products proposed, before coverage screening. A reported blank keeps its source record and issue and receives no decision. Unexplained gaps, extra candidates, and other quality issues block application of the initial batch.

After inspecting the file, replace all three placeholders with its printed SHA-256, your reviewer name, and the reason for approving this evidence.

```powershell
.venv/Scripts/python.exe manage.py review_eia_study_demand_selection --settings=config.study_settings --apply "$env:TEMP/gridforecast-study-demand-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

Apply verifies the exact report against live evidence and records the selected candidates in one transaction. Keep the original local report for replay. Repeating the same apply command returns `"reused": true` when the evidence and decision history still match. Any change to either stops replay. If Codex runs apply on the ordinary study database, explicitly authorize the report digest, reviewer, and reason after inspection. Coverage gates and analytical exclusions remain separate from revision selection. [ADR-0052](docs/decisions/pr-phase2-full-study-eia-selection/0052-reviewed-full-study-demand-and-forecast-selection.md)

## Import and review full-study aggregate net generation

From `prototype/`, use the same migrated study database and verified EIA package. These commands load reported `NG` from the two BALANCE CSV extracts and the three workbook supplements, then export an NG-only review to a new file.

```powershell
.venv/Scripts/python.exe manage.py import_eia_study_generation --settings=config.study_settings
.venv/Scripts/python.exe manage.py review_eia_study_generation_selection --settings=config.study_settings --export "$env:TEMP/gridforecast-study-generation-review.json"
```

Use `.venv/bin/python` and a new local report path on macOS or Linux. Pass the same `--package-dir` to both commands when using a verified rebuilt package. The import summary shows source rows, absent hours, numeric candidates, diagnostics, and conflicting keys by authority and period. The frozen snapshot yields 26,209 numeric 2025 candidates and 2,232 warm-up candidates. The roughly 114 MB export contains all 28,512 expected keys, including 71 source-linked reported blanks. Inspect `summary.by_period` for counts and `entries` for each key's proposed disposition and evidence. Export leaves SQLite unchanged.

After inspection, supply the exact printed digest, reviewer name, and reason.

```powershell
.venv/Scripts/python.exe manage.py review_eia_study_generation_selection --settings=config.study_settings --apply "$env:TEMP/gridforecast-study-generation-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

Apply records the reviewed numeric selections atomically and leaves the reported blanks undecided. A blocked key stops application. Keep the original report and arguments for replay. Matching import and apply reruns return `"reused": true`. If Codex runs apply on the ordinary study database, authorize the inspected digest, reviewer, and reason explicitly. [ADR-0053](docs/decisions/pr-phase2-full-study-aggregate-generation/0053-full-study-aggregate-generation.md)

## Import full-study generation by fuel

From `prototype/`, use the same [migrated study database](#import-full-study-demand-and-archived-forecasts) and frozen EIA package.

```powershell
.venv/Scripts/python.exe manage.py import_eia_study_fuel_generation --settings=config.study_settings
```

On macOS or Linux, use `.venv/bin/python`. To use a verified rebuilt package, pass `--package-dir /path/to/rebuilt-eia-2025`. The command reads the 16 reported fuel fields from the BALANCE CSVs and workbook supplements. It stores **217,641** numeric candidates and **202,839** blank-field diagnostics for 2025, plus **17,856** of each for December 2024. All products at an hour share the existing authority-hour key, and candidates from a single row share its retained source record.

Inspect `by_period` in the JSON output for source rows, per-product counts and diagnostics, conflicts, and absent hours by authority. Run the same command again to verify retained evidence and get `"reused": true`. Pending and failed runs stop for inspection. Reviewed selection and coverage eligibility are separate steps. [ADR-0054](docs/decisions/pr-phase2-full-study-fuel-generation/0054-full-study-fuel-generation-import.md)

## Import full-study total and bilateral interchange

From `prototype/`, use the same migrated study database and frozen EIA package:

```powershell
.\.venv\Scripts\python.exe manage.py import_eia_study_total_interchange --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_eia_study_bilateral_interchange --settings=config.study_settings
```

On macOS or Linux, use `.venv/bin/python`. Pass `--package-dir` when targeting a verified rebuilt package. `import_eia_study_total_interchange` retains the seven identity and TI-family BALANCE columns alongside `raw_row_sha256` (exact original CSV row byte digest) in `original_locator` for CSV rows plus workbook cells (`K83325`), yielding 26,232 target numeric values, 2,232 warm-up values, and 48 ERCO blanks. `import_eia_study_bilateral_interchange` loads the two frozen INTERCHANGE CSVs and three workbook supplements across 23 declared counterparty series, yielding 178,778 target numeric values, 15,455 target blanks, 7,247 pre-June-2025 `SIKE` absent-row keys, and 15,624 warm-up numeric / 1,488 warm-up blank keys. Repeating either command verifies retained evidence and returns `"reused": true`. [ADR-0055](docs/decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md)

## Inspect and apply compact full-study EIA selections

After importing the annual EIA cohorts into the study database, inspect their database-independent streaming SHA-256 digests and five-state disposition counts (`proposed_selection`, `reported_blank`, `absent_source_hour`, `rejected_candidate`, and `unreviewed_or_blocked`) without modifying SQLite:

```powershell
.\.venv\Scripts\python.exe manage.py apply_eia_study_selection --settings=config.study_settings --inspect --cohort all
.\.venv\Scripts\python.exe manage.py apply_eia_study_selection --settings=config.study_settings --export-summary "$env:TEMP/gridforecast-study-selection-summary.json" --cohort all
.\.venv\Scripts\python.exe manage.py apply_eia_study_selection --settings=config.study_settings --apply-approval data/study/review_approvals.json --cohort all
```

To apply explicitly reviewed frozen-snapshot approvals atomically across all five cohorts (`demand_forecast`, `aggregate_generation`, `fuel_generation`, `total_interchange`, and `bilateral_interchange`), supply the approved manifest file (`--apply-approval PATH`). Application halts immediately if any key is `rejected_candidate` or `unreviewed_or_blocked`, or if `absent_source_hour` counts deviate from the manifest's per-series declaration. Verified blanks and declared absent hours receive no decision (`current_selection()` returns `(None, "no_decision")`); exact replay verifies existing sequence-1 decisions without altering timestamps or IDs. [ADR-0055](docs/decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md)

## Initial electricity selection review

[Approved ADR-0028 and its concrete plan](docs/decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md) add a separate development-week review command. The importer continues to create candidates without selecting them. Export the evidence to a new file outside the repository after import and the existing secret setup:

```powershell
.venv/Scripts/python.exe manage.py review_eia_selection --export "$env:TEMP/gridforecast-initial-review.json"
```

The explicit path must not already exist. POSIX uses `.venv/bin/python` and an explicit new temporary path. Output reports the actual path, raw-byte SHA-256 and counts; it does not append decisions. Inspect the JSON's complete 336 D/DF keys and shared source/import/artifact evidence, including original locators, raw values, all alternatives, quality issues and prior history. `represented_hours` counts hours with at least one candidate; it does not mean complete D/DF pairs. Any missing hour/candidate, multiple candidates (including equal values), quality issue, ineligible import or prior unrelated decision blocks this initial workflow. A clear report does not certify scientific quality or historical issue/vintage availability.

Only after reviewing the exact file, supply its printed digest, your reviewer name and your review reason:

```powershell
.venv/Scripts/python.exe manage.py review_eia_selection --apply "$env:TEMP/gridforecast-initial-review.json" --reviewed-sha256 "REPLACE_WITH_REVIEWED_SHA256" --reviewer "REPLACE_WITH_YOUR_NAME" --reason "REPLACE_WITH_YOUR_REVIEW_REASON"
```

The uppercase placeholders must be replaced; they are not approval values. If Codex is operating the ordinary database, explicitly authorize application of the inspected report/digest first. Code/ADR approval does not approve a future report. A digest binds the invocation to those bytes; it is not a signature or proof that someone read them. Review files are local database artifacts and are not committed or reused as portable source snapshots.

Apply rechecks complete live evidence inside one transaction, calls the existing ledger service, and either appends all 336 decisions or rolls back the batch. It never overwrites review history or resolves conflicts. Exact repetition with the same original file, digest, reviewer and reason verifies/reuses the original sequence-1 events without changing timestamps or counts. Changed evidence, mixed/partial state or intervening decisions stop. A new export after application shows history but cannot replace the original file for replay. Preserve the original file if you need that verification.

Run the combined seven-module suite from prototype/ after secret setup:

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

On Windows/Python 3.12.14/SQLite 3.53.1, all **153 tests passed in 111.544s** (29 new plus prior 124); Django check and no-migration-drift checks passed. A scoped student answer, changed-fixture exercise and restored **153-test student pass in 40.635s** are recorded separately. The authentic isolated test verifies 168 selected pairs, the source anchor, atomic/replay behavior and identical importer reuse. The ordinary export captured 336 represented keys with zero workflow blockers, preserving the then-zero selection state. Jake Burleson subsequently confirmed full generated-diff review and explicitly authorized that report as reviewer "Jake Burleson", reason "Review required before commit and push". Actual ordinary application created **336 decisions and 168 selected D/DF pairs**; exact replay created zero events and preserved all decision fields, IDs/timestamps and other model counts. Source anchor and report bytes were rechecked. The original report remains unchanged for replay; its zero prior-decision count describes the pre-application evidence. Actual path/hash and limitations are in the ADR's execution section and [AI_LOG.md](../AI_LOG.md). Staged inspection and explicit commit/push authorization are confirmed; actual Git outcomes are reported separately; successful revision selection does not certify scientific gates or historical issue/vintage availability.

## Weather report schema (W1)

[WeatherStation and WeatherObservation](gridforecast/models/weather.py) implement the first small weather prerequisite under [ADR-0029 and its W1 plan](docs/decisions/pr-phase1-weather-schema/0029-weather-report-schema.md). Each station has an exact GHCNh identifier; each observation links one source row's temperature component to the station, its actual UTC minute and its report/source identifiers. Multiple raw rows can describe the same logical report and remain distinct candidates. The source-record one-to-one key prevents registering a single row twice. No airport-to-GHCNh mapping is seeded or guessed.

Call `full_clean()` before saving a candidate to validate raw-field agreement and immutable evidence. Direct ORM/SQL writes can bypass those application checks; database uniqueness/foreign keys remain separate protections. Raw temperature/measurement/QC strings, including blanks and flagged/nonnumeric values, remain unchanged. B1 additionally stores an exact numeric encoding where representable, without an eligibility claim. See the [Django guide](docs/DJANGO_GUIDE.md#weather-report-candidates-w1) for the actual fields, migration and bounded query.

From `prototype/`, after environment/secret setup, the complete W1 verification command is:

```sh
.venv/bin/python manage.py test gridforecast.tests.test_weather gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

Windows uses `.venv/Scripts/python.exe`. On macOS/Python 3.12.16/SQLite 3.54.1, **177 tests passed in 16.323s**: 24 new synthetic weather tests plus the prior 153. No NOAA data was fetched or QC/hourly selection executed. Migration/check/no-drift results and review status are recorded in the task ADR and AI log. This macOS checkout initially had only migration 0001 and two empty tables; it does not contain the previously recorded Windows electricity imports/selections. Do not infer ordinary source-data presence from successful schema migrations or isolated tests.

## Exact weather temperature candidates (B1)

`parse_temperature_tenths()` in [temperature.py](gridforecast/ingestion/temperature.py) returns an integer in tenths Celsius and a diagnostic, or None with the reason numeric storage is unavailable. For example, source `27.8` stores 278 and `-4.0` stores -40. Empty/invalid/nonzero excess-precision/out-of-range values retain their original source text with NULL numeric storage; observed `0.0` stores 0. No rounding, float parsing or QC filtering occurs. Decode non-NULL values by dividing by ten before Celsius calculations/display.

[WeatherObservation](gridforecast/models/weather.py) requires `STATION`, validates raw/numeric agreement through `full_clean()` and protects persisted candidate evidence through that supported boundary. Direct ORM/SQL writes can bypass validation. No separate numeric diagnostic column or electricity QualityIssue is created.

Existing clones apply reviewed migration 0005 with the ordinary setup command `python manage.py migrate --noinput`; it adds a nullable column without backfill or source import. Before applying 0005 to a database that already contains legacy weather candidates, stop for their reviewed handling. Once 0005 is applied, normal launches reuse prepared rows. Approved W1 migration 0004 must also be applied where pending. No new dependencies or configuration are required.

For focused verification from `prototype/` after environment/secret setup:

```powershell
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_temperature gridforecast.tests.test_weather --verbosity 2
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```

POSIX uses `.venv/bin/python`. Actual B1 checks, database preservation and developer review status are in [AI_LOG.md](../AI_LOG.md). The new weather tests are synthetic candidate/numeric checks; the authentic NOAA package/import is now implemented in B2 below; QC/proxies remain W3 work.

## Authentic NOAA development package and import (B2)

The [fifteen-file NOAA package](data/development/noaa-swpp-2025-07-07_2025-07-14/README.md) contains authentic original headers and 769 raw reports for the fixed SWPP week: KOKC 261, KICT 243, KOMA 265. It includes parent-row manifests, complete original HOMR mapping responses and actual retrieval evidence. [Approved ADR-0034](docs/decisions/pr-phase1-noaa-import/0034-windows-source-recovery.md) records the bounded November 17 Windows recovery; all PSV hashes match the previously approved parents, while HOMR responses have newly recorded identities. This development week is not the final three-authority dataset.

After ordinary environment/secret setup and `manage.py migrate --noinput`, import or verify reuse offline:

```powershell
.venv/Scripts/python.exe manage.py import_noaa_slice
.venv/Scripts/python.exe manage.py import_noaa_slice
```

POSIX uses `.venv/bin/python`. `--package-dir <directory>` selects another complete package under the same contract. Ordinary import needs no network, API key, external source cache or model fitting. Django startup reuses the database and does not run these commands automatically.

The importer prevalidates the entire package, then processes KOKC, KICT and KOMA as separate station transactions. Successful reuse compares raw records, locators, numeric candidates, membership and original summaries. A failed/pending run stops without repair or implicit retry. If a later station fails, earlier succeeded stations remain; the command reports `complete: false` and exits nonzero. Never interpret a succeeded station as a complete authority-weather proxy.

Outputs are source-linked WeatherObservation candidates, including FM12, flagged, duplicate or numerically rejected reports where structurally interpretable. Numeric validity does not mean QC acceptance. No station-hour ranking, revision approval, mapping model or regional proxy is created. Existing electricity selections remain intact. Actual import/reimport and 225-test verification results are recorded in [AI_LOG.md](../AI_LOG.md).

Offline reconstruction is separate from normal import:

```powershell
.venv/Scripts/python.exe manage.py build_noaa_slice --inputs-dir "<saved-six-response-cache>" --expected-sources "<frozen-expected-sources.json>" --output-dir "<new-package-directory>"
```

Inputs are the three original `GHCNh_<GHCNH-ID>_2025.psv` and `homr-<ICAO>.json` responses (for example, `homr-KOKC.json`), each with its original `.retrieval.json` sidecar, and explicit six-source expected identities. Exact filenames/sidecar schemas and accepted stations are defined in [noaa_psv.py](gridforecast/ingestion/noaa_psv.py). Construction preserves all in-window byte spans, checks all parent records, rejects changed hashes/ambiguous mappings and refuses conflicting output overwrites. The package includes its exact source identities, citations and new retrieval times. Missing original bytes stop exact reconstruction; do not substitute another vintage silently. Final full-study acquisition/orchestration remains separate work.

## Build, verify, and import full-study NOAA weather

[Approved ADR-0056](docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md) freezes the 13-station GHCNh v1.1 weather inputs across SWPP (`KOKC`, `KICT`, `KOMA`, backup `KAMA`), MISO (`KMSP`, `KDTW`, `KMSY`, backup `KIND`), and ERCO (`KDFW`, `KIAH`, `KSAT`, `KMAF`, backup `KAUS`) for December 2024 warm-up (`15,342` rows) and 2025 (`169,465` rows = `184,807` total rows) in [data/study/noaa-2025/](data/study/noaa-2025/README.md) (`14,590,247` stored bytes).

From `prototype/`, verify the frozen package offline or load it into the study database without downloading external sources:

```powershell
.\.venv\Scripts\python.exe manage.py verify_noaa_study
.\.venv\Scripts\python.exe manage.py migrate --settings=config.study_settings --noinput
.\.venv\Scripts\python.exe manage.py import_noaa_study --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py import_noaa_study --settings=config.study_settings
```

On macOS or Linux, use `.venv/bin/python`. `import_noaa_study` writes all 26 station-year `ImportRun` cohorts in batched transactions, projecting `SourceRecord.raw_payload` to the 13 temperature-contract fields while preserving `raw_sha256` (exact original 329-column PSV row digest) and parent line spans in `original_locator`. Repeating `import_noaa_study` verifies every retained raw record, locator, `WeatherObservation`, and run summary and returns `"reused": true`. Import creates zero weather selection decisions (`WeatherSelectionDecision`). To reconstruct the frozen package from verified saved parents and HOMR caches:

```powershell
.\.venv\Scripts\python.exe manage.py build_noaa_study --psv-dir "<saved-26-psv-dir>" --homr-dir "<swpp-homr-dir>" --homr-dir "<remaining-10-homr-dir>" --output-dir "<new-output-dir>"
```

CC0-1.0 attribution, acquisition timestamps, and coverage/airport-proxy caveats stay documented in [data/study/noaa-2025/README.md](data/study/noaa-2025/README.md).

## Select annual NOAA weather and build 3-authority study proxies

Under [Approved ADR-0056](docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md) and migration `0017`, annual weather review and 3-authority hourly temperature proxies run against the study database (`config.study_settings`) after importing the full EIA demand/spine and `noaa-2025` weather cohorts:

```powershell
.\.venv\Scripts\python.exe manage.py apply_noaa_study_selection --inspect --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py apply_noaa_study_selection --apply-approval=data/study/review_approvals.json --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py build_study_weather_proxies --settings=config.study_settings
```

`apply_noaa_study_selection` verifies all 184,807 source rows, computes the deterministic streaming digest (`6663a63b...`), and persists or verifies replay of all `123,552` compact `WeatherSelectionDecision` rows (`122,904` selected, `470` excluded with no reports, `178` excluded after QC rejection, `0` blocked) bound to `"noaa_weather"` in [review_approvals.json](data/study/review_approvals.json).

`build_study_weather_proxies` derives versioned hourly equal-primary proxies for **SWPP** (`KOKC`, `KICT`, `KOMA`, min `2` of `3` -> `9,490/9,504` usable), **MISO** (`KMSP`, `KDTW`, `KMSY`, min `2` of `3` -> `9,483/9,504` usable), and **ERCO** (`KDFW`, `KIAH`, `KSAT`, `KMAF`, min `3` of `4` -> `9,487/9,504` usable, retaining `5` 2-of-4 `insufficient_primaries` `NULL` hours and `NULL`-weight contributors). Backups (`KAMA`, `KIND`, `KAUS`) remain separate station-level selections excluded from composites. Combined cold Phase 2 preparation (`migrate` through `build_study_weather_proxies`) was measured on disposable SQLite at `509.236s` (~8.5 min) producing a `1,191.09 MiB` database with bit-for-bit identical warm replay.

## Evaluate full-study ADR-0009 quality gates and residuals

After preparing the study database with EIA selections (`apply_eia_study_selection`), NOAA selections (`apply_noaa_study_selection`), and 3-authority proxies (`build_study_weather_proxies`), run the read-only full-study audit command from `prototype/`:

```powershell
.\.venv\Scripts\python.exe manage.py generate_study_quality_report --settings=config.study_settings --output-markdown reports/ingestion_summary.md --overwrite
```

On macOS or Linux, use `.venv/bin/python`. This command performs zero database writes and verifies:

- Complete 2025 spine (`26,280` expected authority-hours = `8,760` x 3) separated from December 2024 warm-up (`2,232` hours = `744` x 3) with zero join multiplicity across all 83 EIA series and 13 weather stations.
- Every declared [ADR-0009](docs/decisions/pr-phase0-design/0009-quality-gates.md) annual and monthly threshold, retaining failed gates transparently in [reports/ingestion_summary.md](reports/ingestion_summary.md) (`all_gates_passed: false` across `16` disclosed failures: `ERCO` Dec 2025 `D`/`DF` at `93.55%`, `ERCO` `FUEL_UES` at `94.86%`, all `11` `SWPP` bilateral series including the `738h` Dec outage, `MISO-SIKE` at `24/5,136 = 0.47%`, and `KMAF` Oct 2025 at `83.47%`; the conditional regression sample `>= 90%` monthly gate is deferred to Phase 4).
- All `65` contiguous missing-data gaps strictly exceeding 24 UTC hours (`> 24h`), distinguishing structurally non-reporting all-blank fuels (`23` series) and pre-June `SIKE` source-absent windows from missing observations.
- Balance accounting residuals `D - (NG - TI)` (where EIA-930 `TI` represents net exports), partial component sums (`sum(fuel) - NG`, `sum(bilateral) - TI`) without zero-fill, and read-only backup-station sensitivity (`KAMA`, `KIND`, `KAUS`).

## Prepare full-study 3-authority reliability analysis

Under [Approved ADR-0057](docs/decisions/pr-phase3-study-reliability-engine/0057-full-study-reliability-analysis-and-dashboard.md) and migration `0018_analysis_hour`, apply migrations and prepare or verify the persisted full-year 2025 three-authority reliability engine (`AnalysisRun` + `26,280` normalized immutable `AnalysisHour` rows) against the prepared study database (`config.study_settings`):

```powershell
.\.venv\Scripts\python.exe manage.py migrate --settings=config.study_settings --noinput
.\.venv\Scripts\python.exe manage.py analyze_study_reliability --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py analyze_study_reliability --settings=config.study_settings
.\.venv\Scripts\python.exe manage.py analyze_study_reliability --verify-only --settings=config.study_settings
```

On macOS or Linux, use `.venv/bin/python`. Optional `--authority {all,SWPP,MISO,ERCO}` targets a single authority cohort. The cold run verifies all 2025 `D`/`DF` selections, raw payloads, and 3-authority `WeatherProxyRun` / `WeatherSelectionDecision` graphs via streaming SHA-256 digests and persists exact rational metrics (`MAE`, signed bias `DF - D`, `WAPE` returning `None` on zero actual denominator), ADR-0007 operating-clock dimensions (`local_date`, `local_hour`, `local_fold`), seasons, and exact `0°C`/`18°C`-anchored `temp_regime` bins (`freezing`, `cool`, `mild`, `warm`, `hot`, `missing`). Missing weather never excludes an eligible `D+DF` pair, and failed ADR-0009 gates (`ERCO` Dec 2025 `D`/`DF` at `93.55%`, `KMAF` Oct 2025 at `83.47%`) stay explicitly surfaced.

Measured disposable full-study benchmark (`1,261,846,528` bytes / `1,203.39 MiB` SQLite, `+8.00 MiB` added): cold build **`19.448s`** (`174.06 MiB` inner-child peak RSS), warm replay **`15.218s`** (`166.95 MiB` RSS, `reused: true`, bit-for-bit identical SQLite), `--verify-only` **`14.217s`** (`166.65 MiB` RSS, `verified: true`), fast HTTP read check **`429.75 ms`**, unfiltered 26,280-row query **`802.92 ms`**, and filtered query (`season=summer`, `local_hour=17`, `temp_regime=hot`) **`16.69 ms`**. Available 2025 paired reliability vs. matched cross-authority UTC common-hour intersection (`8,641` paired / `8,619` weather-matched hours): `SWPP` `8,736` (`MAE 2,633.40`, `Bias +2,133.36 MW`, `WAPE 7.71%` -> common `2,604.32`, `+2,098.79 MW`, `7.63%`), `MISO` `8,737` (`1,787.79`, `+1,469.24 MW`, `2.36%` -> common `1,784.59`, `+1,463.03 MW`, `2.36%`), `ERCO` `8,688` (`1,367.13`, `+662.80 MW`, `2.45%` -> common `1,367.63`, `+665.63 MW`, `2.46%`).

### Launch and inspect the full-study three-authority analyst dashboard

After `analyze_study_reliability --settings=config.study_settings` completes, serve the prepared study database locally using `config.study_settings` (which sets `GRIDFORECAST_DASHBOARD_MODE = "study"` while leaving `db.sqlite3` Phase 1 mode unchanged under `config.settings`):

```powershell
.\.venv\Scripts\python.exe manage.py runserver --settings=config.study_settings 127.0.0.1:8000
```

On macOS or Linux, use `.venv/bin/python`. Available read-only `@require_safe` endpoints:

- `/` — Server-rendered three-authority analyst dashboard (`gridforecast/study_dashboard.html`) displaying allow-listed GET filters (`authority`, `month`, `date_from`, `date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`), side-by-side **Available** vs. **Cross-Authority UTC Common Hour** KPI cards (`MAE`, signed bias `DF - D`, exact rational `<details>` fractions, and `Unavailable` on zero denominators), surfaced ADR-0009 failed quality gates alongside all 4 retrospective/proxy/vintage caveats, breakdowns by season/temperature-regime/UTC-month/local-hour, and top-25 highest-error hours linking directly to `/trace/`. Invalid query parameters return **HTTP 400** cleanly without fallback; unprepared, stale, or corrupt study runs return **HTTP 503** with zero database writes.
- `/charts/monthly_error.png`, `/charts/diurnal_profile.png`, `/charts/temp_regime.png` — Server-rendered Matplotlib `Agg` PNG charts respecting the identical validated GET filters with zero client-side JS charting libraries (`404` on unknown slugs, `400` on invalid filters, `503` when unprepared).
- `/trace/` and `/trace/<authority>/<YYYY-MM-DDTHH:00:00Z>/` — Single-hour record-to-source lineage view (`gridforecast/hour_trace.html`) resolving all candidate revisions (`D`, `DF`), `SelectionDecision` snapshots, `QualityIssue`s, `AuthorityWeatherHour`, every primary `StationHour`/`WeatherContributor` (both selected contributors and excluded slots with reasons), and HTML-escaped `SourceRecord`/`ImportRun`/`SourceArtifact`/`SourceRetrieval` metadata (`400` on invalid syntax, `404` outside prepared run windows).

## Review weather station-hour choices (W3 increment A)

After importing the EIA/NOAA development packages, export weather evidence without selecting it:

```powershell
.venv/Scripts/python.exe manage.py review_weather_selection --export "<new-review.json>"
```

POSIX uses `.venv/bin/python`. `--package-dir <directory>` selects an explicit complete development package. The command verifies retained source/locator/acquisition evidence and exports all 504 expected station-hour slots, raw candidate alternatives, QC diagnostics, ranked proposals, exclusions and prior review history. Its output gives the exact file SHA-256. Identical export reuse preserves bytes; a conflicting destination is refused. No database row is written by export, and no report is approved automatically.

Inspect the complete report and retain its SHA-256. Only after explicit authorization of those exact bytes, reviewer and reason, apply it:

```powershell
.venv/Scripts/python.exe manage.py review_weather_selection --apply "<reviewed-file.json>" --reviewed-sha256 "<reviewed-64-character-sha256>" --reviewer "<actual-reviewer>" --reason "<actual-review-reason>"
```

This appends all 504 weather review decisions atomically, including explicit missing/QC-excluded slots. Raw-identity conflicts, unsupported/malformed evidence, incomplete spine, unsuccessful imports, stale snapshots or unrelated history stop the batch. Exact replay verifies existing events without adding decisions or changing timestamps. New equal-valued evidence still requires a fresh review. There is no conflict override, backup substitution, interpolation or automatic data repair.

The ledger is [WeatherSelectionDecision](gridforecast/models/weather_review.py); [weather_selection.py](gridforecast/weather_selection.py) applies the approved quality/ranking policy. Quality accepts FM15/FM16, QC empty/1/5 and -90..60 C, excluding measurement codes 1/5/6/7/8/E. Latest usable UTC point wins, then FM16, greater lexical source code and greater numeric parent row. Blank QC means unflagged. Forecast reliability/availability is not established by this ranking. Weekly counts do not certify annual/monthly coverage gates.

Increment A implements review/selection only. Mapping/proxy persistence remains increment B; no authority-temperature result or HTTP page is produced here. The inspected development-week report was explicitly approved and applied as 504 weather selection decisions in the recorded Windows database; exact replay added none. The actual ordinary report/application and verification status is recorded in [AI_LOG.md](../AI_LOG.md), distinct from isolated tests. See the [approved W3 plan](docs/PHASE1_WEATHER_SELECTION_PLAN.md) for boundaries.

## Build reviewed hourly weather proxies (W3 increment B)

After the source imports and explicit weather review/application above, prepare the development-week weather context:

```powershell
.venv/Scripts/python.exe manage.py build_weather_proxies
.venv/Scripts/python.exe manage.py build_weather_proxies
```

POSIX uses `.venv/bin/python`; `--package-dir <directory>` selects another complete package under the same verified contract. This command does not import sources, approve revisions, create missing spine hours or select backups. It requires the existing 168 SWPP authority hours and current selected/excluded decisions for all 504 primary-station/hour slots. Missing/stale/unresolved review, source conflicts or unsuccessful imports stop preparation.

One transaction persists an immutable mapping definition with three equal primary memberships, a completed WeatherProxyRun, 504 StationHours, 168 AuthorityWeatherHours and the available WeatherContributor links. A failed build commits no partial graph. The second matching command verifies every retained row and summary, reports `reused: true` and preserves IDs/timestamps. Corruption stops without repair. Newly reviewed input identities produce a separate run; old results remain historical evidence.

At least two of KOKC/KICT/KOMA must supply reviewed points in an hour. Valid proxies retain exact Celsius as `sum(selected integer tenths) / (10 * contributor count)`; effective weights are `1 / contributor count`. With fewer than two, temperature is NULL and available contributor links have NULL effective weights. A real zero numerator remains zero. No rounding, interpolation or backup substitution occurs. The recorded ordinary July 7 00Z proxy is `784/30` C, with three source-linked points and effective weights `1/3`. All 168 stored proxy hours and 504 contributors were independently checked against the saved sources; actual execution evidence is in AI_LOG.md.

`current_weather_proxy_run()` in [weather_proxies.py](gridforecast/weather_proxies.py) returns one verified run and reason, or no current run. Always restrict authority-hour queries to that explicit run; joining every historical run multiplies hours. `AuthorityWeatherHour.temperature_c` returns a standard-library Fraction or None. Each contributor links to the selected point's actual UTC timestamp, review event, original source row and mapping evidence.

The command reports raw/QC-usable reports, selected/excluded station slots, valid/missing proxy hours, gaps and renormalized hours separately. These development-week diagnostics do not evaluate annual/monthly coverage gates. Airport station combinations remain regional observed-temperature proxies, not historical weather forecasts or direct balancing-authority-wide exposure. Persisted forecast errors and the Django page are separate stages implemented below. Actual ordinary build/reuse and source checks are recorded in [AI_LOG.md](../AI_LOG.md).

## Prepare persisted paired-error analysis

After the EIA/NOAA import, explicit electricity/weather review and W3 proxy preparation above, use the existing Python 3.12 environment and process secret from setup. From `prototype/` on Windows:

```powershell
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py analyze_reliability_slice
.\.venv\Scripts\python.exe manage.py analyze_reliability_slice
```

On macOS/Linux use `.venv/bin/python` for the same commands. Native verification platforms and actual results are recorded in [AI_LOG.md](../AI_LOG.md). The command is restricted to the approved 168-hour SWPP development week; it does not prepare the full three-authority year. An optional `--weather-package-dir PATH` selects an explicit complete W3 package for verification.

The first successful call saves an immutable `AnalysisRun`; identical subsequent calls verify exact reuse and return `reused: true` with the same run ID/time. Output includes configuration/input/result digests, counts and exact metric fractions. Explicit preparation recalculates results for verification; it is not normal server startup. Missing/stale/corrupt prerequisites stop clearly without importing, approving, rebuilding weather or repairing evidence. New current input identities require a separate run and retain old results.

The paired sample uses eligible selected D/DF hours. A separately labeled weather-matched sample also requires a usable observed-temperature proxy. Missing weather does not remove an eligible electricity pair from the paired summary. Results retain hourly actuals/DF/errors, both sample memberships, quality diagnostics, exclusions and provenance references. MAE and signed bias use MW; WAPE uses percent and `sum(abs(actual))`. Empty samples and zero WAPE denominators have explicit NULL/reason values. Fractions are exact and unrounded; positive bias means archived forecast exceeds actual demand.

A side-effect-free shell lookup is available after preparation:

```python
from gridforecast.reliability import current_reliability_run
run, reason = current_reliability_run()
print(reason)
if run is not None:
    print(run.results["summary"])
    print(run.results["samples"]["paired"])
```

This read checks current identity and retained evidence without calculating reliability metrics or writing. Annual/monthly quality gates are explicitly not evaluated by a one-week sample. Archived forecasts lack verified issue/vintage evidence; observed station combinations are regional proxies. The root Django page consumes this verified read. See [ADR-0037](docs/decisions/pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md), the [analysis plan](docs/PHASE1_RELIABILITY_PLAN.md) and [tests](gridforecast/tests/test_reliability.py).

## View the prepared development-week results

Preparation is separate from serving. On a new migrated database, follow the EIA import and explicit electricity-review instructions above, then the NOAA import, explicit weather review and proxy-build instructions. Review reports must be inspected and explicitly authorized; successful import does not grant selection approval. Once those prerequisites are current, run `analyze_reliability_slice` separately as documented above. This is the bounded SWPP week, not the final full-study startup.

After preparation and process-secret setup, serve locally:

```powershell
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8000
```

POSIX uses `.venv/bin/python`. Open the root URL and inspect the paired and weather-matched summaries, then the hourly comparisons. All displayed timestamps are canonical UTC interval starts. Positive signed error means forecast exceeds actual. Metrics and temperatures display two decimals with half-up rounding; exact fractions remain available in details. Missing values retain reasons and never become zero.

For the anchor at `2025-07-07T00:00:00Z`, expand **Trace this hour**. Candidate/source links lead to original source locators and time labels; weather contributors retain station IDs, decisions and exact weights. Shared import/artifact sections identify transformations, parent hashes and recorded acquisition URLs/times. Source URLs display as escaped text. The first authentic saved-package comparison is 43,926 MW actual versus 46,798 MW forecast, a +2,872 MW error; weather is 784/30 °C, displayed 26.13 °C. These are development-week examples, not annual results.

On later launches, reuse the same prepared database. Each request reads current candidates, decisions and linked evidence in batches and compares them with the saved analysis and weather runs. It checks the NOAA package file hashes against the retained import identities and checks live report and contributor evidence against the prepared run. The preparation commands parse the NOAA source rows and verify them against SQLite. Missing, stale or corrupt prerequisites return HTTP 503 with a reason. See the preparation and review instructions above to resolve that reason. Baseline and updated Windows timings are recorded in the [AI log](../AI_LOG.md).

Run page checks with `.venv/Scripts/python.exe manage.py test gridforecast.tests.test_slice --verbosity 2` (POSIX executable as above). Tests prepare authentic fixtures only in an isolated test database; they do not authorize ordinary-data reviews. See the [delivery plan](docs/PHASE1_DJANGO_PLAN.md) for actual acceptance status and the [Django guide](docs/DJANGO_GUIDE.md#6-http-request-lifecycle) for the request flow.

## Data, limitations, and next tasks

The authentic bounded EIA source package/import is implemented; it uses the saved official parent and adds no new source download or API call. Task A/B/C foundations are merged. Initial electricity selection's export/apply workflow was reviewed and explicitly applied in the recorded Windows environment: 336 decisions support 168 selected pairs there. W1 adds the weather report schema and B1 adds exact temperature candidate storage; NOAA source packaging/import (B2) is now implemented. Weather review and hourly proxy construction (W3) are implemented; persisted forecast-error analysis is implemented under ADR-0037 and its bounded Django delivery is implemented under the approved delivery plan. Initial-selection staged inspection and commit/push authorization are confirmed; actual Git outcomes are reported separately; see the [selection decision/results](docs/decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md), [EIA import plan/results](docs/PHASE1_EIA_IMPORT_PLAN.md), [weather sequence](docs/decisions/pr-phase1-weather-schema/0029-weather-report-schema.md#phase-1-weather-sequence) and [phase roadmap](docs/IMPLEMENTATION_PLAN.md).

The finalized [ADR-0017](docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md) / [ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) / [ADR-0059](docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md) contract uses committed frozen full-study source extracts/manifests ([data/study/eia-2025/](data/study/eia-2025/README.md), [data/study/noaa-2025/](data/study/noaa-2025/README.md), [review_approvals.json](data/study/review_approvals.json)) and separate official-source reconstruction commands (`build_eia_study`, `build_noaa_study`). `python manage.py review_demo` prepares the complete 2025 three-authority database once and reuses matching persisted results on warm startup without requiring an external audit directory, API key, or prebuilt database.

W3 increment A now provides weather review/export/apply/current-selection services under Approved ADR-0035. Actual review approval and proxy construction are separate; the earlier W1/W2 descriptions above retain their narrower task boundaries. Codex (GPT-6) implemented increment A under explicit developer authorization; actual tests, generated-code review and remaining developer participation are recorded separately in the AI log.

W3 increment B adds the approved ADR-0036 mapping/derived models, atomic build/reuse and current-run verification. Codex (GPT-6) implemented this scope and its tests/documentation under explicit developer authorization. Actual verification and pending developer explanation/practical/full-diff review are recorded separately in AI_LOG.md; generated code and passing tests do not establish developer understanding or acceptance.

Full-study data documentation records official EIA/NOAA URLs, retrieval times, hashes, terms, raw interval labels, transformations, and missingness. Existing coverage failures remain disclosed; NOAA temperatures are regional point-observation proxies. Archived values may be revised and historical issue times are unverified. Phase 4 regression results are labeled **Retrospective under availability assumptions**, with no as-issued backtest, operational-alert, or improvement claim, and honestly report that the 168h seasonal-naive baseline outperformed fixed-fit OLS in MAE across all three authorities ([reports/model_evaluation.md](reports/model_evaluation.md)).

## AI use and review

Two AI coding tools contributed under developer supervision, ADR checkpoints, staged-diff inspection, and comprehension checks logged in [AI_LOG.md](../AI_LOG.md):

- **Codex (GPT-6):** Assisted with Phase 0 governance/ADRs (`0001`–`0021`), Phase 1 runtime/schema/provenance/import/selection/weather/slice Django delivery (`ADRs 0022`–`0037`), and early Phase 2 record-family slices (`ADRs 0038`–`0054`).
- **Antigravity (Gemini 4 Neon):** Assisted with Phase 2 full-study EIA selection/interchange, 13-station NOAA package/selection/proxies, and ADR-0009 quality audit (`ADRs 0055`–`0056`, PRs #37–#40), Phase 3 three-authority reliability engine, dashboard, Matplotlib charts, and `/trace/` lineage (`ADR-0057`, PRs #41–#42), Phase 4 availability ledger, August 31 OLS vs. 168h seasonal-naive evaluation, and `/models/` (`ADR-0058`, PRs #43–#44), and Phase 5 `review_demo` persistent reviewer startup (`ADR-0059`, PR #45).

Detailed per-session dates, file lists, developer review/approvals, comprehension exercises, and exact test/benchmark outputs live in [AI_LOG.md](../AI_LOG.md). Historical Phase 1 task summaries follow below for reference.

For Django delivery, Codex (GPT-6) implemented the approved ten-file plan: the selector/view/route/template, HTTP and authentic source-to-page tests, and operational/learning documentation. Actual checks, the developer's scoped explanations/practical modification, reported browser/narrow-window/expanded-evidence inspection and complete generated/staged-diff review are recorded in [AI_LOG.md](../AI_LOG.md). The developer explicitly authorized commit/push after staged inspection; actual publication outcomes are supplied by Git history/completion output. Agent verification alone does not establish developer understanding or acceptance.

Codex (GPT-6) assisted with the runtime plan, dependency evidence, scaffold, authority/hour, provenance and electricity/revision models/migrations, configuration identity, bounded registration/selection helpers, synthetic tests, documentation and verification. The developer explicitly approved the runtime plan/pins and completed its recorded staged reviews and debugging exercise. Task A's concrete plan was separately approved on November 12, 2026; scoped student answers, a changed-fixture debugging exercise, full-diff review and explicit commit authorization of the supplied staged package are recorded. Task B's ADRs/plan and its discovery-test scope exception were explicitly approved November 13; scoped student answers and a changed-fixture/restored 48-test rerun are recorded separately from agent checks. Full/staged diff review and commit/push authorization are recorded for Task B; Git history and completion output supply publication outcomes. Task C's ADRs 0024/0025 and exact plan were explicitly approved November 13; scoped answers and a changed-fixture/restored 92-test student pass in 1.256s are recorded, with full/staged diff inspection and explicit commit/push/draft PR authorization now recorded. Actual outcomes follow in Git/PR records. Draft-PR publication needs separate direction. Actual commands/results and student review activities are recorded in [AI_LOG.md](../AI_LOG.md); generated explanations and passing agent tests do not establish student understanding.

Read the code-grounded [Django guide](docs/DJANGO_GUIDE.md), [implementation roadmap](docs/IMPLEMENTATION_PLAN.md), and [governing ADR index](docs/decisions/pr-phase0-design/README.md). Student explanation, a practical modification, and rerun checks remain separate review evidence.

For the EIA import, Codex (GPT-6) implemented the developer-approved ADRs 0026/0027 and exact plan, including raw-byte packaging, commands, transaction/reuse services, synthetic/authentic tests, documentation and verification. Scoped student answers, a restored 124-test pass and full/staged diff review are recorded separately in AI_LOG.md. For initial selection, Codex implemented approved ADR-0028's service, command, isolated tests and documentation. Its scoped answer/practical exercise, restored 153-test student pass, full generated-diff review and explicit report approval are recorded. Codex executed the authorized ordinary application/replay/anchor checks. Staged inspection and commit/push authorization are confirmed; actual Git outcomes are reported separately. No broader understanding is inferred.

For W1, Codex (GPT-6) implemented approved ADR-0029's two weather models, generated migration, 24 synthetic tests, the discovery-only existing-test update and documentation. The student supplied scoped schema answers, a pre-run practical prediction, the deliberate timestamp-validation error, a corrected explanation and a restored **177-test pass in 16.311s**. Agent inspection confirmed restoration and that all five code/test/migration diffs match the original agent-tested patch. This is separate from the agent's 16.323s pass. The student confirmed full generated-diff review, explicitly authorized commit/push and then confirmed staged inspection. Actual Git outcomes are reported separately. Broader understanding is not inferred.

For B1, Codex (GPT-6) implemented the approved STATION mapping correction, exact temperature helper/field, migration and synthetic tests, and updated the operational/learning documentation. Agent verification and pending developer practical/diff review are recorded in [AI_LOG.md](../AI_LOG.md); implementation approval is not a claim of generated-code review or comprehension.

For B2, Codex (GPT-6) implemented the approved offline NOAA package/parser, station import/reuse executor, two commands and thirty tests. ADR-0034 records the developer-selected source recovery, and actual checks are in [AI_LOG.md](../AI_LOG.md). B2 practical modification/passing rerun and full-diff inspection are recorded; staged inspection and explicit commit/push authorization are confirmed; the branch is published in [Draft PR #15](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/15), awaiting developer merge; Broader source-tracing understanding remains a guided learning task, as recorded in AI_LOG.md.

For paired-error analysis, Codex (GPT-6) implemented explicitly approved ADR-0037 and the bounded plan: one model/schema migration, exact metric/evidence services, a command, tests and operational/learning documentation. Actual verification is recorded in [AI_LOG.md](../AI_LOG.md); developer practical participation, generated-code acceptance and Git publication remain separate.
