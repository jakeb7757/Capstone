# ADR-0058: Phase 4 modeling schema, constituent availability ledger, lagged OLS regression, seasonal-naive baseline, and /models/ view

**Status:** Approved
**Date:** 2026-11-23
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (operationalizes approved ADRs 0004, 0005, 0007, 0009, 0010, 0011, 0014, 0019, and 0023 for full-study 2025 Phase 4 scope; preserves Phase 1 slice and Phase 3 reliability models/views/tests unchanged)

**Approval recorded:** 2026-11-23. Developer replied "ADR approved", approving ADR-0058 (PR #43 and PR #44 scope) and the concrete PR #43 file plan (including the scoped `ModelRun`, `AvailabilityCheck`, and `Prediction` additions to `test_authority_spine.py`).

## Context

Phase 3 completed in PR #42 (`400e4f0`) with the full-study three-authority reliability engine (`AnalysisRun` + `26,280` `AnalysisHour` rows across `SWPP`, `MISO`, and `ERCO`), filtered analyst dashboard, server-rendered Matplotlib charts, and `/trace/` source lineage view. Full-study Phase 2 ingestion and quality auditing ([ingestion_summary.md](../../../reports/ingestion_summary.md)) also established the exact study inventory and limitations that govern Phase 4 modeling:

- **Target & warm-up spine:** `26,280` expected 2025 target authority-hours (`8,760` per authority across `[2025-01-01T00:00:00Z, 2026-01-01T00:00:00Z)`) plus `2,232` December 2024 warm-up hours (`744` per authority across `[2024-12-01T00:00:00Z, 2025-01-01T00:00:00Z)`) supplying `t - 168h` and `t - 191h..t - 168h` lagged inputs for early January 2025.
- **Active fuel reporting:** `FUEL_NG` and `FUEL_WND` are active reporting series across all three authorities (`FUEL_WNB` is 100% structurally non-reporting across `SWPP`, `MISO`, and `ERCO`).
- **Disclosed ADR-0009 failures:** `ERCO` December 2025 `D`/`DF` (`93.55%`), `ERCO` `FUEL_UES` (`94.86%`), `SWPP`/`MISO` bilateral series gaps, and `KMAF` October 2025 (`83.47%`) remain explicitly retained. In addition, ADR-0009's `>= 90%` monthly conditional regression sample gate was explicitly deferred to Phase 4 (`PR #43 / PR #44`).

Approved Phase 0 ADRs ([ADR-0004](../../pr-phase0-design/0004-forecasting-methodology.md), [ADR-0005](../../pr-phase0-design/0005-relational-record-families.md), [ADR-0007](../../pr-phase0-design/0007-time-conventions.md), [ADR-0009](../../pr-phase0-design/0009-quality-gates.md), [ADR-0010](../../pr-phase0-design/0010-feature-availability.md), [ADR-0011](../../pr-phase0-design/0011-chronological-evaluation.md), [ADR-0014](../../pr-phase0-design/0014-local-security.md), [ADR-0019](../../pr-phase0-design/0019-seasonal-naive-baseline.md), and [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md)) set the methodological rules. Implementing Phase 4 across **PR #43** (modeling schema, constituent availability ledger, and exact feature builder) and **PR #44** (single-fit OLS, seasonal-naive baseline, complete-day peak metrics, report, and `/models/` Django view) requires explicit schema, constituent-ledger, serialization, preprocessing, evaluation, and verification decisions before code or migration edits begin.

## Decision

Adopt a two-PR Phase 4 architecture spanning **PR #43** (`ModelRun`, `AvailabilityCheck`, `Prediction`, constituent-level availability ledger, and ADR-0004 feature builder) and **PR #44** (`run_study_modeling`, August 31 fixed-fit OLS + 168h seasonal-naive baseline, complete-local-day peak metrics, `prototype/reports/model_evaluation.md`, and `/models/` Django view):

### 1. Immutable Modeling Schema (`gridforecast/models/modeling.py`, Migration `0019`, PR #43)

Create three immutable models linked to the existing authority spine and weather proxy run via `on_delete=models.PROTECT`:

- **`ModelRun`:** Persists one immutable run per authority (`SWPP`, `MISO`, `ERCO`) with:
  - Foreign keys `authority` (`Authority`) and `weather_proxy_run` (`WeatherProxyRun`).
  - Window and protocol fields: `start_utc`, `end_utc`, `fit_cutoff_utc`, `algorithm_version` (`"study-2025-ols-seasonal-naive-v1"` for full-study evaluation; preparation/check services accept explicit algorithm/window configuration), and DB-constrained `experiment_label` (`"retrospective_under_availability_assumptions"`).
  - Digest-bound canonical JSON fields validated via `configuration_identity()` (ADR-0023, zero binary JSON floats): `configuration` / `configuration_sha256`, `input_evidence` / `input_sha256`, `preprocessing` (JSON object), `coefficients` (JSON object), `results` / `result_sha256`, and `created_at`. Exact integers/rationals are stored for counts/sums, and canonical decimal strings (`str` / `repr`-clean exact decimal text) are stored for continuous OLS scaling parameters, coefficients, and float metrics so `configuration_identity()` remains strict and deterministic.
  - Database constraints: `end_utc > start_utc`, `start_utc <= fit_cutoff_utc <= end_utc`, `CheckConstraint(experiment_label="retrospective_under_availability_assumptions")`, and `UniqueConstraint(fields=["configuration_sha256", "input_sha256"])`.
  - `input_evidence` records streaming SHA-256 digests over all modeling input families (`D`, `NG`, `FUEL_NG`, `FUEL_WND`, `TI`, and `WeatherProxyRun`/`AuthorityWeatherHour`/`WeatherContributor`), import/weather identities, and append-only `live_watermarks` `(count, max_id)` for fast verified reads alongside `verify_live_inputs=True`.

- **`AvailabilityCheck` (`related_name="availability_checks"`):** Persists one normalized immutable ledger row per `(run, authority_hour)` (`26,280` rows across the three target runs):
  - Temporal & origin fields: `authority_hour` (`AuthorityHour`), `interval_start_utc`, `partition` (`"train" | "validation" | "holdout"`), `local_date`, `local_hour` (`0..23`), `local_fold` (`0 | 1`), `origin_utc` (preceding local operating-day noon in UTC), `target_label_available_at_utc` (`interval_start_utc + 49h`), nullable `latest_grid_available_at_utc`, nullable `latest_weather_observed_at_utc`, nullable `latest_weather_available_at_utc`, `grid_delay_hours` (default `48`), and `weather_delay_hours` (default `24`).
  - Eligibility flags & reasons: `structural_eligible`, `target_demand_present`, `baseline_eligible`, `ols_feature_eligible`, `common_eligible` (`bool` fields), ordered `rejection_reasons` (`JSONField`), and float-free `constituent_summary` (`JSONField`) retaining `"calendar_availability": "calendar_known_ahead"`, `demand_window_resolved_count` (`0..24`), `weather_contributor_count`, every primary weather contributor's `{station_ghcnh_id, observed_at_utc, assumed_available_at_utc, passed}`, and any failed constituent details (`{family, interval_start_utc, assumed_available_at_utc, origin_utc, reason}`).
  - Constraints & indexes: `UniqueConstraint`s on `(run, authority_hour)` and `(run, interval_start_utc)`; `CheckConstraint`s for valid `partition`, `local_hour <= 23`, `local_fold <= 1`, `grid_delay_hours == 48`, `weather_delay_hours == 24`, and `common_eligible` shape (`common_eligible=True => structural_eligible=True, target_demand_present=True, baseline_eligible=True, ols_feature_eligible=True, rejection_reasons=[]`, `common_eligible=False => non-empty rejection_reasons`); composite indexes on `(run, partition)`, `(run, local_date)`, and `(run, common_eligible)`.

- **`Prediction` (`related_name="predictions"`):** Persists one normalized immutable row per `(run, authority_hour, comparator)` for out-of-sample scored `common_eligible=True` rows in `validation` and `holdout` (`comparator` in `("ols_lagged", "seasonal_naive_168h")`):
  - Foreign keys (`on_delete=models.PROTECT`): `run` (`ModelRun`), `availability_check` (`AvailabilityCheck`), `authority_hour` (`AuthorityHour`).
  - Fields: `comparator`, `interval_start_utc`, `partition` (`"validation" | "holdout"`), `local_date`, `actual_mw` (`BigIntegerField`), finite `predicted_mw` (`FloatField`), `error_mw` (`FloatField`, `predicted_mw - actual_mw`), and `absolute_error_mw` (`FloatField`, `>= 0`).
  - Constraints & indexes: `UniqueConstraint`s on `(run, authority_hour, comparator)` and `(run, interval_start_utc, comparator)`; `CheckConstraint`s for valid `comparator`, `partition in ("validation", "holdout")`, and `absolute_error_mw >= 0`; composite indexes on `(run, partition, comparator)` and `(run, comparator, local_date)`.
  - In-sample training fit diagnostics are stored in `ModelRun.results["training_fit"]` so `Prediction` strictly stores out-of-sample evaluation predictions.

### 2. Constituent-Level Availability Ledger & Chronological Boundaries (ADRs 0007, 0010, 0011, PR #43)

- **Operating clocks:** `America/Chicago` (with DST) for `SWPP` and `ERCO`; fixed `UTC-05:00` for `MISO`.
- **Per-row prediction origin:** `12:00` local operating time on `local_date - 1 day`, converted to canonical UTC (`origin_utc`).
- **Nominal UTC partitions:**
  - `train`: `[2025-01-01T00:00:00Z, 2025-09-01T00:00:00Z)` (`5,832` hours/authority)
  - `validation`: `[2025-09-01T00:00:00Z, 2025-11-01T00:00:00Z)` (`1,464` hours/authority)
  - `holdout`: `[2025-11-01T00:00:00Z, 2026-01-01T00:00:00Z)` (`1,464` hours/authority)
- **Frozen fit cutoff & structural boundary exclusions:**
  - Fit/preprocessing cutoff for all three authorities: **`2025-08-31T17:00:00Z`** (`2025-08-31 12:00` local operating time in both Central DST and fixed `UTC-05:00`).
  - Training label embargo: for training target start `s`, demand label `D(s)` is assumed available at `s + 1h + 48h = s + 49h`. Require `s + 49h <= 2025-08-31T17:00:00Z`. The latest usable training target start is `2025-08-29T16:00:00Z`; `[2025-08-29T17:00:00Z, 2025-09-01T00:00:00Z)` (**55 nominal hours per authority**) is excluded as `train_label_embargo`.
  - Validation and holdout leading local-day exclusions: `origin_utc >= 2025-08-31T17:00:00Z` excludes `[2025-09-01T00:00:00Z, 2025-09-01T05:00:00Z)` (`5` hours, `origin_before_fit_cutoff`), making `2025-09-01T05:00:00Z` the first scored validation target. Symmetrically, `[2025-11-01T00:00:00Z, 2025-11-01T05:00:00Z)` (`5` hours, `split_boundary_prior_local_day`) belongs to local October 31 and is excluded from holdout scoring, making `2025-11-01T05:00:00Z` the first scored holdout target. Holdout readiness check at `2025-10-31T17:00:00Z` reuses the August 31 fit unchanged with zero refitting.
- **Constituent-level availability verification:**
  - Every electricity constituent (`D(t - 168h)`, all 24 rolling intervals `D(t - 191h)` through `D(t - 168h)` inclusive, `NG(t - 168h)` requiring `value_mw > 0`, `FUEL_NG(t - 168h)`, `FUEL_WND(t - 168h)`, and `TI(t - 168h)`) must have a latest non-conflicting selected observation passing raw-payload agreement and satisfying `interval_start_utc + 49h <= origin_utc`.
  - Weather composite `AuthorityWeatherHour(t - 168h)` must have valid `temperature_numerator is not None` (`contributor_count >= minimum_stations`) and **every** contributing `WeatherContributor`'s `StationHour.candidate.observed_at_utc + 24h <= origin_utc`.
  - Calendar indicators are marked `calendar_known_ahead`. Published `DF`, target-hour observations, and silent interpolation or zero-filling are strictly forbidden.
  - Baseline eligibility requires `structural_eligible`, `target_demand_present`, and eligible `D(t - 168h)`. Common comparator eligibility requires `baseline_eligible and ols_feature_eligible`.

### 3. Exact ADR-0004 17-Feature Vector Specification (PR #43)

For each target interval `t` with operating-clock `local_date` and `local_hour`:

1. `hour_sin` = `sin(2 * pi * local_hour / 24)`
2. `hour_cos` = `cos(2 * pi * local_hour / 24)`
3. `annual_sin` = `sin(2 * pi * (day_of_year - 1) / days_in_year)` (from target `local_date`, using `366` when `local_date.year == 2024` on leading UTC hours and `365` for `2025`)
4. `annual_cos` = `cos(2 * pi * (day_of_year - 1) / days_in_year)`
5–10. `dow_tue`, `dow_wed`, `dow_thu`, `dow_fri`, `dow_sat`, `dow_sun` (`1.0` / `0.0` indicators on target `local_date.weekday()`, Monday = all `0.0`)
11. `demand_lag_168h_mw` = `float(D(t - 168h))`
12. `demand_mean_191h_168h_mw` = exact 24-hour mean `sum(D(t - 191h .. t - 168h)) / 24.0` (no partial rolling windows)
13. `gas_share_lag_168h` = `FUEL_NG(t - 168h) / NG(t - 168h)` (`NG(t - 168h) > 0` required)
14. `wind_share_lag_168h` = `FUEL_WND(t - 168h) / NG(t - 168h)` (`NG(t - 168h) > 0` required; `FUEL_WNB` is structurally absent across all three authorities)
15. `total_interchange_lag_168h_mw` = `float(TI(t - 168h))` (signed whole MW)
16. `hdd_18c_lag_168h` = `max(18.0 - float(T_lag_168h), 0.0)`
17. `cdd_18c_lag_168h` = `max(float(T_lag_168h) - 18.0, 0.0)`

Plus OLS intercept = `18` parameters per authority.

### 4. Single-Fit Per-Authority OLS, Elapsed-168h Baseline, and Complete-Day Peak Evaluation (ADRs 0004, 0011, 0019, PR #44)

- **Training-only fit (`fit_cutoff_utc = 2025-08-31T17:00:00Z`):** Fit `sklearn.preprocessing.StandardScaler()` + `sklearn.linear_model.LinearRegression(fit_intercept=True)` strictly on retained `train` `common_eligible=True` rows per authority. Freeze feature order, standardized coefficients/intercept, back-transformed original-unit coefficients/intercept, and scaler means/scales in `ModelRun` as canonical decimal strings. Zero validation-based tuning, feature selection, or October/November refit.
- **Identical comparator masks & qualified archived `DF`:** Score `ols_lagged` and `seasonal_naive_168h` (`D(t - 168h)`) on identical `common_eligible` rows per authority and partition (`validation`, `holdout`), reporting `MAE`, signed bias (`predicted - actual`), and `WAPE` (`None` if `sum(abs(actual)) == 0`). Report archived EIA `DF` separately on the 3-way intersection (`common_eligible and valid_archived_DF`), explicitly labeled as currently archived EIA `DF` (never an OLS predictor).
- **Complete local-day peak metrics:** Require all expected UTC intervals of each operating `local_date` (`23`h on Central Mar 9, `25`h on Central Nov 2, `24`h on all other Central and all MISO days; excluding split-boundary Oct 31 and year-boundary Dec 31) to be `common_eligible=True`. Use the **earliest UTC interval start** among tied equal maxima for both actual and predicted peaks; compute daily `peak_magnitude_error_mw = abs(max_pred - max_actual)`, `error_at_actual_peak_mw = abs(pred(t_actual_peak) - actual_peak)`, and `peak_timing_error_hours = abs((t_pred_peak - t_actual_peak).total_seconds()) / 3600.0`.
- **ADR-0009 monthly conditional sample gate & honest reporting:** Evaluate `>= 90%` monthly `common_eligible / expected_hours` per authority/month (`2025-01`..`2025-12`, plus boundary-adjusted disclosures), explicitly surfacing `ERCO` `2025-12` failure, and preserve honest results if OLS underperforms `seasonal_naive_168h`.

### 5. Management Command, Report, and `/models/` View (PR #44)

- **`python manage.py run_study_modeling`:** Executes full-study availability checks, single-fit OLS, baseline scoring, and metrics persistence (`--verify-only` supported), refusing development-slice databases, enforcing exact replay reuse and `changed_during_build` rollback guard, and writing deterministic `prototype/reports/model_evaluation.md`.
- **`/models/` Django route (`study_models.html`):** `@require_safe` read-only view wired in `config/urls.py` (mode-switched or `503` when unbuilt/stale/corrupt, zero DB writes on GET/HEAD, HTML autoescaped), linked from `study_dashboard.html`, displaying **Retrospective under availability assumptions** prominently beside every summary, OLS vs. `seasonal_naive_168h` (and separately qualified archived `DF`) hourly + peak tables, sample-loss funnel, ADR-0009 conditional coverage gates, frozen coefficients, and limitations.

## Alternatives Considered

- **Persist one SQL row per constituent check (`~867,240` rows across 33 constituents x `26,280` hours):** Rejected as excessive SQLite bloat for fixed checks; storing `26,280` normalized `AvailabilityCheck` rows with structured `rejection_reasons`, resolved counts, latest timestamps, weather contributor ledger, and failed constituent details preserves full constituent-level auditability without inflating SQLite.
- **Fit unstandardized OLS without `StandardScaler`:** Rejected because demand MW (`~10^4–10^5`), shares (`0..1`), and harmonic terms (`-1..1`) span orders of magnitude; fitting `StandardScaler` strictly on retained `train` rows improves numerical conditioning and allows storing both standardized and original-unit coefficients cleanly.
- **Store IEEE binary floats in `ModelRun` JSON fields:** Rejected because `configuration_identity()` (ADR-0023) strictly forbids binary JSON floats for deterministic SHA-256 identity. Canonical decimal strings preserve exact float reproducibility alongside integer counts.
- **Include in-sample `train` rows in `Prediction` or refit on October 31:** Rejected because `Prediction` should remain strictly out-of-sample (`validation`/`holdout`) and ADR-0011 explicitly prohibits post-August refitting or validation tuning.
- **Combine `FUEL_WND + FUEL_WNB` with zero-fill fallback:** Rejected because `FUEL_WNB` has 0 valid observations across all three authorities and zero-filling violates ADR-0009.

## Rationale

Separating PR #43 (immutable schema, constituent availability ledger, and exact ADR-0004 feature extraction) from PR #44 (single-fit OLS, seasonal-naive baseline, peak metrics, report, and `/models/` UI) keeps each review boundary focused and independently verifiable. Storing normalized `AvailabilityCheck` and `Prediction` rows alongside digest-bound `ModelRun` metadata ensures `/models/` renders verified database-backed results in milliseconds without refitting during HTTP requests, while strictly enforcing ADR-0010/0011 leakage guards and honest ADR-0009 disclosures.

## Consequences

- Full-study `run_study_modeling` runtime, SQLite storage growth for `26,280` `AvailabilityCheck` + `Prediction` rows, peak RSS, and actual OLS vs. seasonal-naive holdout metrics remain **unmeasured until PR #43 / PR #44 execution on disposable SQLite**.
- Preserves Phase 1 development-slice models/views/tests (`test_slice.py`, `test_reliability.py`) and Phase 3 reliability models/views/tests (`AnalysisRun`, `AnalysisHour`, `test_study_reliability.py`, `test_study_dashboard.py`) completely untouched.
- Assumes `SelectionDecision`, `WeatherSelectionDecision`, and candidate observation tables remain append-only under supported services; `verify_live_inputs=True` provides full streaming verification on demand.

## Verification

- **PR #43:** Run `manage.py check`, `check --settings=config.study_settings`, `makemigrations --check --dry-run`, migration SQL/plan inspection for `0019`, and `manage.py test gridforecast.tests.test_availability gridforecast.tests.test_time gridforecast.tests.test_authority_spine --verbosity 2` verifying:
  - `ModelRun`, `AvailabilityCheck`, and `Prediction` constraints, immutability, and 26 -> 29 discovered models (`test_authority_spine.py`),
  - Central DST (`23`h Mar 9 / `25`h Nov 2 / `local_fold`) and MISO fixed `UTC-05:00` origins,
  - Exact 48h grid / 24h weather boundary equality (`<= origin_utc` passes, `+1h` fails) across `D(t-168h)`, all 24 `D(t-191h..t-168h)` rolling constituents, `NG > 0`, `FUEL_NG`, `FUEL_WND`, `TI`, and every `WeatherContributor` primary station report,
  - `55`-hour August 29 17:00Z training embargo, `5`-hour September 1 and November 1 leading exclusions, and December 2024 warm-up lookup for January 2025 targets,
  - Exact ADR-0004 17-feature vector values (exclusion of `DF`, target-hour covariates, and non-positive `NG`; zero interpolation).
- **PR #44:** Run `manage.py test gridforecast.tests.test_modeling gridforecast.tests.test_availability gridforecast.tests.test_time --verbosity 2`, full-study disposable SQLite benchmark (`run_study_modeling` cold/warm, DB size, RSS, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`), `prototype/reports/model_evaluation.md` generation, and `/models/` HTTP `200`/`503`/`405` + zero-write read verification.

## Concrete Scope for Approval

### PR #43 (`feat/phase4-availability-and-features`)

| Path | Expected change |
|---|---|
| `prototype/gridforecast/models/modeling.py`, `prototype/gridforecast/models/__init__.py`, `prototype/gridforecast/migrations/0019_modeling.py` | Add immutable `ModelRun`, `AvailabilityCheck`, and `Prediction` models, constraints, indexes, and schema migration `0019`; export all three in `models/__init__.py`. |
| `prototype/gridforecast/availability.py` | Implement study database guards, preceding-local-day noon `origin_utc` derivation, chronological partition/embargo/boundary classification, constituent-level 48h grid / 24h weather availability ledger, and exact ADR-0004 17-feature vector extraction (`D(t-168h)`, 24h mean `D(t-191h..t-168h)`, `FUEL_NG/NG`, `FUEL_WND/NG`, signed `TI`, `18C` HDD/CDD, calendar harmonics/weekdays; no `DF`, no target-hour covariates, no interpolation). |
| `prototype/gridforecast/tests/test_authority_spine.py` | Scoped model-discovery test update adding `ModelRun`, `AvailabilityCheck`, and `Prediction` (26 -> 29 declared models). |
| `prototype/gridforecast/tests/test_availability.py` | Synthetic + authentic availability, cutoff equality, 24h rolling constituent, weather contributor, 55h embargo, 5h leading exclusions, warm-up lag, non-positive `NG`, conflict exclusion, and 17-feature tests. |
| `prototype/gridforecast/tests/test_time.py` | Extend time tests with Central DST (`Mar 9`/`Nov 2`) vs. MISO fixed `UTC-05:00` preceding-local-day noon origin and boundary checks. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/PR_PLAN.md`, `prototype/docs/decisions/README.md`, `prototype/docs/decisions/pr-phase4-availability-and-features/0058-*.md`, `AI_LOG.md` | Record ADR-0058 approval/index, document Phase 4 modeling schema & availability ledger, update PR #43 status, and log verification. |

### PR #44 (`feat/phase4-regression-and-baseline`)

| Path | Expected change |
|---|---|
| `prototype/gridforecast/modeling.py`, `prototype/gridforecast/management/commands/run_study_modeling.py` | Implement single-fit August 31 `17:00Z` OLS + elapsed-168h seasonal-naive baseline, complete-local-day peak metrics with earliest-tie UTC timing, ADR-0009 monthly conditional sample gate, fast watermarked verification, deterministic `prototype/reports/model_evaluation.md` writer, and CLI command. |
| `prototype/reports/model_evaluation.md` | Committed full-study evaluation report across `SWPP`, `MISO`, and `ERCO`. |
| `prototype/config/urls.py`, `prototype/gridforecast/selectors.py`, `prototype/gridforecast/views.py`, `prototype/gridforecast/templates/gridforecast/study_models.html`, `prototype/gridforecast/templates/gridforecast/study_dashboard.html` | Add read-only `/models/` selector/view/template labeled **Retrospective under availability assumptions** and navigation link from `study_dashboard.html`. |
| `prototype/gridforecast/tests/test_modeling.py` | Synthetic + authentic modeling tests (August 31 fit cutoff, training-only scaler, seasonal-naive equality, peak ties, zero-denominator WAPE, honest OLS loss retention, replay/staleness, and `/models/` HTTP checks). |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/PR_PLAN.md`, `AI_LOG.md` | Sync modeling documentation, Phase 4 completion status, and disposable benchmark results. |

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [PR roadmap](../../PR_PLAN.md), [AGENTS.md](../../../../AGENTS.md), and [AI_LOG.md](../../../../AI_LOG.md).
