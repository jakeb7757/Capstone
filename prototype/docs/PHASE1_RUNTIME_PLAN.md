# Phase 1 — Approved first runtime task

**Status:** Runtime implemented and agent verification passed on Windows. Developer approved the plan/pins, completed the initial explanation/debugging exercise, inspected both atomic staged packages, and explicitly authorized each commit on November 12, 2026. Publication is not authorized; the complete authentic data-to-page slice remains subsequent work.

**Prepared for review:** November 12, 2026, on `chore/phase1-runtime`. Dependency metadata and a Windows resolver dry run were checked before approval. The proposal below is retained as the approved implementation contract; actual execution outcomes are recorded at the end.

## Objective

Establish a clean Python 3.12/Django/SQLite runtime under prototype/ so the next small tasks can implement the approved authentic vertical slice. Do not ingest data, fit models, build dashboard pages, or introduce multi-user services in this task.

## Governing decisions

Use the [Phase 0 decision index](decisions/pr-phase0-design/README.md), particularly ADRs 0001, 0002, 0013, 0014, 0018 and 0020. The first real slice follows ADR-0016; final full-study distribution/startup follow ADRs 0017/0021.

Before installation, propose exact compatible dependency pins and show the evidence supporting Python 3.12 compatibility. Approved ADR-0013's stack is not approval of unspecified version numbers. If version selection introduces a substantive dependency choice beyond that decision, document it in the next globally numbered Proposed ADR and obtain approval first.

The proposal below stays within those approved decisions: one local Django application, SQLite, the declared scientific/test stack, and the already approved openpyxl/tzdata support packages. No new ADR is proposed. A new framework, service, configuration dependency, or substantive behavior beyond these decisions would reopen the ADR gate.

## Exact dependency proposal

Use Python **3.12**. The available base interpreter reports **3.12.14**, pip **26.2.2**, and SQLite **3.53.1**. It is AMD64 CPython on a Windows 11 ARM64 host; pip selected Windows AMD64 wheels. Native Windows ARM64 Python has not been checked. Create a new `prototype/.venv` without system site packages; do not reuse the external feasibility-audit environment. These machine paths are preparation evidence, not clean-clone prerequisites.

Direct/supporting pins and published `Requires-Python`, inspected November 12:

| Package | Proposed pin | Requires-Python | Purpose |
|---|---|---|---|
| Django | 5.2.19 | >=3.10 | Supported LTS web framework |
| pandas | 3.1.1 | >=3.11 | Tabular preparation/analysis |
| numpy | 2.5.4 | >=3.12 | Numerical arrays |
| requests | 2.34.2 | >=3.10 | Explicit official-source retrieval in later tasks |
| scikit-learn | 1.9.1 | >=3.11 | Approved later OLS experiment |
| matplotlib | 3.11.2 | >=3.11 | Approved later charts |
| pytest | 9.2.0 | >=3.10 | Approved test tool |
| openpyxl | 3.1.5 | >=3.8 | Official workbook supplements |
| tzdata | 2026.6 | >=2 | Timezone database, including Windows |

Sources: each release's [PyPI JSON metadata](https://docs.pypi.org/api/json/) at `https://pypi.org/pypi/<package>/<version>/json`; [Django support table](https://www.djangoproject.com/download/) and [Python compatibility](https://docs.djangoproject.com/en/5.2/faq/install/). Django lists 5.2.19 as its current 5.2 LTS patch with extended support through April 2028. Select it for the supported LTS line rather than automatically choosing the newest feature series. The other listed pins are published stable releases inspected for this proposal, not copied audit versions. SQLite ships with Python and is not a separate pip dependency.

All nine have a universal wheel or a CPython 3.12 Windows AMD64 wheel. Pip successfully resolved their dependency closure using metadata only on the available interpreter. Its preliminary result contains 33 packages. In `requirements.txt`, keep the nine direct pins above and these 24 transitive pins in a labeled section:

```text
asgiref==3.13.0
certifi==2026.10.23
charset-normalizer==3.5.2
cloudpickle==3.1.2
colorama==0.4.6; sys_platform == "win32"
contourpy==1.4.0
cycler==0.12.1
et-xmlfile==2.0.0
fonttools==4.68.0
idna==3.20
iniconfig==2.3.1
joblib==1.6.0
kiwisolver==1.5.1
narwhals==2.28.0
packaging==26.3
pillow==13.0.0
pluggy==1.7.0
pygments==2.21.0
pyparsing==3.3.3
python-dateutil==4.0.0
scipy==1.18.1
sqlparse==0.6.1
threadpoolctl==3.8.0
urllib3==2.8.0
```

