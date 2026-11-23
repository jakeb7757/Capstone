# ADR-0059: Phase 5 persistent review_demo orchestration, PreparationState fingerprint, and zero-flag study startup

**Status:** Approved
**Date:** 2026-11-23
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (operationalizes approved [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md) alongside ADRs [0001](../pr-phase0-design/0001-django-framework.md), [0002](../pr-phase0-design/0002-sqlite-database.md), [0009](../pr-phase0-design/0009-quality-gates.md), [0014](../pr-phase0-design/0014-local-security.md), [0017](../pr-phase0-design/0017-data-evidence-packaging.md), [0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), and [0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md)–[0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md); preserves Phase 1 `config.settings` / `db.sqlite3` slice behavior and all existing tests unchanged)

**Approval recorded:** 2026-11-23. Developer replied `"ADR approved"`, approving ADR-0059 and the concrete PR #45 file plan (including the scoped `PreparationState` addition to `test_authority_spine.py`).

## Context

Phase 4 completed in PR #44 (`2e524e5`) with persisted single-fit August 31 OLS regression, elapsed-168h seasonal-naive baseline evaluation, complete-local-day peak metrics, [model_evaluation.md](../../../reports/model_evaluation.md), and the read-only `/models/` Django view. Together with Phases 2 and 3 ([ingestion_summary.md](../../../reports/ingestion_summary.md), `analyze_study_reliability`, `/`, `/charts/*.png`, and `/trace/`), all 12 stages of the full 2025 three-authority (`SWPP`, `MISO`, `ERCO`) pipeline now exist as individual management commands targeting `config.study_settings` (`db.study.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "study"`).

Approved [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md) requires a single reviewer entrypoint run from `prototype/` without manual multi-command assembly or sample-fallback flags:

```console
python manage.py review_demo
```

Implementing `review_demo` cleanly requires explicit decisions on five operational boundaries before editing application code or migrations:

1. **Zero-flag study settings dispatch** without breaking `config.settings` (`db.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "slice"`) or existing Phase 1 slice tests (`test_slice.py`, `test_study_dashboard.py`).
2. **Database-backed `PreparationState` model and SHA-256 fingerprint** binding frozen source packages, schema migrations, configuration versions, and persisted run identities/watermarks.
3. **Three explicit startup states** (cold preparation, `< 3s` warm reuse with zero reimport/recomputation/refit, and clean diagnostic stop on incomplete/corrupt/stale state).
4. **CLI surface and explicit non-destructive recovery** (`--addrport` loopback restriction, `--no-server`, `--verify-only`, `--prepare-new-run`).
5. **Finalized documentation and fresh-clone Windows verification scope.**

## Decision

Adopt the following Phase 5 persistent reviewer orchestration design for PR #45:

### 1. Zero-Flag Study Settings Dispatch in `prototype/manage.py`

- Keep `prototype/config/settings.py` (`db.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "slice"`) and `prototype/config/study_settings.py` (`db.study.sqlite3`, `GRIDFORECAST_DASHBOARD_MODE = "study"`) unchanged so Phase 1 slice workflows and all existing tests (`test_slice.py`, `test_study_dashboard.py`) continue passing unchanged.
- Update `prototype/manage.py` so that when the invoked subcommand is `review_demo` and neither `DJANGO_SETTINGS_MODULE` in the process environment nor an explicit `--settings` CLI option is supplied, `manage.py` defaults `DJANGO_SETTINGS_MODULE` to `"config.study_settings"`.
- In addition, `review_demo` strictly verifies `settings.GRIDFORECAST_DASHBOARD_MODE == "study"` and rejects any database containing `DEVELOPMENT_PARSERS` `ImportRun` rows (`development_database`), preventing accidental mixing of Phase 1 slice data and full-study results even if a caller explicitly passes `--settings=config.settings` against `db.sqlite3`.

### 2. Immutable-Once-Completed `PreparationState` Model (`prototype/gridforecast/models/preparation.py`, Migration `0020_preparation_state`)

