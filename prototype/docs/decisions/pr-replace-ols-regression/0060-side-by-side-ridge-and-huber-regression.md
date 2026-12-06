# ADR-0060: Side-by-side Phase 4 evaluation of 15-feature Ridge and Huber regressions alongside 17-feature OLS and 168h seasonal-naive baseline

**Status:** Approved
**Date:** 2026-12-05
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md) and [ADR-0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md) for side-by-side Phase 4 comparator evaluation while preserving ADR-0004's 17-feature OLS benchmark and [ADR-0007](../pr-phase0-design/0007-time-conventions.md)/[ADR-0009](../pr-phase0-design/0009-quality-gates.md)/[ADR-0010](../pr-phase0-design/0010-feature-availability.md)/[ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md)/[ADR-0014](../pr-phase0-design/0014-local-security.md)/[ADR-0019](../pr-phase0-design/0019-seasonal-naive-baseline.md)/[ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md)/[ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md) invariants)

**Approval recorded:** 2026-12-05. Developer replied "ADR approved", approving ADR-0060 and its concrete file plan on branch replace_ols_regression.

## Context

Phase 4 ([ADR-0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md), PRs #43–#44) implemented a single-fit per-authority OLS regression (`ols_lagged`) and an elapsed-168h seasonal-naive baseline (`seasonal_naive_168h`) evaluated on identical `common_eligible` hours across `SWPP`, `MISO`, and `ERCO` (`26,280` 2025 target hours, `17,182` out-of-sample `Prediction` rows). As recorded in [model_evaluation.md](../../../reports/model_evaluation.md), `seasonal_naive_168h` achieved substantially lower MAE than `ols_lagged` across all three authorities in both validation (`Sep–Oct`) and holdout (`Nov–Dec`), with positive signed bias nearly equal to MAE.

On a single year's data (`Jan–Aug` training evaluated on `Sep–Dec`), three structural factors drive that failure:

1. **Partial-year seasonal extrapolation:** `Jan–Aug` spans only two-thirds of the annual cycle, so fitting `annual_sin` and `annual_cos` on winter-through-summer hours extrapolates summer-skewed demand levels into autumn and winter (`feedback/final-project.md`).
2. **Collinearity between lagged demand terms:** `demand_lag_168h_mw` and `demand_mean_191h_168h_mw` are strongly collinear, causing unregularized OLS weights to take opposing signs (`+0.545` / `-0.548` in `SWPP`, `+0.873` / `-0.678` in `MISO`, `+0.720` / `-0.673` in `ERCO`) and anchoring the demand level heavily to the summer-skewed intercept and annual harmonics.
3. **Squared-error (`L2`) sensitivity:** Ordinary least squares weights large errors quadratically, increasing sensitivity to week-over-week weather swings and uncleaned reporting anomalies (such as `SWPP` flat-lined reported demand runs).

To test whether removing partial-year annual harmonics and applying L2 regularization (`Ridge`) and outlier-robust M-estimation (`HuberRegressor`) improves out-of-sample accuracy on raw hourly demand $D_t$—while preserving exact `ols_lagged` and `seasonal_naive_168h` numbers for direct comparison—we propose expanding Phase 4 into a four-comparator side-by-side benchmark.

## Decision

Extend the Phase 4 modeling pipeline, schema, report, and `/models/` view to evaluate four comparators side by side on identical `common_eligible` rows and complete local days:

### 1. Four Side-by-Side Comparators (`gridforecast/models/modeling.py`, Migration `0021`)

- Expand `MODEL_COMPARATORS` to:
  `("ols_lagged", "ridge_lagged", "huber_lagged", "seasonal_naive_168h")`.
- Update `Prediction.comparator` `choices` and the database `CheckConstraint` (`prediction_comparator_valid`) via migration `0021_modeling_ridge_huber_comparators.py`.
- Keep `AvailabilityCheck` (`26,280` full-study rows) and its `common_eligible` mask unchanged, because `annual_sin` and `annual_cos` are deterministic `calendar_known_ahead` terms with identical constituent availability. Full-study out-of-sample `Prediction` rows expand from `17,182` (`8,591 x 2`) to `34,364` (`8,591 x 4`).

### 2. Feature Subsets (`gridforecast/availability.py`)

- Preserve `FEATURE_NAMES` (all `17` ADR-0004 features) for `ols_lagged`.
- Define `OMITTED_ANNUAL_FEATURES = ("annual_sin", "annual_cos")` and `NO_ANNUAL_FEATURE_NAMES` (`15` features in canonical order: `hour_sin`, `hour_cos`, `dow_tue`, `dow_wed`, `dow_thu`, `dow_fri`, `dow_sat`, `dow_sun`, `demand_lag_168h_mw`, `demand_mean_191h_168h_mw`, `gas_share_lag_168h`, `wind_share_lag_168h`, `total_interchange_lag_168h_mw`, `hdd_18c_lag_168h`, `cdd_18c_lag_168h`).
- Parameterize `feature_vector_tuple(feature_row, feature_names=FEATURE_NAMES)` so callers can project either the 17-feature or 15-feature vector. Published `DF` and target-hour covariates remain strictly excluded.

### 3. Training-Only Single-Fit Estimators (`gridforecast/modeling.py`)

All parametric comparators predict raw `target_demand_mw` ($D_t$) and fit once per authority strictly on retained `train` `common_eligible=True` rows as of `fit_cutoff_utc = 2025-08-31T17:00:00Z` (`55`-hour training embargo respected; zero `Sep–Oct` validation tuning or post-August refitting):

- **`ols_lagged`:** `17` features (`FEATURE_NAMES`), training-only `StandardScaler()` + `LinearRegression(fit_intercept=True)` (unchanged reference).
- **`ridge_lagged`:** `15` features (`NO_ANNUAL_FEATURE_NAMES`), training-only `StandardScaler()` + `Ridge(alpha=selected_alpha, fit_intercept=True, solver="svd")`. `selected_alpha` is chosen strictly within chronologically ordered retained `train` rows via 5-fold forward-chaining `TimeSeriesSplit` MAE over predeclared `RIDGE_ALPHA_CANDIDATES = (0.1, 1.0, 10.0, 100.0)` using fold-local `StandardScaler` instances (tie-breaking toward larger `alpha`; deterministic fallback `alpha = 10.0` when `len(eligible_train) < 12` in small synthetic unit tests).
- **`huber_lagged`:** `15` features (`NO_ANNUAL_FEATURE_NAMES`), training-only `StandardScaler()` + `HuberRegressor(epsilon=1.35, alpha=1.0, max_iter=1000, tol=1e-5, fit_intercept=True)` (deterministic L-BFGS-B M-estimator; `alpha=1.0` stabilizes collinearity and prevents zero-residual scale collapse on noiseless synthetic fixtures).

### 4. ADR-0023 Canonical JSON Schemas & Honest Side-by-Side Reporting

- Bump `STUDY_MODEL_ALGORITHM = "study-2025-multi-linear-seasonal-naive-v2"`, `MODEL_CONFIG_SCHEMA = "gridforecast-study-modeling-config-v2"`, and `MODEL_RESULT_SCHEMA = "gridforecast-study-modeling-result-v2"`.
- Store float-free canonical decimal strings (`_dec_str`) in:
  - `ModelRun.preprocessing`: both the 17-feature (`ols_lagged`) and 15-feature (`ridge_lagged` / `huber_lagged`) `StandardScaler` means and scales plus the Ridge training-CV alpha selection ledger.
  - `ModelRun.coefficients`: standardized and back-transformed original-unit intercepts and feature weights for `ols_lagged`, `ridge_lagged`, and `huber_lagged`, plus `ridge_alpha` and `huber_scale_sigma`.
  - `ModelRun.results`: 4-way `training_fit`, 4-way `hourly_common_sample`, per-model `vs_seasonal_naive` MAE deltas and win/loss flags, 4-way `complete_local_day_peaks`, and 5-way `archived_df` intersection. Retain disappointing outcomes honestly wherever `seasonal_naive_168h` still achieves lower MAE.

### 5. Report, `/models/` View, and `review_demo` Integration

- Update `render_model_evaluation_markdown()`, `prototype/reports/model_evaluation.md`, `selectors.study_models_page()`, and `study_models.html` to present all 4 comparators side by side across hourly accuracy, complete-local-day peaks, qualified archived-`DF` intersection, and original-unit parameter tables (displaying `— (omitted)` for `annual_sin` and `annual_cos` on `ridge_lagged` and `huber_lagged`).
- Re-prepare study persistence via `python manage.py review_demo --prepare-new-run` (or fresh `db.study.sqlite3`) so `PreparationState` records migration `0021`, `v2` modeling configuration, and `34,364` `Prediction` rows.

## Alternatives Considered

- **Replacing `ols_lagged` outright instead of keeping it side by side:** Rejected because keeping 17-feature `ols_lagged` directly isolates the impact of omitting partial-year annual harmonics and applying regularization/robust loss on the exact same common sample.
- **Retaining `annual_sin` and `annual_cos` in `Ridge` and `HuberRegressor`:** Rejected because `Jan–Aug` covers only two-thirds of the year, distorting `Sep–Dec` seasonal extrapolation regardless of linear penalty.
- **Modeling residual $\Delta D_t = D_t - D_{t-168}$ or adding `HistGradientBoostingRegressor` in this step:** Deferred as potential follow-up comparators after first establishing how 15-feature linear `Ridge` and `HuberRegressor` perform directly on raw $D_t$.
- **Tuning `Ridge` or `HuberRegressor` hyperparameters on `Sep–Oct` validation:** Rejected because `ADR-0011` prohibits validation-driven tuning or model selection.

## Rationale

Comparing `ols_lagged` (17 features), `ridge_lagged` (15 features), `huber_lagged` (15 features), and `seasonal_naive_168h` on identical `common_eligible` hours requires zero new dependencies (`scikit-learn==1.9.1` is already pinned), preserves full `ADR-0010`/`ADR-0011`/`ADR-0023` auditability and deterministic SHA-256 replay, and provides an apples-to-apples test of both partial-year harmonic removal and L2/Huber estimation without touching Phase 1–3 code or data.

## Consequences

- Full-study `run_study_modeling` runtime, SQLite growth for doubling `Prediction` rows (`17,182` -> `34,364`), peak RSS, and actual `ridge_lagged` and `huber_lagged` validation/holdout metrics remain **unmeasured until implementation and full-study execution**.
- Phase 1 development-slice models/views/tests (`test_slice.py`, `test_reliability.py`) and Phase 3 reliability models/views/tests (`AnalysisRun`, `AnalysisHour`, `test_study_reliability.py`, `test_study_dashboard.py`) remain untouched.
- Existing `db.study.sqlite3` prepared under `v1` will be flagged as `stale_schema` / `stale_configuration` by `review_demo` until re-prepared (`--prepare-new-run` or clean rebuild), as required by `ADR-0059` fail-closed verification.

## Verification

- Run `manage.py check`, `manage.py check --settings=config.study_settings`, `manage.py makemigrations --check --dry-run`, and inspect `sqlmigrate gridforecast 0021`.
- Run `manage.py test gridforecast.tests.test_modeling gridforecast.tests.test_availability gridforecast.tests.test_review_demo gridforecast.tests.test_authority_spine --verbosity 2` and the full `manage.py test gridforecast.tests` suite, verifying:
  - `Prediction.comparator` constraint accepts all 4 comparators and rejects unknown values;
  - `ridge_lagged` and `huber_lagged` strictly use `15` features (omitting `annual_sin` and `annual_cos`), fit strictly on `train` `common_eligible=True` rows, choose `Ridge` alpha strictly within chronological `train` `TimeSeriesSplit`, and match back-transformed original-unit coefficients;
  - identical `common_eligible` masks across all 4 comparators, honest reporting when any model loses to `seasonal_naive_168h`, `/models/` HTTP `200`/`503`/`405` + zero-write read verification, and deterministic `model_evaluation.md` rendering;
  - full-study `run_study_modeling` / `review_demo --no-server` cold & warm verification on `config.study_settings`.

## Concrete Scope for Approval

| Path | Expected change |
|---|---|
| `prototype/gridforecast/models/modeling.py`, `prototype/gridforecast/migrations/0021_modeling_ridge_huber_comparators.py` | Expand `MODEL_COMPARATORS` to `("ols_lagged", "ridge_lagged", "huber_lagged", "seasonal_naive_168h")` and migrate `Prediction` comparator choices and `CheckConstraint`. |
| `prototype/gridforecast/availability.py` | Add `OMITTED_ANNUAL_FEATURES`, `NO_ANNUAL_FEATURE_NAMES`, and optional `feature_names` parameter to `feature_vector_tuple()`. |
| `prototype/gridforecast/modeling.py` | Bump `v2` schema/algorithm constants; replace single-model OLS fitting with `fit_authority_models()` (`ols_lagged` 17-feat, `ridge_lagged` 15-feat with train-only `TimeSeriesSplit` alpha selection, `huber_lagged` 15-feat); generalize `ModelRun` JSON payloads, 4-way metrics, peak evaluation, 5-way archived-`DF` comparison, and `render_model_evaluation_markdown()`. |
| `prototype/gridforecast/selectors.py`, `prototype/gridforecast/templates/gridforecast/study_models.html` | Generalize `study_models_page()` and `/models/` template tables for all 4 comparators, multi-model parameter display (`— (omitted)` for `annual_sin`/`annual_cos` on Ridge/Huber), and updated copy. |
| `prototype/gridforecast/tests/test_modeling.py`, `prototype/gridforecast/tests/test_availability.py`, `prototype/gridforecast/tests/test_review_demo.py` | Update unit and lifecycle tests for 4 comparators, 15-feature omission, train-only Ridge CV, Huber stability, `ModelRun` JSON shapes, `/models/` view, and `review_demo` fingerprint. |
| `prototype/reports/model_evaluation.md` | Regenerate full-study evaluation report from verified `v2` `ModelRun`s. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Mark `ADR-0060` Approved after authorization, index it, document the 4-comparator Phase 4 workflow/migration count, and log contemporaneous activity/verification. |
