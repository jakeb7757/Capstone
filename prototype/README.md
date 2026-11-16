# GridForecast prototype

GridForecast's approved purpose is retrospective archived-forecast reliability across SWPP, MISO, and ERCO for 2025, with NOAA observed-temperature proxies and a separate qualified regression benchmark. This replaces the historical proposal's SPP-only prospective emphasis; see the [instructor greenlight](../feedback/proposal-addendum-2026-11-07.md) and [approved design](docs/PHASE0_DESIGN.md).

## Current status

The Python/Django/SQLite runtime now includes `Authority` and `AuthorityHour`, with an initial schema migration and synthetic database/time tests under the approved [Task A plan](docs/PHASE1_ELECTRICITY_SCHEMA_PLAN.md). These tables represent authority identity and expected UTC intervals; observations live in separate families and migrations seed no data. The student reviewed the Task A diff and explicitly authorized its supplied staged package for commit.

Approved [Task B](docs/PHASE1_PROVENANCE_PLAN.md) adds `SourceArtifact`, `SourceRetrieval`, `ImportRun` and `SourceRecord`, migration `0002_source_provenance`, and a pure configuration identity helper under ADRs 0022/0023. At Task B verification, 48 combined synthetic tests passed on Windows and the ordinary database was empty. Scoped student answers and a changed-fixture/restored 48-test pass are recorded. The student reviewed the full and staged diffs and explicitly authorized commit/push.

Approved [Task C](docs/PHASE1_OBSERVATION_SELECTION_PLAN.md) adds separate demand/archived-forecast candidates, SeriesDefinition, QualityIssue and SelectionDecision, migration `0003_electricity_selection`, exact whole-MW registration and explicit revision review under ADRs 0024/0025. At Task C verification, **92 synthetic tests passed on Windows** and all eleven ordinary tables were empty. Scoped student answers and a changed-fixture/restored **92-test student pass in 1.256s** are recorded separately from agent verification. The student confirmed full/staged diff inspection and explicitly authorized commit, push and draft PR publication; actual outcomes follow in Git/PR records.

The bounded EIA development package and build/import commands are implemented under approved [ADRs 0026/0027 and plan](docs/PHASE1_EIA_IMPORT_PLAN.md). **124 tests passed on Windows**. The ordinary database now holds 168 source-linked demand and 168 archived-forecast candidates; an identical rerun preserved all counts/timestamps. No revisions were selected automatically. Scoped student answers, the explained changed-fixture failure and a restored **124-test student pass in 11.152s** are recorded; full generated diff review is confirmed; staged follow-up inspection is confirmed.

The server starts, but `/` returns **404** because there are no application routes yet. Weather, persisted analysis, charts/dashboard and final full-study `review_demo` remain unimplemented.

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

`check` should report no issues. On a clean database, `migrate --noinput` applies `gridforecast.0001_initial`, `gridforecast.0002_source_provenance` and `gridforecast.0003_electricity_selection`, creating eleven application tables plus Django's migration bookkeeping. Subsequent runs report no migrations to apply. The migrations insert no source, authority, hour or selection records. SQLite is the ignored local `db.sqlite3`; no admin account/session/auth tables are created. Templates retain Django's default autoescaping.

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
| SeriesDefinition | Authority + family + product; initially D/DF in MW only |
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

Observed ordinary-database results: one SWPP authority, 168 expected hours, two artifacts, one actual parent retrieval, one succeeded logical run, two series, 168 SourceRecords and 168 candidates per D/DF family. This saved week produced no numeric issues/conflicts/gaps and **zero SelectionDecisions**. Success means input processing completed, not that the data passed all scientific quality gates or were reviewed for selection. The anchor is D=43,926 / DF=46,798 MW at 2025-07-07T00:00Z, parent logical record 216567; original ending `07/07/2025 1:00:00 AM` is retained.

The executor commits pending run/provenance before an atomic load. Catchable load failures roll back new data and retain failed-run evidence when status recording is available. Interrupted/unavailable status recording can leave pending. Existing failed/pending runs stop with no automatic retry/reset/delete. Successful reuse detects missing/contradictory raw/candidate evidence without repair or rewriting later quality/selection history. Call the executor outside an enclosing atomic block; serialized local writes are the supported scope.