Add a single persistence-ledger model `PreparationState` linked to no mutable user data, exported in `prototype/gridforecast/models/__init__.py` (updating `test_authority_spine.py` model discovery from `29` to `30` declared models):

- **Fields:**
  - `sequence`: `PositiveIntegerField(unique=True)` (`1, 2, ...` monotonically increasing per preparation attempt).
  - `status`: `CharField(max_length=16)` with choices `("in_progress", "completed", "failed")`.
  - `stage`: `CharField(max_length=64)` recording the active or final stage identifier (e.g., `"starting"`, `"import_study_demand"`, ..., `"build_study_modeling"`, `"completed"`).
  - `schema_version`: `CharField(max_length=64)` fixed to `"gridforecast-study-prep-v1"`.
  - `snapshot_sha256`: `CharField(max_length=64, validators=[sha256_validator])`.
  - `configuration_sha256`: `CharField(max_length=64, validators=[sha256_validator])`.
  - `fingerprint_sha256`: `CharField(max_length=64, blank=True, default="")`.
  - `snapshot_evidence`: `JSONField()` recording the manifest paths/SHA-256 digests and every stored artifact file path/size/SHA-256 in `data/study/eia-2025/` and `data/study/noaa-2025/` plus `data/study/review_approvals.json`.
  - `configuration`: `JSONField()` recording applied `gridforecast` migration names, parser names/versions, selection policy/manifest digest, weather proxy mapping/algorithm versions, reliability config/algorithm version, and modeling config/algorithm version.
  - `run_inventory`: `JSONField(default=dict)` recording exact persisted `ImportRun`, `WeatherProxyRun`, `AnalysisRun`, and `ModelRun` IDs + SHA-256 digests and append-only table `(count, max_id)` watermarks.
  - `quality_summary`: `JSONField(default=dict)` recording exact read-only ADR-0009 audit totals (`all_gates_passed`, `failed_gate_count`, `gap_count`, and failed gate identifiers).
  - `error_code`: `CharField(max_length=64, blank=True, default="")`.
  - `error_message`: `TextField(blank=True, default="")`.
  - `started_at`: `DateTimeField()`.
  - `completed_at`: `DateTimeField(null=True, blank=True)`.
- **Canonical Digest Binding (ADR-0023):**
  - All JSON digest calculations (`snapshot_sha256`, `configuration_sha256`, and `fingerprint_sha256`) use `configuration_identity()` (zero binary JSON floats).
  - `fingerprint_sha256` binds `{schema_version, snapshot_sha256, configuration_sha256, run_inventory}`.
- **Database Constraints & Immutability:**
  - `CheckConstraint`s enforce valid `status` values; `completed => completed_at IS NOT NULL and fingerprint_sha256 != "" and error_code == ""`; `in_progress => completed_at IS NULL and fingerprint_sha256 == ""`; `failed => completed_at IS NOT NULL and error_code != ""`; and `completed_at IS NULL OR completed_at >= started_at`.
  - `clean()` validates SHA-256 formats, digest agreement with `configuration_identity()`, and strict immutability once persisted with `status` in `("completed", "failed")`. Only an `"in_progress"` row may advance `stage` or transition once to `"completed"` or `"failed"`.

### 3. Three Explicit Startup States & 12-Stage Idempotent Orchestration (`prototype/gridforecast/preparation.py`)

#### Cold Start (Zero `PreparationState` Rows AND Zero Domain Rows Across `gridforecast` Tables)