This pins required library support, not new application services. Keep tzdata explicit on all platforms for timezone availability and colorama conditional as requested by pytest's Windows dependency metadata. Do not install optional package extras or add pytest-django/python-dotenv. Later Django database tests can use Django's already planned test runner.

Resolver verification actually performed (PowerShell; `python` below denotes the inspected base Python 3.12.14 executable):

```powershell
python -m pip --isolated install --dry-run --ignore-installed --only-binary=:all: --no-cache-dir --index-url https://pypi.org/simple --report "$env:TEMP/gridforecast-phase1-resolution-windows.json" Django==5.2.19 pandas==3.1.1 numpy==2.5.4 requests==2.34.2 scikit-learn==1.9.1 matplotlib==3.11.2 pytest==9.2.0 openpyxl==3.1.5 tzdata==2026.6
```

Exit 0; downloaded wheel metadata, wrote a temporary report, and installed no packages. `--ignore-installed` prevents the base environment from satisfying requirements accidentally. A clean install, runtime imports, `pip check`, and macOS/Linux execution are **not yet verified**. If installation exposes a conflict, stop and present revised pins before proceeding; do not silently change them.

## Proposed files

| Files under prototype/ unless stated | Purpose |
|---|---|
| requirements.txt | The proposed nine direct/supporting and 24 transitive pins above, with purpose/conditional marker comments |
| manage.py; config/__init__.py, settings.py, urls.py, asgi.py, wsgi.py | Minimal local Django entry points and configuration |
| gridforecast/__init__.py, apps.py | Single application registration; data models come in later approved tasks |
| .env.example | Nonsecret configuration examples; no actual key/password |
| README.md | Exact Python/environment/dependency/check/migration/run instructions and current limitations |
| docs/DJANGO_GUIDE.md | Explanations grounded in the actual runtime files and request/management-command paths |
| Root .gitignore and AI_LOG.md | Explicitly ignore generated environments, local DB/secrets/caches as needed; log actual work/verification |
| docs/PHASE1_RUNTIME_PLAN.md | Record actual approval/check outcomes without changing proposed work into a completed claim prematurely |

Keep settings explainable. Review any default Django contrib apps and migrations rather than adding deferred account/admin capability without a task need. Do not add speculative schema or copied audit code.

## Concrete runtime behavior for approval

- Register only `gridforecast.apps.GridforecastConfig`. Leave Django admin, auth, contenttypes, sessions, messages, and staticfiles out of this scaffold because this task has no account, generic-relation, session, or static-asset need. Do not create models/migrations just to produce a nonempty migration run. `migrate --noinput` may correctly report no migrations to apply; it does not verify the future relational schema.
- Store the local SQLite file at `prototype/db.sqlite3`; use `USE_TZ=True` and `TIME_ZONE="UTC"`. Later authority operating-clock rules remain governed by ADR-0007 and are not implemented here.
- Read `DJANGO_SECRET_KEY` from the process environment and stop with a clear configuration error if absent or blank. Use no committed secret or default key. Set `DEBUG=False` by default and enable it only with explicit `DJANGO_DEBUG=1` for local development. Fix allowed hosts to `127.0.0.1` and `localhost` and document the loopback server command.
- Keep SecurityMiddleware, CommonMiddleware, CsrfViewMiddleware, and XFrameOptionsMiddleware. Omit session/auth/message middleware alongside their excluded applications. Retain Django template autoescaping with the standard Django template backend and app-template discovery for the approved later slice.
- Keep `urlpatterns` empty in this runtime task. A request to `/` returns 404; server startup is the acceptance result. No placeholder dashboard, analytics view, or custom health endpoint is needed.
- Provide standard manage.py, ASGI, and WSGI entry points. `.env.example` explains the environment variables, with a nonsecret placeholder; it is documentation, not an automatically loaded file. README gives PowerShell and POSIX shell examples for setting a locally generated key without printing or committing it, and explains the optional Windows launcher fallback.
- Add scoped ignore rules for `prototype/.venv/`, Python caches, pytest caches, local SQLite files/journals, and local `.env` files while retaining `.env.example`. Verify representative paths with `git check-ignore --no-index` rather than creating sample secrets/databases. Preserve all existing ignore rules and portfolio files.
- Keep README explicit about runtime-only status, absent source data/analysis/review_demo, the later full-study contract, and Codex/GPT-6 contributions linked to AI_LOG.md. Ground DJANGO_GUIDE.md in these actual settings, app registration, entry points, migration behavior, and URL resolution.

