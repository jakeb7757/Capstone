# GridForecast prototype

GridForecast's approved purpose is retrospective archived-forecast reliability across SWPP, MISO, and ERCO for 2025, with NOAA observed-temperature proxies and a separate qualified regression benchmark. This replaces the historical proposal's SPP-only prospective emphasis; see the [instructor greenlight](../feedback/proposal-addendum-2026-11-07.md) and [approved design](docs/PHASE0_DESIGN.md).

## Current status

The Python/Django/SQLite runtime now includes `Authority` and `AuthorityHour`, with an initial schema migration and synthetic database/time tests under the approved [Task A plan](docs/PHASE1_ELECTRICITY_SCHEMA_PLAN.md). These tables represent authority identity and expected UTC intervals; they contain no source observations or seeded records. The student reviewed the Task A diff and explicitly authorized its supplied staged package for commit.

The server starts, but `/` returns **404** because there are no application routes yet. No source dataset, observation models, importer, analysis, chart, or dashboard is implemented. `review_demo` does not exist yet.

The final application must demonstrate official sources → validated relational data → useful analysis → Django output (SS → DM → BA → SS). Without SS there is no acquisition or delivery, without DM there is no validated relational evidence, and without BA there is no forecast-reliability analysis. This scaffold does not yet demonstrate that chain. CN deployment/authentication remain one-year projections.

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

Open `http://127.0.0.1:8000/` while the server runs; **404 is expected**. Stop it with Ctrl+C. The explicit loopback address keeps this development server local. Allowed HTTP hosts are `127.0.0.1` and `localhost`; the development server is not a production deployment.

`DJANGO_SECRET_KEY` is required and must not be blank. Set it again in a new shell. The [.env.example](.env.example) file describes variables only; neither it nor a copied `.env` is automatically loaded. There is no dotenv dependency. `DEBUG` defaults to false. To opt into local diagnostic pages, set `$env:DJANGO_DEBUG = '1'` in PowerShell or `export DJANGO_DEBUG=1` in a POSIX shell before starting the server. Only the exact value `1` enables it.

`check` should report no issues. On a clean database, `migrate --noinput` applies `gridforecast.0001_initial`, creating `gridforecast_authority` and `gridforecast_authorityhour` plus Django's migration bookkeeping. Subsequent runs report no migrations to apply. The migration inserts no authorities or hours. SQLite is the ignored local `db.sqlite3`; no admin account/session/auth tables are created. Templates retain Django's default autoescaping.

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

## Data, limitations, and next tasks

No source data has been downloaded or packaged; there are no import/analysis commands to run yet. After Task A review, Tasks B/C require decisions and plans for provenance/import identity, separate demand/archived-forecast candidates and explicit revision/quality handling. NOAA weather and persisted forecast errors delivered through Django follow under separately approved small tasks. See the [electricity schema plan](docs/PHASE1_ELECTRICITY_SCHEMA_PLAN.md) and [phase roadmap](docs/IMPLEMENTATION_PLAN.md).

The final [ADR-0017](docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md) / [ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) contract requires committed full-study source extracts/manifests and official-source reconstruction tools. After dependencies are installed, `review_demo` must eventually prepare the full available 2025 three-authority data once and reuse persisted results on matching warm starts. It is planned, not runnable now. No external audit directory, API key, or prebuilt database will be an ordinary reviewer prerequisite.

Future data documentation must include official EIA/NOAA URLs, retrieval times, hashes, terms, raw interval labels, transformations, and missingness. Existing coverage failures remain disclosed; NOAA temperatures are regional point-observation proxies. Archived values may be revised and historical issue times are unverified. Regression must be labeled **retrospective under availability assumptions**, with no as-issued backtest, operational-alert, or improvement claim. No data or model results exist in this scaffold.

## AI use and review

Codex (GPT-6) assisted with the runtime plan, dependency evidence, scaffold, initial authority/hour models/migration, synthetic tests, documentation and verification. The developer explicitly approved the runtime plan/pins and completed its recorded staged reviews and debugging exercise. Task A's concrete plan was separately approved on November 12, 2026; scoped student answers, a changed-fixture debugging exercise, full-diff review and explicit commit authorization of the supplied staged package are recorded. Actual commands/results and student review activities are recorded in [AI_LOG.md](../AI_LOG.md); generated explanations and passing agent tests do not establish student understanding.

Read the code-grounded [Django guide](docs/DJANGO_GUIDE.md), [implementation roadmap](docs/IMPLEMENTATION_PLAN.md), and [governing ADR index](docs/decisions/pr-phase0-design/README.md). Student explanation, a practical modification, and rerun checks remain separate review evidence.