1. Verify `settings.GRIDFORECAST_DASHBOARD_MODE == "study"` and loopback `--addrport` (when starting the server).
2. Verify frozen source packages on disk (`verify_eia_study`, `verify_noaa_study`, and `review_approvals.json` manifest-hash alignment against `eia-2025/manifest.json` and `noaa-2025/manifest.json`).
3. Apply migrations idempotently via `call_command("migrate", verbosity=0, interactive=False)`.
4. Commit `PreparationState(sequence=1, status="in_progress", stage="starting", ...)` before stage 1 begins so an interrupted preparation is explicitly detectable on subsequent launch.
5. Execute the 12 idempotent full-study stages sequentially with `gc.collect()` between stages and concise progress output:
   1. `import_study_demand`
   2. `import_study_generation`
   3. `import_study_fuel_generation`
   4. `import_study_total_interchange`
   5. `import_study_bilateral_interchange`
   6. `apply_study_selection_approval` (`data/study/review_approvals.json`, all 5 EIA cohorts)
   7. `import_noaa_study`
   8. `apply_noaa_study_selection_approval` (`data/study/review_approvals.json`)
   9. `build_study_weather_proxies` (`authorities="all"`)
   10. Read-only `evaluate_study_quality` (captures `quality_summary` without failing on known disclosed coverage gates and without overwriting tracked `prototype/reports/*.md`)
   11. `build_study_reliability` (`authorities="all"`)
   12. `build_study_modeling` (`authorities="all"`)
6. Build `run_inventory` + `fingerprint_sha256` and transition the `PreparationState` row to `status="completed"` with `completed_at`.
7. On any exception during stages 1–12, transition the `PreparationState` row to `status="failed"` with `error_code`, `error_message`, and `completed_at`, then stop cleanly with `CommandError`.

#### Warm Start (Latest `PreparationState.status == "completed"`)

Execute a fast, strictly read-only verification (targeting **`< 3s`** on the full study SQLite database) with zero reimport, reselection, proxy rebuild, reliability recomputation, or model refitting:

1. Check zero pending migrations via `MigrationExecutor(connection).migration_plan(...)`.
2. Perform fast file-level SHA-256 verification of `data/study/eia-2025/manifest.json`, `data/study/noaa-2025/manifest.json`, `data/study/review_approvals.json`, and every stored `.gz` / `.json` artifact file listed in both manifests on disk (without decompressing gzip archives or re-parsing CSV/PSV rows).
3. Verify `snapshot_sha256`, `configuration_sha256`, `run_inventory`, and `fingerprint_sha256` match the persisted `PreparationState`.
4. Verify every recorded `ImportRun`, `WeatherProxyRun`, `AnalysisRun`, and `ModelRun` row ID/digest and append-only table `(count, max_id)` watermark matches live SQLite state.
5. Call fast watermarked `current_study_reliability_runs(verify_live_inputs=False)` and `current_study_modeling_runs(verify_live_inputs=False)` to confirm every view endpoint (`/`, `/charts/*.png`, `/trace/`, `/models/`) is ready to serve.

#### Invalid / Incomplete / Stale / Corrupt State

Stop immediately with an actionable diagnostic code and remediation guidance (never silently falling back to the development slice, downloading upstream sources, or deleting/resetting `db.study.sqlite3`):

- `development_database`: `DEVELOPMENT_PARSERS` runs detected.
- `untracked_database`: domain rows exist without any `PreparationState` row (or `PreparationState` table is missing while domain tables are non-empty).
- `incomplete_preparation`: latest `PreparationState` has `status == "in_progress"` (interrupted cold/recovery run).
- `failed_preparation`: latest `PreparationState` has `status == "failed"`.
- `stale_schema`: pending Django migrations exist or applied migration inventory differs from `configuration`.
- `stale_or_missing_sources` / `stale_snapshot`: frozen package files or manifests are missing or changed on disk.
- `stale_configuration`: parser/analysis/modeling configuration digests differ from the saved `PreparationState`.
- `stale_preparation` / `corrupt_preparation`: `fingerprint_sha256`, run IDs/digests, or table `(count, max_id)` watermarks disagree with live SQLite state.

### 4. CLI Surface (`prototype/gridforecast/management/commands/review_demo.py`)

