# ADR-0061: Residual weekly-difference QuantileRegressor and HistGradientBoostingRegressor with 96h demand and 72h weather lags

**Status:** Approved
**Date:** 2026-12-05
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md), [ADR-0010](../pr-phase0-design/0010-feature-availability.md), [ADR-0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md), and [ADR-0060](0060-side-by-side-ridge-and-huber-regression.md) for 6-comparator Phase 4 evaluation while preserving [ADR-0007](../pr-phase0-design/0007-time-conventions.md)/[ADR-0009](../pr-phase0-design/0009-quality-gates.md)/[ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md)/[ADR-0014](../pr-phase0-design/0014-local-security.md)/[ADR-0019](../pr-phase0-design/0019-seasonal-naive-baseline.md)/[ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md)/[ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md) invariants)

**Approval recorded:** 2026-12-05. Developer replied "ADR approved", approving ADR-0061 and its concrete file plan on branch replace_ols_regression.

## Context

In [ADR-0060](0060-side-by-side-ridge-and-huber-regression.md) (committed at `4b9f821`), omitting `annual_sin` and `annual_cos` (`15` features) with `Ridge` and `HuberRegressor` on raw hourly demand $D_t$ reduced out-of-sample MAE by ~55%–68% versus 17-feature `ols_lagged` across all six evaluation partitions and outperformed `seasonal_naive_168h` in `SWPP` and `MISO` holdout (`Nov–Dec`). However, both models still trailed `seasonal_naive_168h` across all three `validation` partitions (`Sep–Oct`) and in `ERCO` holdout.

Inspecting the fitted `ADR-0060` parameters in [model_evaluation.md](../../../reports/model_evaluation.md) explains why:

1. **Raw-$D_t$ shrinkage toward the `Jan–Aug` training mean:** Because `ridge_lagged` and `huber_lagged` predict raw $D_t$, L2 regularization shrinks the combined autoregressive weights (`demand_lag_168h_mw + demand_mean_191h_168h_mw ≈ 0.31–0.44`) toward zero, pulling predictions back toward the summer-heavy `Jan–Aug` training intercept (`20,349–55,183 MW`) during milder `Sep–Oct` shoulder weeks.
2. **Seven-day lag decorrelation and linear flatness:** Relying solely on `t − 168h` predictors misses 3-to-4-day synoptic weather shifts even though closer lags (`D(t - 96h)` and `WeatherProxy(t - 72h)`) are strictly legal under [ADR-0010](../pr-phase0-design/0010-feature-availability.md)'s `+48h` grid and `+24h` weather reporting delays relative to preceding-local-day noon `origin_utc`. Linear models also apply a single flat temperature slope across all 24 hours rather than capturing `hour × temperature × weekday` interactions.

## Decision

Expand Phase 4 into a six-comparator side-by-side evaluation preserving the existing `ols_lagged` (`17f`), `ridge_lagged` (`15f`), `huber_lagged` (`15f`), and `seasonal_naive_168h` benchmarks unchanged on their own feature sets, while adding two residual weekly-difference ($\Delta D_t = D_t - D_{t-168}$) models using an `18`-feature closer-lag vector:

### 1. Six Side-by-Side Comparators (`gridforecast/models/modeling.py`, Migration `0022`)

- Expand `PARAMETRIC_COMPARATORS` to:
  `("ols_lagged", "ridge_lagged", "huber_lagged", "quantile_delta_lagged", "hist_gbr_delta_lagged")`
  and `MODEL_COMPARATORS` to `(*PARAMETRIC_COMPARATORS, "seasonal_naive_168h")`.
- Migrate `Prediction.comparator` `choices` and the database `CheckConstraint` (`prediction_comparator_valid`) in `0022_modeling_residual_and_closer_lag_comparators.py`.

### 2. Closer-Lag Constituent Checks & Full-Rank 18-Feature Vector (`gridforecast/availability.py`)