## Acceptance and reproducible verification

After the developer approves the file plan and exact pins:

1. Create a clean Python 3.12 environment and install the reviewed requirements using the documented cross-platform instructions.
2. From prototype/, run `python --version`, `python -m pip check`, `python manage.py check`, and `python manage.py migrate --noinput`. Record exact commands, OS/interpreter/versions and actual results.
3. Start the local server with `python manage.py runserver 127.0.0.1:8000`; verify it starts cleanly and stop it. A working analytics page is a later slice acceptance criterion, not a claim for this runtime task.
4. Review configuration and staged scope for secrets, unsafe host/exposure settings, generated data and accidental dependencies. No application/data/model tests are claimed until those components exist.
5. Have the developer explain the entry points/settings/URLs and attempt a small change/debugging exercise; log the attempt before providing answers.

Also verify package imports and `zoneinfo.ZoneInfo("America/Chicago")`; check that missing/blank secrets fail, default DEBUG is false, and explicit local DEBUG is true. Confirm `/` returns the expected 404 and an unapproved Host is rejected. Use temporary smoke checks instead of adding a scaffold-only test suite. No production deployment check is claimed for the local development server. Record Windows results honestly; cross-platform instructions are not proof of macOS/Linux execution.

Proposed acceptance commands from `prototype/`, after environment setup and approved installation:

```console
python --version
python -m pip install -r requirements.txt
python -m pip check
python manage.py check
python manage.py migrate --noinput
python manage.py runserver 127.0.0.1:8000
```

No application/data/model checks have run at this planning stage. The runtime task is complete only after the installed runtime checks and student exercise have recorded outcomes; the authentic SS → DM → BA → SS slice remains subsequent work.

**Risks:** dependency compatibility, Windows timezone support, unwanted default Django components, and confusing runtime scaffolding with a completed synthesis prototype.

**Rejected alternatives:** building ingestion/models/UI at once; copying the external audit into Django; selecting unpinned latest packages; adding a separate frontend/database service.

Additional rejected alternatives: keeping Django's account/admin/session defaults without a task need; installing a dotenv helper for two environment variables; using an existing environment with system packages; treating successful dependency resolution as successful runtime verification. Current scientific-library releases may introduce API differences; import/runtime checks and later task-specific tests remain necessary.

## Atomic review/commit boundaries

1. **Prepare the runtime task proposal:** only this plan and root AI_LOG.md. Proposed subject: `Plan the Phase 1 runtime setup`. Checks: `git diff --check`, local Markdown file-link checks, explicit diff/scope review, and the metadata/resolver evidence above. This is the current documentation-only change.
2. **Establish the approved local runtime:** the runtime/configuration/requirements files and their matching ignore, README, guide, plan-status, and log updates form one runnable setup change. Proposed subject: `Establish the local Django runtime`. Run the acceptance checks above before proposing staging. This is one runtime concern; ingestion, schema, and UI each get later tasks/commits.

For each commit, show status/full relevant diff/check results and named contents before staging, then let the student inspect `git diff --staged` before committing. Commit only with explicit authorization; pushing and draft PR creation remain separately authorized actions. Do not merge, approve, or mark ready. Planning approval does not constitute staged-diff review or a comprehension result.

## Execution results — November 12, 2026

Implemented the approved file/configuration/pin contract without a new ADR or pin change. Created a fresh `prototype/.venv` with the inspected Python 3.12.14 base interpreter using `-m venv .venv`. Its configuration confirms `include-system-site-packages = false`; bundled pip is 25.0.1. Installed all 33 exact pins with `.venv/Scripts/python.exe -m pip install -r requirements.txt`. Sandbox network access initially failed; the approved outside-sandbox retry succeeded.

Runtime verification from `prototype/` used the temporary, inspectable acceptance script:

```powershell
.\.venv\Scripts\python.exe -X utf8 'C:/Users/jquie/AppData/Local/Temp/gridforecast-runtime-smoke.py'
```