Run the **current combined 124-test suite** from prototype/ after secret setup:

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

The agent ran all 124 tests on Windows in **13.341s**, OK: 32 new source/lifecycle tests plus prior 92. The suite includes one authentic-bundle acceptance test; other fixtures are explicitly synthetic. The isolated database was migrated from empty and destroyed by Django. Ordinary real import/reimport and an independent parent byte-span/hash audit also passed. No new schema migration or dependency was added. The student supplied scoped answers, explained the deliberate fixture failure and reported a restored **124-test pass in 11.152s**, separately from agent verification. Full generated diff review is confirmed; staged follow-up inspection is confirmed. No weather, persisted analytical metric, HTTP/browser, regression, annual/cross-authority or macOS/Linux importer execution is claimed.

## Data, limitations, and next tasks

The authentic bounded EIA source package/import is implemented; it uses the saved official parent and adds no new source download or API call. Task A/B/C foundations are merged. The ordinary database contains real electricity candidates, with no SelectionDecisions. Explicit initial selection, NOAA weather, persisted analysis and Django delivery remain separate approved/planned tasks. The student confirmed the complete importer diff; staged follow-up inspection is confirmed; see the [EIA import plan/results](docs/PHASE1_EIA_IMPORT_PLAN.md) and [phase roadmap](docs/IMPLEMENTATION_PLAN.md).

The final [ADR-0017](docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md) / [ADR-0021](docs/decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) contract requires committed full-study source extracts/manifests and official-source reconstruction tools. After dependencies are installed, `review_demo` must eventually prepare the full available 2025 three-authority data once and reuse persisted results on matching warm starts. It is planned, not runnable now. No external audit directory, API key, or prebuilt database will be an ordinary reviewer prerequisite.

Future data documentation must include official EIA/NOAA URLs, retrieval times, hashes, terms, raw interval labels, transformations, and missingness. Existing coverage failures remain disclosed; NOAA temperatures are regional point-observation proxies. Archived values may be revised and historical issue times are unverified. Regression must be labeled **retrospective under availability assumptions**, with no as-issued backtest, operational-alert, or improvement claim. No data or model results exist in this scaffold.

## AI use and review

Codex (GPT-6) assisted with the runtime plan, dependency evidence, scaffold, authority/hour, provenance and electricity/revision models/migrations, configuration identity, bounded registration/selection helpers, synthetic tests, documentation and verification. The developer explicitly approved the runtime plan/pins and completed its recorded staged reviews and debugging exercise. Task A's concrete plan was separately approved on November 12, 2026; scoped student answers, a changed-fixture debugging exercise, full-diff review and explicit commit authorization of the supplied staged package are recorded. Task B's ADRs/plan and its discovery-test scope exception were explicitly approved November 13; scoped student answers and a changed-fixture/restored 48-test rerun are recorded separately from agent checks. Full/staged diff review and commit/push authorization are recorded for Task B; Git history and completion output supply publication outcomes. Task C's ADRs 0024/0025 and exact plan were explicitly approved November 13; scoped answers and a changed-fixture/restored 92-test student pass in 1.256s are recorded, with full/staged diff inspection and explicit commit/push/draft PR authorization now recorded. Actual outcomes follow in Git/PR records. Draft-PR publication needs separate direction. Actual commands/results and student review activities are recorded in [AI_LOG.md](../AI_LOG.md); generated explanations and passing agent tests do not establish student understanding.

Read the code-grounded [Django guide](docs/DJANGO_GUIDE.md), [implementation roadmap](docs/IMPLEMENTATION_PLAN.md), and [governing ADR index](docs/decisions/pr-phase0-design/README.md). Student explanation, a practical modification, and rerun checks remain separate review evidence.

For the EIA import, Codex (GPT-6) implemented the developer-approved ADRs 0026/0027 and exact plan, including raw-byte packaging, commands, transaction/reuse services, synthetic/authentic tests, documentation and verification. The student has approved these decisions/plan, not yet the generated importer code or its full/staged diffs. Actual checks and later student attempts belong in AI_LOG.md; the prior Task C student pass is not a new importer rerun.