- `python manage.py review_demo`: runs cold preparation (when empty) or warm verification (`< 3s`), prints a concise startup banner with preparation state, study disclosures (including known ADR-0009 failed gates and OLS vs. seasonal-naive retrospective caveats), and local URLs (`/`, `/trace/`, `/models/`), then serves locally via `call_command("runserver", addrport, use_reloader=False)`.
- `--addrport` (default `"127.0.0.1:8000"`): strictly validated loopback address (`127.0.0.1:<port>` or `localhost:<port>`, rejecting `0.0.0.0`, wildcard hosts, or non-loopback bindings per ADR-0014).
- `--no-server`: executes cold preparation or warm verification and writes a deterministic JSON summary to stdout without starting `runserver`.
- `--verify-only`: strictly read-only warm check (never runs `migrate`, never writes to SQLite, never starts `runserver`).
- `--prepare-new-run`: explicit non-destructive recovery/re-preparation action (per ADR-0021) that verifies frozen packages, runs `migrate --noinput`, appends `PreparationState(sequence=prev + 1, status="in_progress")`, and executes the 12 idempotent pipeline stages while preserving prior lineage; stops cleanly without deleting data if conflicting/corrupt evidence prevents safe completion.
- No sample/full toggle flag is provided, ensuring `review_demo` cannot silently switch datasets.

### 5. Finalized Documentation & Fresh-Clone Verification Scope

- Restructure `prototype/README.md` with a **Reviewer Quickstart (`python manage.py review_demo`)** section at the top documenting Python 3.12 setup, `DJANGO_SECRET_KEY`, Windows/macOS/Linux commands, measured cold/warm timings, local routes (`/`, `/charts/*.png`, `/trace/`, `/models/`), invalid-state and `--prepare-new-run` recovery behavior, full-data provenance/rebuild limits, honest quality/OLS disclosures, and the **AI Use** section linking `AI_LOG.md`, while preserving existing slice/stage command documentation cleanly below.
- Update `prototype/docs/DJANGO_GUIDE.md` to document `30` models, `PreparationState` + migration `0020_preparation_state`, `manage.py` study-default dispatch for `review_demo`, `gridforecast/preparation.py`, and `review_demo.py`.
- Run the full `gridforecast.tests` suite and a clean-clone verification on Windows outside the repository workspace (cold `review_demo --no-server`, warm `review_demo --no-server` in `< 3s`, `--verify-only`, live loopback `runserver` HTTP checks on `/`, `/charts/monthly_error.png`, `/trace/`, `/models/`, and invalid/stale state rejection checks). Report separate-OS (macOS/Linux) fresh-clone verification honestly as unverified unless executed on a separate OS host.

## Alternatives Considered

- **Switch `config/settings.py` globally to `db.study.sqlite3` and `GRIDFORECAST_DASHBOARD_MODE = "study"`:** Rejected because it would break Phase 1 slice workflows and existing `test_slice.py` / `test_study_dashboard.py` assertions that expect `config.settings` to remain `"slice"`.
- **Store the preparation fingerprint in an untracked local JSON file outside SQLite:** Rejected because an external file cannot participate in SQLite constraints, transaction boundaries, or `PreparationState` sequence/status history.
- **Decompress and re-parse all gzipped EIA/NOAA extracts on every warm startup:** Rejected because re-parsing ~1M+ rows would violate the `< 3s` warm launch target, whereas checking exact file-level SHA-256 digests of the stored `.gz`/`.json` artifacts on disk plus persisted DB run/watermark invariants verifies bit-identical source inputs and database state in milliseconds.
- **Auto-delete or overwrite incomplete/corrupt `db.study.sqlite3` files on startup:** Rejected because ADR-0021 explicitly forbids destructive reset or silent recovery on ordinary startup.

## Rationale

Scoping default `config.study_settings` selection to `review_demo` in `manage.py` gives reviewers a zero-flag `python manage.py review_demo` entrypoint while keeping every Phase 1–4 command and test contract intact. Binding source manifests, stored artifact hashes, migration/config digests, run IDs, and append-only watermarks in an immutable-once-completed `PreparationState` table provides both strict fail-closed integrity and `< 3s` warm startup reuse.