- Keep `FEATURE_NAMES` (`17` lag-168h features for `ols_lagged`) and `NO_ANNUAL_FEATURE_NAMES` (`15` lag-168h features for `ridge_lagged` and `huber_lagged`) unchanged on predictors so the side-by-side comparison cleanly isolates estimator and lag effects.
- Add two constituent-level availability checks in `evaluate_hour_availability()` under [ADR-0010](../pr-phase0-design/0010-feature-availability.md)'s exact `+48h` grid / `+24h` weather delay rules (`<= origin_utc`):
  - `D(t - 96h)` (`DEMAND_CLOSER_LAG_HOURS = 96`): latest non-conflicting selected `DemandObservation` passing raw-payload agreement and `interval_start_utc + 49h <= origin_utc` (recording `missing_demand_lag_96h` or `grid_constituent_after_origin` on failure).
  - `AuthorityWeatherHour(t - 72h)` (`WEATHER_CLOSER_LAG_HOURS = 72`): valid composite weather proxy (`temperature_numerator is not None`) with **every** contributing `WeatherContributor` report satisfying `observed_at_utc + 24h <= origin_utc` (recording `missing_weather_proxy_lag_72h` or `weather_constituent_after_origin` on failure).
- **Verified full-study sample impact (`db.study.sqlite3` pre-flight check):** Across all `26,280` 2025 target hours (including Central DST `23h` Mar 9 and `25h` Nov 2), `0` hours fail the `origin_utc` availability cutoff for `D(t - 96h)` or `WeatherProxy(t - 72h)`. Requiring these two closer-lag constituents inside `common_eligible` (to preserve [ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md) Rule 5's identical-row comparator mask) retains `5,777` (`SWPP`), `5,683` (`MISO`), and `5,773` (`ERCO`) training hours and `8,499` out-of-sample common hours (`50,994` `Prediction` rows across 6 comparators), with `ERCO 2025-12` (`77.15%`) and `MISO 2025-08` (`88.84%`) transparently flagged under [ADR-0009](../pr-phase0-design/0009-quality-gates.md)'s `>= 90%` monthly conditional gate.
- Define full-rank `CLOSER_LAG_FEATURE_NAMES` (`18` features = `NO_ANNUAL_FEATURE_NAMES` plus:
  - `demand_diff_96h_168h_mw = float(D(t - 96h) - D(t - 168h))`
  - `hdd_18c_lag_72h = max(18.0 - float(T(t - 72h)), 0.0)`
  - `cdd_18c_lag_72h = max(float(T(t - 72h)) - 18.0, 0.0)`
  omitting redundant exact linear combinations such as `T(t - 72h) - T(t - 168h)`). Published `DF`, target-hour observations, and interpolation remain strictly excluded.

### 3. Residual $\Delta D_t = D_t - D_{t-168}$ Training-Only Estimators (`gridforecast/modeling.py`)

Both new comparators fit once per authority strictly on retained `train` `common_eligible=True` rows as of `fit_cutoff_utc = 2025-08-31T17:00:00Z` (`55`-hour embargo, zero `Sep–Oct` validation tuning or post-August refitting) against residual target `y_delta = target_demand_mw - demand_lag_168h_mw`, reconstructing predictions as `predicted_mw = demand_lag_168h_mw + delta_pred`:

- **`quantile_delta_lagged`:** `18` features (`CLOSER_LAG_FEATURE_NAMES`), training-only `StandardScaler()` + `QuantileRegressor(quantile=0.5, alpha=selected_alpha, fit_intercept=True, solver="highs")`. `selected_alpha` is chosen strictly inside chronologically ordered retained `train` rows via 5-fold forward-chaining `TimeSeriesSplit` MAE over predeclared `QUANTILE_ALPHA_CANDIDATES = ("0.01", "0.1", "1.0", "5.0")` using fold-local `StandardScaler`s (tie-breaking toward larger `alpha`; deterministic fallback `"0.1"` when `len(eligible_train) < 12`). Because it predicts $\Delta D_t$ under L1 loss, regularization shrinks predictions toward `seasonal_naive_168h` rather than the `Jan–Aug` training mean.
- **`hist_gbr_delta_lagged`:** `18` features (`CLOSER_LAG_FEATURE_NAMES`), `HistGradientBoostingRegressor(loss="absolute_error", learning_rate=0.05, max_iter=150, max_depth=4, min_samples_leaf=eff_min_leaf, l2_regularization=1.0, random_state=20250831)` where `eff_min_leaf = max(1, min(50, len(eligible_train) // 3))`, executed inside `threadpoolctl.threadpool_limits(limits=1)` to guarantee bit-exact OpenMP determinism across replays.

### 4. `v3` ADR-0023 JSON Schemas, Importance Ledger, `/models/` UI & Report

- Bump `STUDY_MODEL_ALGORITHM = "study-2025-six-comparator-v3"`, `MODEL_CONFIG_SCHEMA = "gridforecast-study-modeling-config-v3"`, and `MODEL_RESULT_SCHEMA = "gridforecast-study-modeling-result-v3"`.
- Persist float-free canonical decimal strings (`_dec_str`) in `ModelRun`:
  - `preprocessing`: `features_17`, `features_15_no_annual`, and `features_18_closer_lags` `StandardScaler` means/scales plus `ridge_cv` and `quantile_cv` alpha selection ledgers.
  - `coefficients`: standardized and original-unit parameters for `ols_lagged`, `ridge_lagged`, and `huber_lagged`; both $\Delta D_t$ original-unit parameters and implied raw-$D_t$ parameters (adding `+1.0` to `demand_lag_168h_mw`) for `quantile_delta_lagged`; and hyperparameters plus deterministic training-set `permutation_importance` (`scoring="neg_mean_absolute_error"`, `n_repeats=5`, `random_state=20250831`) for `hist_gbr_delta_lagged`.
  - `results`: 6-way `training_fit`, `hourly_common_sample`, `vs_seasonal_naive`, `best_comparator`, `complete_local_day_peaks`, and 7-way `archived_df_intersection`.
- Update `render_model_evaluation_markdown()`, `prototype/reports/model_evaluation.md`, `selectors.study_models_page()`, and `study_models.html` to present all 6 comparators side by side (and 7-way with `archived_df`), plus parameter/importance tables.
- Re-prepare study persistence via `review_demo --prepare-new-run` (or clean `db.study.sqlite3`) so `PreparationState` records migration `0022`, `v3` modeling configuration, and `50,994` `Prediction` rows.

## Alternatives Considered

- **Separate `common_eligible` masks for 168h models vs. 96h/72h closer-lag models:** Rejected because [ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md) Rule 5 requires evaluating comparators on identical eligible target rows so MAE/WAPE differences reflect model behavior rather than sample composition (`98.9%` of prior out-of-sample hours are retained).
- **Adding `T(t - 72h) - T(t - 168h)` alongside `hdd_18c`/`cdd_18c` at both lags:** Rejected to avoid exact linear rank deficiency (`T = 18 + cdd - hdd`), keeping linear solvers well-conditioned.
- **Fitting `QuantileRegressor` / `HistGradientBoostingRegressor` on raw $D_t$:** Rejected because trees cannot extrapolate outside training target levels and raw-$D_t$ shrinkage pulls toward the `Jan–Aug` mean.

## Rationale

Predicting weekly demand changes ($\Delta D_t = D_t - D_{t-168}$) under MAE-aligned L1 objectives (`QuantileRegressor` and `HistGradientBoostingRegressor`) directly addresses both raw-level shrinkage bias and non-linear diurnal/temperature effects, while `D(t - 96h)` and `WeatherProxy(t - 72h)` supply fresher synoptic information without violating [ADR-0010](../pr-phase0-design/0010-feature-availability.md) availability delays or touching Phase 1–3 data.

## Consequences

- Adding `D(t - 96h)` and `WeatherProxy(t - 72h)` to `common_eligible` removes `92` out-of-sample hours (`8,591` -> `8,499`) and `26` training hours (`17,259` -> `17,233`) due to `ERCO` Dec missing demand and `Sep–Oct` missing weather proxy hours, slightly altering `ols_lagged`, `ridge_lagged`, `huber_lagged`, and `seasonal_naive_168h` sample denominators (`100%` disclosed in the sample-loss funnel and ADR-0009 gate table).
- Actual MAE, WAPE, peak metrics, runtime, and SQLite size (`50,994` `Prediction` rows) remain **unmeasured until ADR-0061 implementation and full-study execution**.

## Verification

- Run `manage.py check`, `manage.py check --settings=config.study_settings`, `manage.py makemigrations --check --dry-run`, and `sqlmigrate gridforecast 0022`.
- Run `manage.py test gridforecast.tests.test_availability gridforecast.tests.test_modeling gridforecast.tests.test_review_demo gridforecast.tests.test_authority_spine` and the full `manage.py test gridforecast.tests` suite, verifying `D(t-96h)` `+48h` / `WeatherProxy(t-72h)` `+24h` cutoffs, 18-feature projection, `Prediction` 6-comparator constraints, train-only `QuantileRegressor` CV, deterministic `HistGradientBoostingRegressor` (`threadpool_limits(1)`), `/models/` HTTP `200`/`503`/`405` + zero-write read verification, and deterministic `model_evaluation.md` rendering.
- Run `review_demo --prepare-new-run --no-server` (or fresh `review_demo --no-server`), `run_study_modeling --verify-only --output-markdown`, and `review_demo --verify-only` on `config.study_settings`.

## Concrete Scope for Approval

| Path | Expected change |
|---|---|
| `prototype/gridforecast/models/modeling.py`, `prototype/gridforecast/migrations/0022_modeling_residual_and_closer_lag_comparators.py` | Expand `PARAMETRIC_COMPARATORS` / `MODEL_COMPARATORS` to 6 comparators and migrate `Prediction.comparator` choices and `CheckConstraint`. |
| `prototype/gridforecast/availability.py` | Add `D(t-96h)` and `WeatherProxy(t-72h)` cutoff checks in `evaluate_hour_availability()`, add `CLOSER_LAG_FEATURE_NAMES` (18 features) and closer-lag vector builder, and bump `gridforecast-modeling-input-v2` if needed. |
| `prototype/gridforecast/modeling.py` | Bump `v3` schema/algorithm constants; add `quantile_delta_lagged` (train-only `TimeSeriesSplit` CV) and `hist_gbr_delta_lagged` (`threadpool_limits(1)`) in `fit_authority_models()`; generalize `ModelRun` JSON payloads, 6-way evaluation, 7-way `archived_df` intersection, and `render_model_evaluation_markdown()`. |
| `prototype/gridforecast/selectors.py`, `prototype/gridforecast/templates/gridforecast/study_models.html` | Render all 6 comparators side by side plus `HistGradientBoostingRegressor` permutation feature importances and `QuantileRegressor` parameters/CV metadata. |
| `prototype/gridforecast/tests/test_availability.py`, `prototype/gridforecast/tests/test_modeling.py` | Add tests for `D(t-96h)`/`WeatherProxy(t-72h)` cutoffs, 18-feature projection, 6-comparator constraints, residual $\Delta D_t$ `QuantileRegressor` & `HistGradientBoostingRegressor` determinism/isolation, and `/models/` UI. |
| `prototype/reports/model_evaluation.md`, `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Mark `ADR-0061` Approved once authorized, regenerate report, and sync docs/benchmarks/AI log. |
