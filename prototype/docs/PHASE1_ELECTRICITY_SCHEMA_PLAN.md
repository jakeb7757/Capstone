# Phase 1 — Initial electricity schema task plan

**Status:** Task A approved by the developer on November 12, 2026 ("Task A's plan is approved"). The two models/migration and documentation are implemented; agent verification passed on macOS, including 15 synthetic database tests. Scoped student answers/debugging evidence, full-diff review and explicit authorization of the supplied staged package are recorded. Commit authorized under `Add authority and hourly spine models`; Git history/completion report provide the outcome. Push/PR publication and Tasks B/C remain outside this approval. The original proposal below is retained as the execution contract.

**Prepared:** November 12, 2026, on `feat/phase1-electricity-schema`, created from merged `origin/main` at `79f71bf`. Runtime PR [#8](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/8) is merged. Its reviewed activity log is included in main; the subsequent branch-cleanup log is preserved locally on this task branch.

**Current Task A branch:** `feat/phase1-task-a-authority-spine` (local and GitHub). After Task A commit `822b998` and its separately authorized push, the developer approved renaming the broader branch to identify Phase 1, Task A and its authority/spine scope. Both names referred to the same commit; the old remote name was removed without changing commits. The student separately authorized opening **Phase 1 Task A: Add authority and hourly spine models** as a draft PR; publication results are recorded in AI_LOG.md. The Prepared line above preserves the original branch provenance. No ready action, PR approval or merge is authorized.

**Draft PR:** [#9 — Phase 1 Task A: Add authority and hourly spine models](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/9), verified open/draft against main at Task A commit 822b998. Naming/publication metadata and its AI-log records form the follow-up documentation package for staged review and publication before leaving this task. The PR body already includes the publication activity records; the follow-up commit will preserve them in repository history as well. Actual commit/push outcomes are supplied by Git history, PR readback and the completion report.

## Objective and task boundaries

Begin the relational layer for the approved authentic SWPP slice: UTC interval starts **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**, with 168 expected hours. The completed slice must ultimately join authentic demand, archived published forecasts and observed weather, persist meaningful error results, and render them through Django. This schema work alone cannot demonstrate that path.

Split the initial electricity schema into three reviewable tasks:

| Task | Deliverable | Implementation gate |
|---|---|---|
| **A — Authority and expected hour spine** | Two models, initial migration, database/time tests, and matching documentation | This document is the concrete file/behavior/test proposal; requires developer approval before code changes |
| B — Source provenance and import identities | SourceArtifact, ImportRun and SourceRecord, with reproducible source-to-record identities | Draft and approve the uncovered provenance decisions below, then approve its own field/file/test plan |
| C — Demand, archived forecasts and revision selection | Separate observation families, SeriesDefinition, minimal QualityIssue/SelectionDecision support and tested selected-revision behavior | Draft and approve the uncovered storage/selection decisions below, then approve its own field/file/test plan |

Approval of Task A does not authorize implementing B/C. This ordering isolates the already approved authority/time identity rules before choosing physical provenance and revision representations. Weather and AnalysisRun remain required later in Phase 1; full-year expansion and regression retain their existing roadmap phases.

## Governing decisions and uncovered decisions

Task A implements approved [ADR-0001](decisions/pr-phase0-design/0001-django-framework.md), [ADR-0002](decisions/pr-phase0-design/0002-sqlite-database.md), [ADR-0005](decisions/pr-phase0-design/0005-relational-record-families.md), [ADR-0006](decisions/pr-phase0-design/0006-revisions-idempotency.md), [ADR-0007](decisions/pr-phase0-design/0007-time-conventions.md), [ADR-0016](decisions/pr-phase0-design/0016-first-vertical-slice.md), and [ADR-0018](decisions/pr-phase0-design/0018-review-governance.md), using the approved module organization in [PHASE0_DESIGN.md](PHASE0_DESIGN.md#3-approved-architecture). These records already select surrogate keys, a unique authority/UTC-hour spine independent of observations, preserved identities/evidence, the three authority identifiers, and their operating clocks. No new substantive decision is proposed for Task A. If implementing the exact proposal exposes one, stop and draft an ADR rather than choosing silently.

The broad approved design leaves the following choices for B/C open. They are **unselected**, not implied approvals:

- **Artifact/retrieval/import identity:** decide how identical bytes reached through multiple retrievals/URLs retain all provenance while the same transformation remains idempotent. Compare separate retrieval evidence with a simpler artifact representation; specify the parser/configuration identity before migration design.
- **Current selection and history:** choose the physical representation of at most one selected candidate per family-specific logical key, append-only resolution evidence and unresolved-conflict exclusion. Compare selected pointers with selection metadata on candidates; avoid a design that can silently disagree with its history.
- **Normalized numeric storage:** choose the MW field type/precision without rounding or losing the original source representation. Compare decimal and binary numeric storage using actual source precision evidence when available.

Draft one Proposed ADR per substantive decision in `prototype/docs/decisions/pr-phase1-electricity-schema/`, update the cross-PR index, and obtain explicit approval **before** implementing B/C. The current global index ends at ADR-0021; allocate actual next IDs when drafting, rather than reserving or inventing accepted records here. Preserve the approved Phase 0 records unchanged. Do not implement observations without the provenance/quality/selection support they need.

## Task A — Intended behavior

Implement only `Authority` and `AuthorityHour` in the existing single Django application. Retain the current pinned dependencies, SQLite location, safe settings, empty URLs and expected root 404.

| Model | Proposed concrete fields and behavior | Governing requirement |
|---|---|---|
| Authority | Existing app-default BigAutoField identity; unique `code` CharField(max_length=4) with SWPP/MISO/ERCO choices; `name` CharField(max_length=120); `operating_clock` CharField(max_length=32) with America/Chicago and UTC-05:00 choices | Approved authority identity and operating-clock convention |
| AuthorityHour | Existing app-default BigAutoField identity; `authority` ForeignKey with PROTECT; `interval_start_utc` DateTimeField; database UniqueConstraint on authority + interval_start_utc | Independent expected-hour identity; no value required for an hour to exist |

- A database CheckConstraint on Authority permits exactly SWPP with America/Chicago, ERCO with America/Chicago, and MISO with UTC-05:00. Matching model validation gives a readable error before a constraint violation. This enforces ADR-0007 rather than introducing a new clock policy.
- A small `Authority.operating_timezone` property returns ZoneInfo("America/Chicago") or the standard-library fixed offset timezone(timedelta(hours=-5)). MISO must never use America/New_York. Do not store derived local dates/hours or a duplicate UTC interval-end column.
- AuthorityHour model validation rejects naive datetimes and instants that are not a whole UTC hour. Aware offsets representing a whole UTC hour are valid; Django's existing aware/UTC persistence normalizes their identity. Do not interpret a naive local label or subtract an hour here: the later EIA parser must preserve hour-ending evidence and perform that source-specific conversion under ADR-0007.
- Use standard Django `full_clean()` for field/cross-field validation; do not override every save or add a generic repository layer. Document its boundary: save()/bulk_create() do not automatically run full_clean(). Later import services must normalize and validate before writing. The uniqueness/clock constraints are database-enforced; whole-hour/awareness validation in this task is an application boundary, not a claimed universal SQL constraint.
- Add normal readable string representations. Export both classes through models/__init__.py so Django discovers the model package. Use named database constraints short enough for the supported backends; retain the project-default table naming.
- The initial schema migration creates tables/constraints only. Do not seed authorities or generate production hours in a migration, shell side effect or import-time hook. Tests create clearly synthetic authority/hour fixtures. Ordinary migrated data stays empty until a later approved preparation/import task.
- Do not constrain the hour field to July or 2025: later tasks must retain December 2024 warm-up/boundary records separately from the study-window count. No demand/forecast values, invented zeros, data source claims or selection state are created by Task A.

## Task A — Exact proposed files

All paths below are under prototype/ unless stated otherwise. No files outside this list are authorized by approval of this plan without reporting the reason first.

| File | Intended change |
|---|---|
| gridforecast/models/__init__.py | Export Authority and AuthorityHour for Django discovery |
| gridforecast/models/authorities.py | Two explicit models, approved clock mapping, validation and constraints |
| gridforecast/migrations/__init__.py | Normal Django migration package |
| gridforecast/migrations/0001_initial.py | Generated and reviewed schema-only migration for the two models |
| gridforecast/tests/__init__.py | Normal Django test package |
| gridforecast/tests/test_authority_spine.py | Meaningful ORM/key/clock/validation tests described below |
| README.md | Update current schema/migration/test status and retain all runtime/data caveats |
| docs/DJANGO_GUIDE.md | Explain the actual models, relationships, validation, migration and queries, including the unchanged request path |
| docs/IMPLEMENTATION_PLAN.md | Reconcile stale runtime/next-task status and link this incremental plan without rewriting the phase scope |
| docs/PHASE1_ELECTRICITY_SCHEMA_PLAN.md | Record actual approval, execution and review outcomes as they occur |
| Root AI_LOG.md | Preserve cleanup history; record tools/model, exact work/checks, ADR trace and actual student review |

Settings, URLs, requirements, runtime-plan history, proposal, feedback and portfolio files remain outside this task's edits. Generated SQLite, venv and caches stay ignored. New fixtures/data artifacts, services, admin/auth packages, third-party test helpers and source downloads are outside Task A.

## Task A — Acceptance criteria and tests

Use Django's built-in TestCase runner and SQLite test database; no pytest-django dependency. These are synthetic database contracts, not observed source records or source-quality evidence.

1. Django discovers exactly the two new models in the existing app; system checks and the initial migration succeed. Migration inspection shows only the declared tables/keys/clock constraints, and no seed/source records.
2. Duplicate authority codes and duplicate authority/UTC-instant keys fail at the database boundary. The same UTC hour is allowed for two different authorities. Aware timestamps with different offsets representing the same instant do not create distinct keys.
3. Invalid authority/clock pairs fail model validation and the database constraint. Tests exercise the model's actual operating_timezone property: SWPP/ERCO change from UTC-06 to UTC-05; MISO stays UTC-05 in both winter and summer.
4. Whole-hour validation rejects naive datetimes and minute/second/microsecond offsets; valid aware hours survive persistence and ORM reads with their UTC identity intact. Tests explicitly distinguish full_clean validation from database constraint enforcement.
5. Synthetic hours around November 2 preserve the two distinct Central 01:00 instants. ORM counts over Central March 9/November 2 local-day bounds are 23/25; equivalent MISO local days remain 24. No uniqueness key uses naive local time.
6. A synthetic SWPP July 7–13 UTC spine contains exactly 168 rows with no observations, including the start and excluding July 14 00:00Z. Stored boundary/warm-up test hours can exist without being counted in that target window. This does not certify the full-year 26,280-hour preparation.
7. Deleting an authority with hours raises ProtectedError, preserving dependent identities. No test or application code deletes real source/working data.

### Reproducible commands (proposed, not run)

Use Python 3.12 and the existing requirements exactly. Follow [README.md](../README.md) for venv setup and a process-only DJANGO_SECRET_KEY. On POSIX, run from prototype/:

```sh
python3.12 -m venv .venv
.venv/bin/python --version
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
export DJANGO_SECRET_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
.venv/bin/python manage.py makemigrations gridforecast
.venv/bin/python manage.py sqlmigrate gridforecast 0001
.venv/bin/python manage.py migrate --plan
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test gridforecast.tests.test_authority_spine --verbosity 2
git diff --check
```

Windows uses the README's `py -3.12` setup, `.venv/Scripts/python.exe` and PowerShell environment syntax for the same Django commands. Do not run migration rollback/deletion against a populated working database for this check. Tests create and destroy their own test database through Django.

At planning time on this Mac, `python3.12` was **not on PATH** and prototype/.venv was absent. The approved installation and verification are now recorded below; the original prerequisite did not authorize substituting Python 3.14 or changing pins. If approved pins fail to install/import, stop and present the evidence; no silent dependency update.

No runserver or HTTP test rerun is required solely for these models while URLs/settings remain unchanged. A database-backed response test is mandatory when the real slice page is implemented. No EIA import, raw-label conversion, NOAA QC, revision-selection or analytics test is claimed by this task's smaller suite.

## Risks and rejected alternatives

- A spine table can look like complete data: document that it represents expected intervals, independently of observation validity, and that Task A inserts no real records.
- Model validation can be bypassed by direct writes: document the exact boundary and make later ingestion validate explicitly. Do not claim whole-hour checks cover arbitrary SQL or bulk inserts.
- Fixed EST and Central DST differ: test actual timezone conversion and ORM bounds rather than relying on timezone names or duplicate naive local labels.
- New-machine Python/dependency setup is unverified. Prior Windows runtime success is retained as prior evidence, not macOS verification.
- Schema-only progress must remain brief: after A, settle provenance/selection decisions and continue toward the real source-to-page slice; do not scaffold the entire full-study schema first.

Rejected alternatives: implementing every first-tier table/importer at once; starting with a demand-only table and adding provenance afterward; storing naive operating times as keys; creating an observation row or zero value for each expected hour; adding generic model/service abstractions or new dependencies; generating full-year data automatically in a migration. Keeping the expected spine independent is the already approved approach.

## Review, commits and next student decision

This planning step changes only this document and root AI_LOG.md. Documentation checks must pass before proposing any planning commit. Proposed subject, if separately authorized: `Plan the initial electricity schema`.

Task A's implementation can form one logical commit, `Add authority and hourly spine models`, after its checks and student review. Before staging, show status/full relevant diff/check results and named contents. The student inspects the staged diff and explicitly authorizes the commit; push/draft PR remain separately authorized. Do not merge, approve or mark ready on the student's behalf.

Explain the actual fields, unique/foreign-key constraints, UTC normalization, full_clean boundary, migration execution and example ORM query in DJANGO_GUIDE.md. Have the student rerun the relevant checks and attempt a small duplicate-key/clock debugging exercise without pre-supplied answers; record what was actually attempted. The full Phase 1 quiz/source-to-browser trace remains required once that phase exists.

**Approval recorded:** The developer explicitly approved Task A's exact scope/file/behavior/test plan on November 12, 2026. This authorizes its implementation and verification, not acceptance of generated code, student comprehension, staging/commit/push or PR publication. Before B/C, draft the separate uncovered ADRs and obtain their approvals; Task A approval cannot select those later designs implicitly.

## Execution results — November 12, 2026

Implemented exactly Task A's declared file/model/behavior scope, without an additional ADR or dependency change. The initial migration was generated by Django 5.2.19, then its operations and SQLite SQL were inspected before application. Its two CreateModel operations create only the declared application tables, surrogate/foreign keys and clock/uniqueness constraints; it contains no RunPython, source retrieval or seed records.

### macOS environment and installation

Host: Darwin arm64. After explicit tool approval, ran `brew install python@3.12` outside the sandbox; it installed Python **3.12.16** at `/opt/homebrew/bin/python3.12`. Homebrew also performed its automatic tap update, dependency upgrades and cleanup of old formula/cache versions. No project requirement changed.

From prototype/, ran `/opt/homebrew/bin/python3.12 -m venv .venv`, then `.venv/bin/python -m pip install --no-cache-dir -r requirements.txt`. Sandbox DNS restrictions blocked the initial pip attempt; the approved outside-sandbox retry exited 0. All **32 applicable pins** match; Windows-only colorama is correctly skipped. The isolated environment uses pip 26.2.2 and SQLite 3.54.1; include-system-site-packages is false. All nine direct/supporting packages plus scipy.linalg imported. Matplotlib used a temporary cache because the sandbox could not write its default user cache; pip disabled its user cache. Neither warning required an application/pin change, and imports/pip check passed.

### Checks actually run

The following commands used `.venv/bin/python` from prototype/ and a generated process-only DJANGO_SECRET_KEY. Inline Python subprocess launchers set that key without printing/storing it and stopped on a nonzero command result.

| Command/check | Actual result |
|---|---|
| --version; installed-version/import/venv probes | Python 3.12.16; 32 applicable pins match; isolated environment; imports pass |
| -m pip check | No broken requirements |
| manage.py check | No system-check issues |
| manage.py makemigrations gridforecast | Generated 0001_initial with two CreateModel operations |
| manage.py sqlmigrate gridforecast 0001 | Expected SQLite tables, keys, clock check, unique authority/hour pair and foreign-key index |
| manage.py migrate --plan | Only gridforecast.0001_initial, with the two declared models |
| manage.py migrate --noinput | Applied gridforecast.0001_initial successfully |
| manage.py makemigrations --check --dry-run | No changes detected |
| manage.py test gridforecast.tests.test_authority_spine --verbosity 2 | **15 passed**, 0.012 seconds; isolated in-memory SQLite test database created/destroyed by Django |
| Ordinary ORM counts after tests | Authority = 0; AuthorityHour = 0; no synthetic fixtures leaked to db.sqlite3 |

The tests cover all listed Task A key/clock/validation/DST/window/protection criteria. No tests failed. No source import, hour-ending parser, weather, regression, HTTP/server, full-year preparation, Windows/Linux execution of the new schema or separate-environment end-to-end study check was performed. This native macOS environment verifies the current schema task, not the eventual full-data reviewer workflow.

Generated venv/SQLite/cache files remain ignored. At initial technical completion no files were staged and no commit/push/PR was authorized or performed. Documentation/scope/link checks and the full review patch are recorded in AI_LOG.md. Current student/Git review progress is recorded below; do not claim unreported execution or complete comprehension.

### Student review progress — November 12

The student's first response correctly identified that the repeated Central 01:00 hours are distinct UTC instants. The second response listed full_clean's field/custom/uniqueness/constraint stages and recognized that an off-hour instant can persist without it. Feedback clarified that database uniqueness/clock constraints still apply to direct writes. These are scoped responses, not independent-execution or blanket-comprehension evidence.

For the practical exercise, the student initially needed help locating/editing MISO's fixture. After receiving the one-line edit and commands, they supplied a setup traceback ending in `IntegrityError: CHECK constraint failed: authority_code_clock_valid`, with zero test methods run, followed by output showing all 15 tests passing in 0.014 seconds. Local inspection confirms MISO's fixture is restored to UTC-05:00. This completes the requested changed-fixture/error/restored-run exercise with student-supplied execution evidence; no separate initial baseline output was supplied or is inferred.

After the attempt, feedback explains that objects.create reaches SQLite without calling full_clean; the database check rejects MISO with America/Chicago during class fixture setup, before individual tests can run. The restored run resolves the deliberate failure. This is scoped comprehension/debugging evidence, not blanket code acceptance or complete Phase 1 understanding.

The student then explicitly stated "I have reviewed the full diff." Before adding that acknowledgment, the complete working diff exactly matched the supplied review artifact (SHA-256 4dc1c1ad2387f4b06accdaad516eb3d59c5b0cc248609518b5c12f8fac426789). Only the plan/log acknowledgments were subsequently edited before staging the 11 named paths. The exact staged patch was supplied for final inspection with SHA-256 a1e11302126c32a2d4c0b56f3e4a723bda1b5f696a2f63dccf10c4597c1b48ba; staged scope/whitespace passed and no unstaged/untracked changes remained.

The student explicitly replied "Commit authorized" to that staged review request. Reverified the supplied patch/scope before updating only review-status documentation. This authorizes the `Add authority and hourly spine models` commit, not a push or PR. Application code/tests/migration remain identical to the supplied staged package; actual Git outcome is supplied in history/completion report. No blanket understanding of later unimplemented Django/data components is implied.

[Phase roadmap](IMPLEMENTATION_PLAN.md) · [Approved design](PHASE0_DESIGN.md) · [AI activity log](../../AI_LOG.md)