## Consequences

- Actual cold preparation duration, warm verification duration (target `< 3s`), SQLite footprint, and clean-clone Windows timings remain **unmeasured until PR #45 execution and benchmark**.
- Clean-clone verification on a separate macOS/Linux environment remains **unverified** unless executed separately outside Windows.
- Preserves all Phase 1–4 models, migrations `0001`–`0019`, views, reports, and tests untouched (aside from the scoped `29 -> 30` model-discovery assertion in `test_authority_spine.py`).

## Verification

- `manage.py check`, `manage.py check --settings=config.study_settings`, `manage.py makemigrations --check --dry-run`, and `sqlmigrate gridforecast 0020` + `migrate --plan`.
- Full test suite: `python manage.py test gridforecast.tests --verbosity 1` covering all Phase 1–5 tests plus new `test_review_demo.py` (schema constraints/immutability, `manage.py` dispatch, cold orchestration, `<3s`/zero-write warm reuse, `--verify-only`, `--prepare-new-run`, non-loopback `--addrport` rejection, and all invalid/incomplete/stale/corrupt states).
- Clean-clone Windows end-to-end verification in a fresh temporary clone outside the workspace: cold `review_demo --no-server`, warm `review_demo --no-server` (`< 3s`, identical run IDs/watermarks), `--verify-only`, live loopback HTTP `200` checks across `/`, `/charts/monthly_error.png`, `/trace/`, and `/models/`, and clean failure on simulated stale/incomplete state.

## Concrete Scope for Approval (PR #45 — `feat/phase5-review-demo`)

| Path | Expected change |
|---|---|
| `prototype/manage.py` | Default `DJANGO_SETTINGS_MODULE` to `"config.study_settings"` when invoking `review_demo` without `DJANGO_SETTINGS_MODULE` or `--settings`. |
| `prototype/gridforecast/models/preparation.py`, `prototype/gridforecast/models/__init__.py`, `prototype/gridforecast/migrations/0020_preparation_state.py` | Add `PreparationState` model, DB constraints, canonical SHA-256 fingerprint validation, immutability checks, and migration `0020_preparation_state`; export in `models/__init__.py`. |
| `prototype/gridforecast/preparation.py` | Implement snapshot/configuration/fingerprint builders, cold 12-stage orchestration, `<3s` read-only warm verification, explicit `--prepare-new-run` recovery, and fail-closed invalid-state diagnostics. |
| `prototype/gridforecast/management/commands/review_demo.py` | Implement `review_demo` management command (`--addrport` loopback validation, `--no-server`, `--verify-only`, `--prepare-new-run`). |
| `prototype/gridforecast/tests/test_authority_spine.py` | Scoped model-discovery update adding `PreparationState` (`29 -> 30` declared models). |
| `prototype/gridforecast/tests/test_review_demo.py` | Tests for `PreparationState` constraints/immutability, `manage.py` settings dispatch, cold/warm orchestration, zero-reimport/refit warm checks, `--verify-only`, `--prepare-new-run`, loopback `--addrport` guard, and invalid/stale/incomplete/corrupt state diagnostics. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Finalize Reviewer Quickstart (`review_demo`), measured cold/warm timings, disclosures, AI Use disclosure, and Phase 5 Django guide updates. |
| `prototype/docs/PR_PLAN.md`, `prototype/docs/decisions/README.md`, `prototype/docs/decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md`, `AI_LOG.md` | Record ADR-0059 approval/index, update PR #45 status/benchmark metrics, and log contemporaneous verification and fresh-clone results. |

Governing context: [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), [Phase 0 design](../../PHASE0_DESIGN.md), [PR roadmap](../../PR_PLAN.md), [AGENTS.md](../../../../AGENTS.md), and [AI_LOG.md](../../../../AI_LOG.md).