The script runs `python --version`, `python -m pip check`, `python manage.py check`, `python manage.py migrate --noinput`, and starts `python manage.py runserver 127.0.0.1:8000 --noreload` for real HTTP probes, then stops its own process. `--noreload` keeps the verification server in one process; the README retains Django's standard interactive startup command. It generates a temporary process-only secret without displaying it. The temporary harness is verification evidence, not a clean-clone application dependency or committed test suite.

| Check | Actual result |
|---|---|
| Interpreter/environment | Python 3.12.14; isolated venv; all 33 installed versions match approved pins |
| Dependency integrity | `pip check`: no broken requirements |
| Package imports | All nine direct/supporting packages plus SciPy import successfully outside the command sandbox |
| Timezone data | America/Chicago resolves winter UTC−06 and summer UTC−05 |
| Configuration | Missing, empty, whitespace-only secret rejected; DEBUG defaults false; exact `1` enables it; `true` does not |
| Django checks/migration | No system-check issues; no migrations to apply, as expected for the empty schema |
| Django internals | Single app, no models, UTC/aware settings, expected allowed hosts, autoescaping, callable WSGI/ASGI |
| Real HTTP/server | Loopback root and localhost Host return 404; unapproved Host returns 400; framing/nosniff headers present; owned server stopped and port released |
| Repository checks | Scoped 15-file runtime change, 30 local documentation file links, tracked/new whitespace, ignored generated paths, retained .env.example, empty staging index; targeted secret-pattern review |

The first sandboxed import check failed with `ImportError: DLL load failed while importing _fblas: An Application Control policy has blocked this file.` A focused SciPy/scikit-learn import outside the sandbox passed. An independent `--django-only` diagnostic passed while that issue was investigated; it did not count as full acceptance. The final full smoke script outside the sandbox exited **0**, with all checks passing. No OS security policy, pin, or application code was changed to address the sandbox restriction.

The repository checker is temporarily saved at `C:/Users/jquie/AppData/Local/Temp/gridforecast-runtime-review.py`; the complete unstaged review patch is `C:/Users/jquie/AppData/Local/Temp/gridforecast-phase1-runtime-review.patch`. It includes only the proposed files, not `.venv`, the generated SQLite file, or caches. This is a scoped review, not a repository/history privacy audit.

During final verification, an unrelated working-tree rename appeared from `portfolio/evolution-0/README.md` to `portfolio/inventory/README.md`. The destination's Git blob matches the original HEAD blob exactly. Those paths were not changed by this runtime task and are preserved/excluded from its review patch and proposed commits.

Not performed: native Windows ARM64/macOS/Linux execution, separate-environment clean-clone verification, application/data/model tests, source ingestion, regression fitting, or full-study reviewer startup. Both staged packages were inspected and authorized for their respective commits; no push or PR creation is authorized. Technical runtime checks and the scoped student exercise do not complete Phase 1's authentic data-to-page slice or establish blanket code comprehension.

**Student review progress (November 12):** The student correctly explained management-command/settings loading and the absence of model/migration files, supplied the correct process-environment secret-generation command, reported a successful system check, and supplied the before-fix traceback showing the missing-secret ImproperlyConfigured error. This completes the requested practical debugging exercise. The student described 404 in general HTTP terms; follow-up feedback connected that answer to the actual empty URL configuration. These are scoped student-reported results and recorded attempts, not a claim of complete comprehension. Separate staged-diff inspection and commit authorization are recorded below and in AI_LOG.md.

**Git review progress:** The student inspected and authorized the separate planning-only staged patch; commit `f40233d` records it. The student then inspected the 15-file runtime staged patch (SHA-256 `88934cbef8274595b4499944db35eb4a91dbaf27c6a471eccc947ad863b3dcf5`) and explicitly authorized `Establish the local Django runtime`. Only this review-status acknowledgment and its AI-log record were added afterward; technical contents remain unchanged. Git history and the completion report record the runtime commit result. The portfolio rename remains excluded; nothing has been pushed or published.

## Next tasks after runtime acceptance

Implement the first-tier provenance/demand/DF models/importer, weather/QC path, and persisted error-to-browser slice as separate approved file plans. Expand to the full available 2025 scope and persistent final startup later. All known coverage and archival-vintage caveats remain visible.

[Implementation roadmap](IMPLEMENTATION_PLAN.md) · [Approved design](PHASE0_DESIGN.md) · [AI activity log](../../AI_LOG.md)
