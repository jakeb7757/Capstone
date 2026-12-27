"""Single-fit Phase 4 models (OLS, Ridge, Huber, residual Quantile & HistGBR), 168h seasonal-naive, peak evaluation, and report (ADRs 0058, 0060, 0061)."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from itertools import batched
import json
import math

from django.db import connection, transaction
from django.db.models import Count, Max
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.availability import (
    AvailabilityError,
    CAUSAL_DEMAND_QUALITY_POLICY,
    CLOSER_LAG_EXTRA_FEATURES,
    CLOSER_LAG_FEATURE_NAMES,
    DEVELOPMENT_PARSERS,
    FEATURE_NAMES,
    FIT_CUTOFF_UTC,
    HOLDOUT_START,
    NO_ANNUAL_FEATURE_NAMES,
    OMITTED_ANNUAL_FEATURES,
    STUDY_MODELING_REQUIRED_PARSERS,
    VALIDATION_START,
    compute_modeling_live_watermarks,
    feature_vector_tuple,
    prepare_authority_availability_and_features,
)
from gridforecast.demand_quality import DEFAULT_MIN_STALE_RUN_HOURS
from gridforecast.ingestion.eia_study import AUTHORITIES, TARGET_END, TARGET_START
from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    Authority,
    AuthorityHour,
    AvailabilityCheck,
    ImportRun,
    ModelRun,
    Prediction,
    PublishedForecastObservation,
    QualityIssue,
    SelectionDecision,
    SeriesDefinition,
    WeatherProxyMembership,
    WeatherProxyRun,
)
from gridforecast.models.modeling import (
    EXPERIMENT_LABEL,
    GRID_DELAY_HOURS,
    LINEAR_RAW_COMPARATORS,
    MODEL_COMPARATORS,
    PARAMETRIC_COMPARATORS,
    WEATHER_DELAY_HOURS,
)
from gridforecast.models.revisions import _valid_evidence_snapshot
from gridforecast.weather_proxies import STUDY_PROXY_SPECS, proxy_version_for_authority


STUDY_MODEL_ALGORITHM = "study-2025-six-comparator-v4"
MODEL_CONFIG_SCHEMA = "gridforecast-study-modeling-config-v4"
MODEL_RESULT_SCHEMA = "gridforecast-study-modeling-result-v4"
STUDY_BATCH_SIZE = 5000
ADR0009_CONDITIONAL_MONTHLY_THRESHOLD_PCT = 90
EXPERIMENT_DISPLAY_LABEL = "Retrospective under availability assumptions"

RIDGE_ALPHA_CANDIDATES = ("0.1", "1.0", "10.0", "100.0")
RIDGE_DEFAULT_ALPHA = "10.0"
RIDGE_CV_SPLITS = 5
RIDGE_MIN_CV_TRAIN_ROWS = 12
HUBER_EPSILON = "1.35"
HUBER_ALPHA = "1.0"
HUBER_MAX_ITER = 1000
HUBER_TOL = "0.00001"

QUANTILE_ALPHA_CANDIDATES = ("0.01", "0.1", "1.0", "5.0")
QUANTILE_DEFAULT_ALPHA = "0.1"
QUANTILE_Q = "0.5"

HIST_GBR_LEARNING_RATE = "0.05"
HIST_GBR_MAX_ITER = 150
HIST_GBR_MAX_DEPTH = 4
HIST_GBR_MIN_SAMPLES_LEAF = 50
HIST_GBR_L2_REG = "1.0"
HIST_GBR_RANDOM_STATE = 20250831
HIST_GBR_PERM_REPEATS = 5

ALL_PARAMETER_FEATURES = (*FEATURE_NAMES, *CLOSER_LAG_EXTRA_FEATURES)

MODELING_CAVEATS = (
    "Retrospective under availability assumptions: 48h grid and 24h weather reporting delays are design assumptions, not verified historical release timestamps.",
    "Each authority fits StandardScaler and five parametric comparators once as of 2025-08-31T17:00:00Z with a 55-hour training embargo [2025-08-29T17:00Z, 2025-09-01T00:00Z): 17-feature OLS, 15-feature Ridge and HuberRegressor on raw demand (omitting annual_sin/annual_cos), and 18-feature QuantileRegressor (q=0.5) and HistGradientBoostingRegressor (loss='absolute_error') on residual weekly differences (Dt - D(t-168h)) using D(t-96h) and WeatherProxy(t-72h), with zero validation tuning or refitting.",
    "Published EIA-930 Demand Forecast (DF) is strictly excluded from regression predictors and shown separately on the 7-way intersection as a currently archived comparator with unverified issue times.",
    "FUEL_WNB is 100% structurally non-reporting across SWPP, MISO, and ERCO; wind generation share uses active FUEL_WND / positive aggregate NG without zero-filling.",
    "Failed ADR-0009 monthly >=90% conditional regression sample gates (including SWPP 2025-02..07/10/12 under causal demand filtering, MISO 2025-08, and ERCO 2025-12) and any losses against the 168h seasonal-naive baseline are retained honestly without threshold waivers.",
    "Causal reported-demand anomaly filtering (ADR-0065) excludes >=6h stale runs truncated at origin_utc - 49h and values outside each authority's training-only frozen Tukey 3*IQR fence (plus D <= 0) from training and primary evaluation without look-ahead leakage; raw unfiltered-evaluation sensitivity is reported side by side.",
)


class ModelingError(ValueError):
    """Raised when Phase 4 modeling prerequisites, fits, or persisted evidence fail verification."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, message, code="invalid_modeling_state"):
    if not condition:
        raise ModelingError(code, message)


def _iso_z(instant):
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _dec_str(value, *, places=6):
    """Serialize a finite float or int as an exact canonical decimal string for ADR-0023 JSON."""
    _require(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)),
        "Non-finite numeric value cannot be serialized.",
        "non_finite_metric",
    )
    quant = Decimal(10) ** (-places)
    dec = Decimal(str(float(value))).quantize(quant, rounding=ROUND_HALF_UP)
    if dec == 0:
        dec = Decimal(0).quantize(quant)
    return format(dec, f".{places}f")


def _hash_canonical(hasher, payload):
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _resolve_authorities(authorities):
    if authorities is None or authorities == "all":
        return AUTHORITIES
    if isinstance(authorities, str):
        authorities = (authorities,)
    resolved = tuple(authorities)
    unknown = [a for a in resolved if a not in AUTHORITIES]
    _require(bool(resolved) and not unknown, f"Unsupported authority selection: {', '.join(unknown) or 'none'}.", "invalid_authority")
    return tuple(a for a in AUTHORITIES if a in set(resolved))


def study_modeling_configuration(
    authority_code,
    *,
    target_start=TARGET_START,
    target_end=TARGET_END,
    fit_cutoff_utc=FIT_CUTOFF_UTC,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
    enforce_full_year=True,
):
    """Return canonical ADR-0023 float-free modeling configuration."""
    _require(authority_code in AUTHORITIES, f"Unsupported authority: {authority_code}.", "invalid_authority")
    operating_clock = (
        Authority.OperatingClock.FIXED_EST if authority_code == "MISO" else Authority.OperatingClock.CENTRAL
    )
    return {
        "schema_version": MODEL_CONFIG_SCHEMA,
        "scope": {
            "authority": authority_code,
            "start_utc": _iso_z(target_start),
            "end_exclusive_utc": _iso_z(target_end),
            "fit_cutoff_utc": _iso_z(fit_cutoff_utc),
            "validation_start_utc": _iso_z(validation_start),
            "holdout_start_utc": _iso_z(holdout_start),
        },
        "enforce_full_year": bool(enforce_full_year),
        "operating_clock": operating_clock,
        "algorithm_version": STUDY_MODEL_ALGORITHM,
        "experiment_label": EXPERIMENT_LABEL,
        "result_schema": MODEL_RESULT_SCHEMA,
        "grid_delay_hours": GRID_DELAY_HOURS,
        "weather_delay_hours": WEATHER_DELAY_HOURS,
        "demand_quality_policy": CAUSAL_DEMAND_QUALITY_POLICY,
        "demand_stale_run_min_hours": DEFAULT_MIN_STALE_RUN_HOURS,
        "features": list(FEATURE_NAMES),
        "no_annual_features": list(NO_ANNUAL_FEATURE_NAMES),
        "closer_lag_features": list(CLOSER_LAG_FEATURE_NAMES),
        "omitted_annual_features": list(OMITTED_ANNUAL_FEATURES),
        "comparators": list(MODEL_COMPARATORS),
        "scaler": "StandardScaler(training_only)",
        "estimators": {
            "ols_lagged": {
                "estimator": "LinearRegression(fit_intercept=True)",
                "target": "raw_demand_mw",
                "features": list(FEATURE_NAMES),
            },
            "ridge_lagged": {
                "estimator": "Ridge(fit_intercept=True, solver='svd')",
                "target": "raw_demand_mw",
                "features": list(NO_ANNUAL_FEATURE_NAMES),
                "alpha_candidates": list(RIDGE_ALPHA_CANDIDATES),
                "default_small_sample_alpha": RIDGE_DEFAULT_ALPHA,
                "cv_strategy": f"TimeSeriesSplit(n_splits={RIDGE_CV_SPLITS}, metric='mae', train_only=True)",
            },
            "huber_lagged": {
                "estimator": "HuberRegressor(fit_intercept=True)",
                "target": "raw_demand_mw",
                "features": list(NO_ANNUAL_FEATURE_NAMES),
                "epsilon": HUBER_EPSILON,
                "alpha": HUBER_ALPHA,
                "max_iter": HUBER_MAX_ITER,
                "tol": HUBER_TOL,
            },
            "quantile_delta_lagged": {
                "estimator": "QuantileRegressor(quantile=0.5, fit_intercept=True, solver='highs')",
                "target": "delta_demand_168h_mw",
                "features": list(CLOSER_LAG_FEATURE_NAMES),
                "quantile": QUANTILE_Q,
                "alpha_candidates": list(QUANTILE_ALPHA_CANDIDATES),
                "default_small_sample_alpha": QUANTILE_DEFAULT_ALPHA,
                "cv_strategy": f"TimeSeriesSplit(n_splits={RIDGE_CV_SPLITS}, metric='mae', train_only=True)",
            },
            "hist_gbr_delta_lagged": {
                "estimator": "HistGradientBoostingRegressor(loss='absolute_error')",
                "target": "delta_demand_168h_mw",
                "features": list(CLOSER_LAG_FEATURE_NAMES),
                "learning_rate": HIST_GBR_LEARNING_RATE,
                "max_iter": HIST_GBR_MAX_ITER,
                "max_depth": HIST_GBR_MAX_DEPTH,
                "min_samples_leaf": HIST_GBR_MIN_SAMPLES_LEAF,
                "l2_regularization": HIST_GBR_L2_REG,
                "random_state": HIST_GBR_RANDOM_STATE,
            },
        },
        "baseline": "seasonal_naive_elapsed_168h",
        "peak_tie_rule": "earliest_utc_interval_start",
        "df_excluded_from_predictors": True,
    }


def _scaler_json(scaler, feature_names, fit_row_count):
    return {
        "fit_partition": "train",
        "fit_row_count": fit_row_count,
        "feature_names": list(feature_names),
        "means": {name: _dec_str(float(scaler.mean_[idx]), places=10) for idx, name in enumerate(feature_names)},
        "scales": {name: _dec_str(float(scaler.scale_[idx]), places=10) for idx, name in enumerate(feature_names)},
    }


def _backtransform_linear_params(scaler, model, feature_names):
    raw_coefs = [
        0.0 if float(scaler.var_[idx]) == 0.0 else float(model.coef_[idx]) / float(scaler.scale_[idx])
        for idx in range(len(feature_names))
    ]
    raw_intercept = float(model.intercept_) - sum(
        raw_coefs[idx] * float(scaler.mean_[idx]) for idx in range(len(feature_names))
    )
    return {
        "feature_names": list(feature_names),
        "standardized_intercept": _dec_str(float(model.intercept_), places=10),
        "standardized_coefficients": {
            name: _dec_str(float(model.coef_[idx]), places=10) for idx, name in enumerate(feature_names)
        },
        "original_unit_intercept": _dec_str(raw_intercept, places=10),
        "original_unit_coefficients": {
            name: _dec_str(raw_coefs[idx], places=10) for idx, name in enumerate(feature_names)
        },
    }


def fit_authority_ols(train_checks):
    """Fit training-only StandardScaler + LinearRegression once on retained common_eligible train rows."""
    import numpy as np
    from sklearn.linear_model import LinearRegression
    from sklearn.preprocessing import StandardScaler

    eligible_train = [
        item for item in train_checks
        if item["partition"] == "train" and item["common_eligible"] is True
    ]
    _require(
        len(eligible_train) >= 2,
        f"Need at least 2 common-eligible training rows to fit OLS; found {len(eligible_train)}.",
        "insufficient_training_rows",
    )

    x_train = np.array(
        [feature_vector_tuple(item["feature_values"], FEATURE_NAMES) for item in eligible_train],
        dtype=np.float64,
    )
    y_train = np.array(
        [float(item["target_demand_mw"]) for item in eligible_train],
        dtype=np.float64,
    )

    scaler = StandardScaler()
    x_scaled = scaler.fit_transform(x_train)
    model = LinearRegression(fit_intercept=True)
    model.fit(x_scaled, y_train)

    preprocessing_json = {
        "schema_version": "gridforecast-standard-scaler-v1",
        **_scaler_json(scaler, FEATURE_NAMES, len(eligible_train)),
    }
    coefficients_json = {
        "schema_version": "gridforecast-ols-coefficients-v1",
        "fit_partition": "train",
        "fit_row_count": len(eligible_train),
        **_backtransform_linear_params(scaler, model, FEATURE_NAMES),
    }
    configuration_identity(preprocessing_json)
    configuration_identity(coefficients_json)
    return scaler, model, preprocessing_json, coefficients_json


def _select_alpha_timeseries_cv(x_train, y_target, candidates, default_alpha, estimator_factory):
    """Select regularization alpha strictly inside chronological training rows via 5-fold TimeSeriesSplit MAE."""
    import numpy as np
    from sklearn.model_selection import TimeSeriesSplit
    from sklearn.preprocessing import StandardScaler

    if len(y_target) < RIDGE_MIN_CV_TRAIN_ROWS:
        return default_alpha, {
            "mode": "default_small_sample",
            "n_splits": 0,
            "metric": "mae_mw",
            "candidates": list(candidates),
            "mean_cv_mae_mw_by_alpha": {},
            "selected_alpha": default_alpha,
        }

    tscv = TimeSeriesSplit(n_splits=RIDGE_CV_SPLITS)
    cv_mae_by_alpha = {}
    for alpha_str in candidates:
        alpha_val = float(alpha_str)
        fold_maes = []
        for tr_idx, val_idx in tscv.split(x_train):
            fold_scaler = StandardScaler()
            fold_x_tr = fold_scaler.fit_transform(x_train[tr_idx])
            fold_x_val = fold_scaler.transform(x_train[val_idx])
            fold_est = estimator_factory(alpha_val)
            fold_est.fit(fold_x_tr, y_target[tr_idx])
            fold_pred = fold_est.predict(fold_x_val)
            fold_maes.append(float(np.mean(np.abs(fold_pred - y_target[val_idx]))))
        cv_mae_by_alpha[alpha_str] = _dec_str(sum(fold_maes) / float(len(fold_maes)), places=6)

    selected_alpha = min(
        candidates,
        key=lambda a: (Decimal(cv_mae_by_alpha[a]), -Decimal(a)),
    )
    return selected_alpha, {
        "mode": "time_series_split_5fold_mae",
        "n_splits": RIDGE_CV_SPLITS,
        "metric": "mae_mw",
        "candidates": list(candidates),
        "mean_cv_mae_mw_by_alpha": cv_mae_by_alpha,
        "selected_alpha": selected_alpha,
    }


def fit_authority_models(train_checks):
    """Fit training-only OLS (17f), Ridge (15f), Huber (15f), Quantile delta (18f), and HistGBR delta (18f)."""
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.inspection import permutation_importance
    from sklearn.linear_model import HuberRegressor, LinearRegression, QuantileRegressor, Ridge
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    eligible_train = [
        item for item in train_checks
        if item["partition"] == "train" and item["common_eligible"] is True
    ]
    if eligible_train and all("interval_start_utc" in item for item in eligible_train):
        eligible_train = sorted(eligible_train, key=lambda item: item["interval_start_utc"])

    _require(
        len(eligible_train) >= 2,
        f"Need at least 2 common-eligible training rows to fit models; found {len(eligible_train)}.",
        "insufficient_training_rows",
    )

    x_train_17 = np.array(
        [feature_vector_tuple(item["feature_values"], FEATURE_NAMES) for item in eligible_train],
        dtype=np.float64,
    )
    x_train_15 = np.array(
        [feature_vector_tuple(item["feature_values"], NO_ANNUAL_FEATURE_NAMES) for item in eligible_train],
        dtype=np.float64,
    )
    x_train_18 = np.array(
        [feature_vector_tuple(item["feature_values"], CLOSER_LAG_FEATURE_NAMES) for item in eligible_train],
        dtype=np.float64,
    )
    y_train = np.array(
        [float(item["target_demand_mw"]) for item in eligible_train],
        dtype=np.float64,
    )
    d_lag168_train = np.array(
        [float(item["feature_values"]["demand_lag_168h_mw"]) for item in eligible_train],
        dtype=np.float64,
    )
    y_delta_train = y_train - d_lag168_train

    # 1. 17-feature OLS reference (ADR-0004 / ADR-0058)
    scaler_17 = StandardScaler()
    x_17_scaled = scaler_17.fit_transform(x_train_17)
    ols_model = LinearRegression(fit_intercept=True)
    ols_model.fit(x_17_scaled, y_train)

    # 2. 15-feature Ridge & HuberRegressor on raw demand (ADR-0060)
    selected_ridge_alpha, ridge_cv_meta = _select_alpha_timeseries_cv(
        x_train_15,
        y_train,
        RIDGE_ALPHA_CANDIDATES,
        RIDGE_DEFAULT_ALPHA,
        lambda alpha_val: Ridge(alpha=alpha_val, fit_intercept=True, solver="svd"),
    )
    scaler_15 = StandardScaler()
    x_15_scaled = scaler_15.fit_transform(x_train_15)

    ridge_model = Ridge(alpha=float(selected_ridge_alpha), fit_intercept=True, solver="svd")
    ridge_model.fit(x_15_scaled, y_train)

    huber_model = HuberRegressor(
        epsilon=float(HUBER_EPSILON),
        alpha=float(HUBER_ALPHA),
        max_iter=HUBER_MAX_ITER,
        tol=float(HUBER_TOL),
        fit_intercept=True,
    )
    huber_model.fit(x_15_scaled, y_train)
    _require(
        math.isfinite(float(huber_model.scale_)),
        "HuberRegressor produced a non-finite scale parameter.",
        "non_finite_model_param",
    )

    # 3. 18-feature closer-lag QuantileRegressor & HistGradientBoostingRegressor on weekly delta Dt - D(t-168h) (ADR-0061)
    selected_q_alpha, quantile_cv_meta = _select_alpha_timeseries_cv(
        x_train_18,
        y_delta_train,
        QUANTILE_ALPHA_CANDIDATES,
        QUANTILE_DEFAULT_ALPHA,
        lambda alpha_val: QuantileRegressor(
            quantile=float(QUANTILE_Q), alpha=alpha_val, fit_intercept=True, solver="highs",
        ),
    )
    scaler_18 = StandardScaler()
    x_18_scaled = scaler_18.fit_transform(x_train_18)

    quantile_model = QuantileRegressor(
        quantile=float(QUANTILE_Q),
        alpha=float(selected_q_alpha),
        fit_intercept=True,
        solver="highs",
    )
    quantile_model.fit(x_18_scaled, y_delta_train)
    quantile_delta_params = _backtransform_linear_params(scaler_18, quantile_model, CLOSER_LAG_FEATURE_NAMES)
    quantile_implied_raw_coefs = dict(quantile_delta_params["original_unit_coefficients"])
    quantile_implied_raw_coefs["demand_lag_168h_mw"] = _dec_str(
        float(Decimal(quantile_implied_raw_coefs["demand_lag_168h_mw"]) + Decimal("1")),
        places=10,
    )

    eff_min_leaf = max(1, min(HIST_GBR_MIN_SAMPLES_LEAF, len(eligible_train) // 3))
    with threadpool_limits(limits=1):
        gbr_model = HistGradientBoostingRegressor(
            loss="absolute_error",
            learning_rate=float(HIST_GBR_LEARNING_RATE),
            max_iter=HIST_GBR_MAX_ITER,
            max_depth=HIST_GBR_MAX_DEPTH,
            min_samples_leaf=eff_min_leaf,
            l2_regularization=float(HIST_GBR_L2_REG),
            random_state=HIST_GBR_RANDOM_STATE,
        )
        gbr_model.fit(x_18_scaled, y_delta_train)
        perm = permutation_importance(
            gbr_model,
            x_18_scaled,
            y_delta_train,
            scoring="neg_mean_absolute_error",
            n_repeats=HIST_GBR_PERM_REPEATS,
            random_state=HIST_GBR_RANDOM_STATE,
            n_jobs=1,
        )

    preprocessing_json = {
        "schema_version": "gridforecast-multi-scaler-v3",
        "fit_partition": "train",
        "fit_row_count": len(eligible_train),
        "scalers": {
            "features_17": _scaler_json(scaler_17, FEATURE_NAMES, len(eligible_train)),
            "features_15_no_annual": _scaler_json(scaler_15, NO_ANNUAL_FEATURE_NAMES, len(eligible_train)),
            "features_18_closer_lags": _scaler_json(scaler_18, CLOSER_LAG_FEATURE_NAMES, len(eligible_train)),
        },
        "ridge_cv": ridge_cv_meta,
        "quantile_cv": quantile_cv_meta,
    }
    coefficients_json = {
        "schema_version": "gridforecast-comparators-v3",
        "fit_partition": "train",
        "fit_row_count": len(eligible_train),
        "omitted_annual_features": list(OMITTED_ANNUAL_FEATURES),
        "models": {
            "ols_lagged": {
                "estimator": "LinearRegression(fit_intercept=True)",
                "target": "raw_demand_mw",
                **_backtransform_linear_params(scaler_17, ols_model, FEATURE_NAMES),
            },
            "ridge_lagged": {
                "estimator": "Ridge(fit_intercept=True, solver='svd')",
                "target": "raw_demand_mw",
                "selected_alpha": selected_ridge_alpha,
                **_backtransform_linear_params(scaler_15, ridge_model, NO_ANNUAL_FEATURE_NAMES),
            },
            "huber_lagged": {
                "estimator": "HuberRegressor(fit_intercept=True)",
                "target": "raw_demand_mw",
                "epsilon": HUBER_EPSILON,
                "alpha": HUBER_ALPHA,
                "scale_sigma": _dec_str(float(huber_model.scale_), places=10),
                "n_iter": int(huber_model.n_iter_),
                **_backtransform_linear_params(scaler_15, huber_model, NO_ANNUAL_FEATURE_NAMES),
            },
            "quantile_delta_lagged": {
                "estimator": "QuantileRegressor(quantile=0.5, fit_intercept=True, solver='highs')",
                "target": "delta_demand_168h_mw",
                "quantile": QUANTILE_Q,
                "selected_alpha": selected_q_alpha,
                **quantile_delta_params,
                "delta_original_unit_coefficients": dict(quantile_delta_params["original_unit_coefficients"]),
                "original_unit_coefficients": quantile_implied_raw_coefs,
            },
            "hist_gbr_delta_lagged": {
                "estimator": "HistGradientBoostingRegressor(loss='absolute_error')",
                "target": "delta_demand_168h_mw",
                "feature_names": list(CLOSER_LAG_FEATURE_NAMES),
                "learning_rate": HIST_GBR_LEARNING_RATE,
                "max_iter": HIST_GBR_MAX_ITER,
                "max_depth": HIST_GBR_MAX_DEPTH,
                "min_samples_leaf": eff_min_leaf,
                "l2_regularization": HIST_GBR_L2_REG,
                "random_state": HIST_GBR_RANDOM_STATE,
                "n_iter": int(gbr_model.n_iter_),
                "permutation_importance_mean_mae_mw": {
                    name: _dec_str(float(perm.importances_mean[idx]), places=6)
                    for idx, name in enumerate(CLOSER_LAG_FEATURE_NAMES)
                },
                "permutation_importance_std_mae_mw": {
                    name: _dec_str(float(perm.importances_std[idx]), places=6)
                    for idx, name in enumerate(CLOSER_LAG_FEATURE_NAMES)
                },
            },
        },
    }
    configuration_identity(preprocessing_json)
    configuration_identity(coefficients_json)
    fitted = {
        "ols_lagged": (scaler_17, ols_model, FEATURE_NAMES, "raw"),
        "ridge_lagged": (scaler_15, ridge_model, NO_ANNUAL_FEATURE_NAMES, "raw"),
        "huber_lagged": (scaler_15, huber_model, NO_ANNUAL_FEATURE_NAMES, "raw"),
        "quantile_delta_lagged": (scaler_18, quantile_model, CLOSER_LAG_FEATURE_NAMES, "delta_168h"),
        "hist_gbr_delta_lagged": (scaler_18, gbr_model, CLOSER_LAG_FEATURE_NAMES, "delta_168h"),
    }
    return fitted, preprocessing_json, coefficients_json


def summarize_hourly_predictions(pairs):
    """Compute hourly MAE, signed bias (predicted - actual), and WAPE (None on zero denominator)."""
    count = len(pairs)
    if count == 0:
        return {
            "count": 0,
            "mae_mw": None,
            "bias_mw": None,
            "wape_percent": None,
            "sum_abs_actual_mw": 0,
            "metric_reason": "no_eligible_rows",
            "wape_reason": "no_eligible_rows",
        }

    sum_err = 0.0
    sum_abs_err = 0.0
    sum_abs_actual = 0
    for actual_mw, pred_mw in pairs:
        err = float(pred_mw) - float(actual_mw)
        sum_err += err
        sum_abs_err += abs(err)
        sum_abs_actual += abs(int(actual_mw))

    mae = sum_abs_err / float(count)
    bias = sum_err / float(count)
    if sum_abs_actual == 0:
        wape = None
        wape_reason = "zero_actual_denominator"
    else:
        wape = _dec_str((100.0 * sum_abs_err) / float(sum_abs_actual), places=6)
        wape_reason = ""

    return {
        "count": count,
        "mae_mw": _dec_str(mae, places=6),
        "bias_mw": _dec_str(bias, places=6),
        "wape_percent": wape,
        "sum_abs_actual_mw": sum_abs_actual,
        "metric_reason": "",
        "wape_reason": wape_reason,
    }


def expected_local_day_utc_hours(local_date, authority):
    """Return exact expected UTC interval starts for one operating local calendar day (23/24/25h)."""
    tz = authority.operating_timezone
    next_date = local_date + timedelta(days=1)
    start_utc = datetime(local_date.year, local_date.month, local_date.day, 0, 0, tzinfo=tz).astimezone(UTC)
    end_utc = datetime(next_date.year, next_date.month, next_date.day, 0, 0, tzinfo=tz).astimezone(UTC)
    total_hours = int((end_utc - start_utc).total_seconds() // 3600)
    return [start_utc + timedelta(hours=h) for h in range(total_hours)]


def evaluate_complete_local_day_peaks(
    partition_checks_by_utc,
    pred_maps_by_utc,
    authority,
    *,
    partition_start_utc,
    partition_end_utc,
    comparators,
):
    """Evaluate complete-local-day peak magnitude, at-peak, and earliest-tie UTC timing errors."""
    local_dates = sorted({item["local_date"] for item in partition_checks_by_utc.values()})
    exclusion_counts = Counter()
    per_comp_totals = {comp: [0.0, 0.0, 0.0] for comp in comparators}
    eligible_days = 0

    for local_date in local_dates:
        expected_hours = expected_local_day_utc_hours(local_date, authority)
        if any(hr < partition_start_utc for hr in expected_hours):
            exclusion_counts["incomplete_local_day_leading_boundary"] += 1
            continue
        if any(hr >= partition_end_utc for hr in expected_hours):
            exclusion_counts["incomplete_local_day_trailing_boundary"] += 1
            continue
        if any(
            (hr not in partition_checks_by_utc)
            or (not partition_checks_by_utc[hr]["common_eligible"])
            or any(hr not in pred_maps_by_utc[comp] for comp in comparators)
            for hr in expected_hours
        ):
            exclusion_counts["incomplete_local_day_ineligible_hours"] += 1
            continue

        eligible_days += 1
        actual_by_hr = {hr: int(partition_checks_by_utc[hr]["target_demand_mw"]) for hr in expected_hours}
        max_actual = max(actual_by_hr.values())
        t_actual_peak = next(hr for hr in expected_hours if actual_by_hr[hr] == max_actual)

        for comp in comparators:
            pred_map = pred_maps_by_utc[comp]
            max_pred = max(pred_map[hr] for hr in expected_hours)
            t_pred_peak = next(hr for hr in expected_hours if pred_map[hr] == max_pred)
            mag_err = abs(float(max_pred) - float(max_actual))
            at_actual_err = abs(float(pred_map[t_actual_peak]) - float(max_actual))
            timing_err = abs((t_pred_peak - t_actual_peak).total_seconds()) / 3600.0
            per_comp_totals[comp][0] += mag_err
            per_comp_totals[comp][1] += at_actual_err
            per_comp_totals[comp][2] += timing_err

    metrics_by_comp = {}
    for comp in comparators:
        if eligible_days == 0:
            metrics_by_comp[comp] = {
                "eligible_days": 0,
                "mean_peak_magnitude_error_mw": None,
                "mean_error_at_actual_peak_mw": None,
                "mean_peak_timing_error_hours": None,
                "metric_reason": "no_complete_local_days",
            }
        else:
            mag_sum, at_sum, tim_sum = per_comp_totals[comp]
            metrics_by_comp[comp] = {
                "eligible_days": eligible_days,
                "mean_peak_magnitude_error_mw": _dec_str(mag_sum / float(eligible_days), places=6),
                "mean_error_at_actual_peak_mw": _dec_str(at_sum / float(eligible_days), places=6),
                "mean_peak_timing_error_hours": _dec_str(tim_sum / float(eligible_days), places=6),
                "metric_reason": "",
            }

    return {
        "expected_local_days": len(local_dates),
        "eligible_days": eligible_days,
        "excluded_days": len(local_dates) - eligible_days,
        "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
        "comparators": metrics_by_comp,
    }


def _load_archived_df_for_comparison(authority, start_utc, end_utc):
    """Load currently archived DF strictly for post-fit 3-way evaluation (never a model input)."""
    df_series = SeriesDefinition.objects.filter(
        authority=authority,
        family=SeriesDefinition.Family.PUBLISHED_FORECAST,
        product="DF",
        counterparty_code="",
        units="MW",
    ).first()
    if df_series is None:
        return {}, hashlib.sha256(b"gridforecast-modeling-df-empty-v1\n").hexdigest(), {
            "df_series_id": None,
            "df_observations": {"count": 0, "max_id": 0},
            "df_decisions": {"count": 0, "max_id": 0},
            "df_issues": {"count": 0, "max_id": 0},
        }

    hours = dict(
        AuthorityHour.objects.filter(
            authority=authority,
            interval_start_utc__gte=start_utc,
            interval_start_utc__lt=end_utc,
        ).values_list("pk", "interval_start_utc")
    )
    cands = defaultdict(dict)
    cand_cnt = 0
    cand_max = 0
    c_qs = (
        PublishedForecastObservation.objects.filter(
            series=df_series,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("id")
        .values_list(
            "id", "authority_hour_id", "source_record_id", "source_value_field",
            "value_mw", "source_record__import_run_id", "source_record__import_run__status",
            "source_record__raw_payload",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for cand_id, hr_id, rec_id, field, val_mw, imp_id, imp_status, raw_payload in c_qs:
        cand_cnt += 1
        if cand_id > cand_max:
            cand_max = cand_id
        try:
            _require(
                isinstance(raw_payload, dict)
                and isinstance(field, str) and field in raw_payload
                and val_mw == parse_whole_mw(raw_payload[field]),
                "Archived DF candidate disagrees with raw source.",
                "invalid_df_evidence",
            )
        except MWValueError as error:
            raise ModelingError("invalid_df_evidence", "Archived DF raw source is invalid.") from error
        cands[hr_id][cand_id] = (rec_id, imp_status, val_mw)

    issues = defaultdict(list)
    iss_cnt = 0
    iss_max = 0
    i_qs = (
        QualityIssue.objects.filter(
            series=df_series,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("id")
        .values_list("id", "authority_hour_id", "source_record_id", "code")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for q_id, hr_id, rec_id, code in i_qs:
        iss_cnt += 1
        if q_id > iss_max:
            iss_max = q_id
        issues[hr_id].append((q_id, rec_id, code))

    decisions = {}
    dec_cnt = 0
    dec_max = 0
    d_qs = (
        SelectionDecision.objects.filter(
            series=df_series,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("authority_hour_id", "sequence")
        .values_list("id", "authority_hour_id", "outcome", "forecast_candidate_id", "reviewed_evidence")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for dec_id, hr_id, outcome, cand_id, rev_ev in d_qs:
        dec_cnt += 1
        if dec_id > dec_max:
            dec_max = dec_id
        _require(_valid_evidence_snapshot(rev_ev), "Malformed archived DF SelectionDecision.", "invalid_df_evidence")
        decisions[hr_id] = (dec_id, outcome, cand_id, rev_ev)

    df_by_utc = {}
    df_hasher = hashlib.sha256(b"gridforecast-modeling-archived-df-v1\n")
    for hr_id, iv in sorted(hours.items(), key=lambda pair: pair[1]):
        utc_dt = iv.astimezone(UTC)
        dec = decisions.get(hr_id)
        hr_cands = cands.get(hr_id, {})
        hr_issues = issues.get(hr_id, [])
        if dec is None:
            _hash_canonical(df_hasher, [_iso_z(utc_dt), None])
            continue
        dec_id, outcome, chosen_id, rev_ev = dec
        current_ev = {
            "candidate_ids": sorted(hr_cands),
            "quality_issue_ids": sorted(q[0] for q in hr_issues),
        }
        if (
            rev_ev != current_ev
            or outcome != SelectionDecision.Outcome.SELECTED
            or chosen_id not in hr_cands
        ):
            _hash_canonical(df_hasher, [_iso_z(utc_dt), dec_id, "ineligible"])
            continue
        rec_id, imp_status, val_mw = hr_cands[chosen_id]
        issue_blocked = any(
            code == QualityIssue.Code.CONFLICT
            or (q_rec_id is None and code != QualityIssue.Code.MISSING)
            or (q_rec_id == rec_id and code != QualityIssue.Code.MISSING)
            for _, q_rec_id, code in hr_issues
        )
        if imp_status != ImportRun.Status.SUCCEEDED or issue_blocked:
            _hash_canonical(df_hasher, [_iso_z(utc_dt), dec_id, "blocked"])
            continue
        df_by_utc[utc_dt] = val_mw
        _hash_canonical(df_hasher, [_iso_z(utc_dt), dec_id, chosen_id, val_mw])

    watermarks = {
        "df_series_id": df_series.pk,
        "df_observations": {"count": cand_cnt, "max_id": cand_max},
        "df_decisions": {"count": dec_cnt, "max_id": dec_max},
        "df_issues": {"count": iss_cnt, "max_id": iss_max},
    }
    return df_by_utc, df_hasher.hexdigest(), watermarks


def _evaluate_monthly_conditional_gates(checks):
    """Evaluate ADR-0009 >=90% monthly conditional regression sample coverage per UTC month."""
    by_month = defaultdict(lambda: {"expected": 0, "common_eligible": 0, "pre_boundary_eligible": 0})
    for item in checks:
        utc_dt = item["interval_start_utc"]
        mkey = f"{utc_dt.year:04d}-{utc_dt.month:02d}"
        by_month[mkey]["expected"] += 1
        if item["common_eligible"]:
            by_month[mkey]["common_eligible"] += 1
        if item["target_demand_present"] and item["ols_feature_eligible"]:
            by_month[mkey]["pre_boundary_eligible"] += 1

    gates = []
    failed_months = []
    for mkey in sorted(by_month):
        row = by_month[mkey]
        exp = row["expected"]
        obs = row["common_eligible"]
        passed = (obs * 100) >= (ADR0009_CONDITIONAL_MONTHLY_THRESHOLD_PCT * exp) if exp > 0 else False
        pct = _dec_str((100.0 * obs) / float(exp), places=2) if exp > 0 else None
        if not passed:
            failed_months.append(mkey)
        gates.append({
            "month": mkey,
            "expected": exp,
            "common_eligible": obs,
            "pre_boundary_eligible": row["pre_boundary_eligible"],
            "coverage_percent": pct,
            "threshold_pct": ADR0009_CONDITIONAL_MONTHLY_THRESHOLD_PCT,
            "passed": passed,
        })
    return {
        "threshold_pct": ADR0009_CONDITIONAL_MONTHLY_THRESHOLD_PCT,
        "all_passed": len(failed_months) == 0,
        "failed_months": failed_months,
        "months": gates,
    }


def _partition_window_bounds(partition, start_utc, end_utc, validation_start, holdout_start):
    if partition == "train":
        return start_utc, min(end_utc, validation_start)
    if partition == "validation":
        return max(start_utc, validation_start), min(end_utc, holdout_start)
    return max(start_utc, holdout_start), end_utc


def _verify_stored_rows_hashes(run):
    """Recompute availability_checks_sha256 and predictions_sha256 from stored SQLite rows."""
    ac_hasher = hashlib.sha256(b"gridforecast-modeling-availability-rows-v2\n")
    ac_rows = (
        AvailabilityCheck.objects.filter(run=run)
        .order_by("interval_start_utc")
        .values_list(
            "authority_hour_id", "interval_start_utc", "partition", "local_date",
            "local_hour", "local_fold", "origin_utc", "structural_eligible",
            "target_demand_present", "baseline_eligible", "ols_feature_eligible",
            "demand_quality_eligible", "common_eligible", "rejection_reasons",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    ac_count = 0
    for (
        hr_id, iv, part, ldate, lhour, lfold, origin, s_el, t_el, b_el, o_el, dq_el, c_el, reasons,
    ) in ac_rows:
        ac_count += 1
        _hash_canonical(ac_hasher, [
            hr_id, _iso_z(iv), part, ldate.isoformat(), lhour, lfold, _iso_z(origin),
            s_el, t_el, b_el, o_el, dq_el, c_el, reasons,
        ])

    pred_hasher = hashlib.sha256(b"gridforecast-modeling-prediction-rows-v1\n")
    p_rows = (
        Prediction.objects.filter(run=run)
        .order_by("interval_start_utc", "comparator")
        .values_list(
            "authority_hour_id", "comparator", "interval_start_utc", "partition",
            "local_date", "actual_mw", "predicted_mw",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    p_count = 0
    for hr_id, comp, iv, part, ldate, act_mw, pred_mw in p_rows:
        p_count += 1
        _hash_canonical(pred_hasher, [
            hr_id, comp, _iso_z(iv), part, ldate.isoformat(), act_mw, _dec_str(pred_mw, places=6),
        ])

    return ac_count, ac_hasher.hexdigest(), p_count, pred_hasher.hexdigest()


def _build_or_reuse_single_authority(
    authority_code,
    *,
    target_start,
    target_end,
    fit_cutoff_utc,
    validation_start,
    holdout_start,
    enforce_full_year,
    verify_study_runs,
    proxy_version_prefix=None,
    required_parsers=None,
):
    try:
        prep = prepare_authority_availability_and_features(
            authority_code,
            target_start=target_start,
            target_end=target_end,
            fit_cutoff_utc=fit_cutoff_utc,
            validation_start=validation_start,
            holdout_start=holdout_start,
            enforce_full_year=enforce_full_year,
            verify_study_runs=verify_study_runs,
            proxy_version_prefix=proxy_version_prefix,
            required_parsers=required_parsers,
        )
    except AvailabilityError as error:
        raise ModelingError(error.code, str(error)) from error

    authority = prep["authority"]
    weather_run = prep["weather_proxy_run"]
    checks = prep["checks"]

    df_by_utc, df_sha256, df_watermarks = _load_archived_df_for_comparison(authority, target_start, target_end)

    config = study_modeling_configuration(
        authority_code,
        target_start=target_start,
        target_end=target_end,
        fit_cutoff_utc=fit_cutoff_utc,
        validation_start=validation_start,
        holdout_start=holdout_start,
        enforce_full_year=enforce_full_year,
    )
    _, config_sha256 = configuration_identity(config)

    input_evidence = {
        **prep["input_evidence"],
        "archived_df_sha256": df_sha256,
        "df_watermarks": df_watermarks,
    }
    _, input_sha256 = configuration_identity(input_evidence)

    existing = ModelRun.objects.filter(
        configuration_sha256=config_sha256,
        input_sha256=input_sha256,
    ).first()
    if existing is not None:
        existing.full_clean()
        ac_cnt, ac_sha, p_cnt, p_sha = _verify_stored_rows_hashes(existing)
        _require(
            existing.authority_id == authority.pk
            and existing.weather_proxy_run_id == weather_run.pk
            and existing.configuration == config
            and existing.input_evidence == input_evidence
            and ac_cnt == len(checks)
            and ac_sha == existing.results.get("availability_checks_sha256")
            and p_cnt == existing.results.get("prediction_row_count")
            and p_sha == existing.results.get("predictions_sha256"),
            f"Existing ModelRun for {authority_code} disagrees with live evidence or hashed rows.",
            "corrupt_run",
        )
        return {
            "authority": authority_code,
            "run_id": existing.pk,
            "reused": True,
            "configuration_sha256": existing.configuration_sha256,
            "input_sha256": existing.input_sha256,
            "result_sha256": existing.result_sha256,
            "availability_check_count": ac_cnt,
            "prediction_count": p_cnt,
        }

    # Fit StandardScaler + all 5 parametric comparators on retained training rows.
    import numpy as np
    from threadpoolctl import threadpool_limits

    fitted_models, preprocessing_json, coefficients_json = fit_authority_models(checks)
    preprocessing_json = {
        **preprocessing_json,
        "demand_quality_policy": CAUSAL_DEMAND_QUALITY_POLICY,
        "demand_quality_fence": prep["demand_quality_summary"]["train_tukey_fence"],
    }

    # In-sample training fit diagnostics (not stored in out-of-sample Prediction table).
    train_eligible = [c for c in checks if c["partition"] == "train" and c["common_eligible"]]
    train_pairs_by_comp = {
        "seasonal_naive_168h": [(c["target_demand_mw"], float(c["demand_lag_168h_mw"])) for c in train_eligible],
    }
    with threadpool_limits(limits=1):
        for comp, (comp_scaler, comp_model, comp_features, target_mode) in fitted_models.items():
            x_tr = np.array(
                [feature_vector_tuple(c["feature_values"], comp_features) for c in train_eligible],
                dtype=np.float64,
            )
            raw_tr_preds = comp_model.predict(comp_scaler.transform(x_tr))
            if target_mode == "delta_168h":
                y_tr_preds = [
                    float(c["feature_values"]["demand_lag_168h_mw"]) + float(pred)
                    for c, pred in zip(train_eligible, raw_tr_preds)
                ]
            else:
                y_tr_preds = [float(pred) for pred in raw_tr_preds]
            train_pairs_by_comp[comp] = [
                (c["target_demand_mw"], pred_val) for c, pred_val in zip(train_eligible, y_tr_preds)
            ]

    # Score out-of-sample validation & holdout predictions on identical common_eligible rows.
    eval_checks = [c for c in checks if c["partition"] in ("validation", "holdout") and c["common_eligible"]]
    eval_preds_by_comp = {}
    if eval_checks:
        with threadpool_limits(limits=1):
            for comp, (comp_scaler, comp_model, comp_features, target_mode) in fitted_models.items():
                x_ev = np.array(
                    [feature_vector_tuple(c["feature_values"], comp_features) for c in eval_checks],
                    dtype=np.float64,
                )
                raw_preds = comp_model.predict(comp_scaler.transform(x_ev))
                resolved = []
                for c, val in zip(eval_checks, raw_preds):
                    pred_f = (
                        float(c["feature_values"]["demand_lag_168h_mw"]) + float(val)
                        if target_mode == "delta_168h"
                        else float(val)
                    )
                    _require(
                        math.isfinite(pred_f),
                        f"Non-finite {comp} prediction for {authority_code}.",
                        "non_finite_prediction",
                    )
                    resolved.append(pred_f)
                eval_preds_by_comp[comp] = resolved
    else:
        for comp in PARAMETRIC_COMPARATORS:
            eval_preds_by_comp[comp] = []

    eval_pred_maps = {
        part: {comp: {} for comp in MODEL_COMPARATORS}
        for part in ("validation", "holdout")
    }
    eval_checks_by_part = {"validation": {}, "holdout": {}}
    prediction_specs = []

    for c in checks:
        if c["partition"] in ("validation", "holdout"):
            eval_checks_by_part[c["partition"]][c["interval_start_utc"]] = c

    for idx, c in enumerate(eval_checks):
        part = c["partition"]
        utc_dt = c["interval_start_utc"]
        act = int(c["target_demand_mw"])
        row_preds = {
            comp: eval_preds_by_comp[comp][idx] for comp in PARAMETRIC_COMPARATORS
        }
        row_preds["seasonal_naive_168h"] = float(c["demand_lag_168h_mw"])

        for comp in MODEL_COMPARATORS:
            pred_f = row_preds[comp]
            eval_pred_maps[part][comp][utc_dt] = pred_f
            err_f = pred_f - float(act)
            prediction_specs.append({
                "authority_hour_id": c["authority_hour_id"],
                "comparator": comp,
                "interval_start_utc": utc_dt,
                "partition": part,
                "local_date": c["local_date"],
                "actual_mw": act,
                "predicted_mw": pred_f,
                "error_mw": err_f,
                "absolute_error_mw": abs(err_f),
            })

    # Build hourly + complete-local-day peak summaries and 7-way archived DF intersections.
    partition_summaries = {}
    seven_way_comparators = (*MODEL_COMPARATORS, "archived_df")
    for part in ("validation", "holdout"):
        p_start, p_end = _partition_window_bounds(part, target_start, target_end, validation_start, holdout_start)
        part_checks = eval_checks_by_part[part]
        part_eligible = [c for c in part_checks.values() if c["common_eligible"]]

        hourly_common = {
            comp: summarize_hourly_predictions([
                (c["target_demand_mw"], eval_pred_maps[part][comp][c["interval_start_utc"]])
                for c in part_eligible
            ])
            for comp in MODEL_COMPARATORS
        }
        peaks_common = evaluate_complete_local_day_peaks(
            part_checks,
            eval_pred_maps[part],
            authority,
            partition_start_utc=p_start,
            partition_end_utc=p_end,
            comparators=MODEL_COMPARATORS,
        )

        # Separately qualified 7-way intersection including currently archived DF.
        part_7way_checks = {}
        part_7way_preds = {comp: {} for comp in seven_way_comparators}
        dropped_for_missing_df = 0
        for utc_dt, c in part_checks.items():
            df_val = df_by_utc.get(utc_dt)
            if c["common_eligible"] and df_val is not None:
                part_7way_checks[utc_dt] = c
                for comp in MODEL_COMPARATORS:
                    part_7way_preds[comp][utc_dt] = eval_pred_maps[part][comp][utc_dt]
                part_7way_preds["archived_df"][utc_dt] = float(df_val)
            else:
                if c["common_eligible"]:
                    dropped_for_missing_df += 1
                part_7way_checks[utc_dt] = {**c, "common_eligible": False}

        hourly_7way = {
            comp: summarize_hourly_predictions([
                (part_7way_checks[utc_dt]["target_demand_mw"], part_7way_preds[comp][utc_dt])
                for utc_dt in sorted(part_7way_preds[comp])
            ])
            for comp in seven_way_comparators
        }
        peaks_7way = evaluate_complete_local_day_peaks(
            part_7way_checks,
            part_7way_preds,
            authority,
            partition_start_utc=p_start,
            partition_end_utc=p_end,
            comparators=seven_way_comparators,
        )

        # Explicit honest model-vs-baseline comparisons on identical common sample.
        naive_mae_str = hourly_common["seasonal_naive_168h"]["mae_mw"]
        vs_seasonal_naive = {}
        for comp in PARAMETRIC_COMPARATORS:
            comp_mae_str = hourly_common[comp]["mae_mw"]
            if comp_mae_str is not None and naive_mae_str is not None:
                comp_mae_dec = Decimal(comp_mae_str)
                naive_mae_dec = Decimal(naive_mae_str)
                beats = comp_mae_dec < naive_mae_dec
                diff_str = _dec_str(float(comp_mae_dec - naive_mae_dec), places=6)
            else:
                beats = None
                diff_str = None
            vs_seasonal_naive[comp] = {
                "beats_seasonal_naive_hourly_mae": beats,
                "minus_naive_mae_mw": diff_str,
            }

        available_maes = [
            (Decimal(hourly_common[comp]["mae_mw"]), comp)
            for comp in ("seasonal_naive_168h", *PARAMETRIC_COMPARATORS)
            if hourly_common[comp]["mae_mw"] is not None
        ]
        best_comparator = min(available_maes, key=lambda pair: pair[0])[1] if available_maes else None

        partition_summaries[part] = {
            "window": {"start_utc": _iso_z(p_start), "end_exclusive_utc": _iso_z(p_end)},
            "hourly_common_sample": hourly_common,
            "vs_seasonal_naive": vs_seasonal_naive,
            "best_comparator": best_comparator,
            "ols_beats_seasonal_naive_hourly_mae": vs_seasonal_naive["ols_lagged"]["beats_seasonal_naive_hourly_mae"],
            "ols_minus_naive_mae_mw": vs_seasonal_naive["ols_lagged"]["minus_naive_mae_mw"],
            "complete_local_day_peaks": peaks_common,
            "archived_df_intersection": {
                "dropped_common_hours_missing_df": dropped_for_missing_df,
                "hourly": hourly_7way,
                "complete_local_day_peaks": peaks_7way,
            },
        }

    # Unfiltered-evaluation sensitivity (Design C): score the same clean-trained models on all
    # raw structural+feature-eligible evaluation rows (zero extra Prediction rows or refits).
    unfiltered_sensitivity = {}
    for part in ("validation", "holdout"):
        raw_checks = [
            c for c in checks
            if c["partition"] == part
            and c["structural_eligible"]
            and c["target_demand_present"]
            and c["baseline_eligible"]
            and c["ols_feature_eligible"]
        ]
        clean_cnt = sum(1 for c in raw_checks if c["common_eligible"])
        raw_pairs_by_comp = {
            "seasonal_naive_168h": [
                (c["target_demand_mw"], float(c["demand_lag_168h_mw"])) for c in raw_checks
            ],
        }
        if raw_checks:
            with threadpool_limits(limits=1):
                for comp, (comp_scaler, comp_model, comp_features, target_mode) in fitted_models.items():
                    x_raw = np.array(
                        [feature_vector_tuple(c["feature_values"], comp_features) for c in raw_checks],
                        dtype=np.float64,
                    )
                    preds_raw = comp_model.predict(comp_scaler.transform(x_raw))
                    raw_pairs = []
                    for c, val in zip(raw_checks, preds_raw):
                        pred_f = (
                            float(c["feature_values"]["demand_lag_168h_mw"]) + float(val)
                            if target_mode == "delta_168h"
                            else float(val)
                        )
                        _require(
                            math.isfinite(pred_f),
                            f"Non-finite raw-sensitivity {comp} prediction for {authority_code}.",
                            "non_finite_prediction",
                        )
                        raw_pairs.append((c["target_demand_mw"], pred_f))
                    raw_pairs_by_comp[comp] = raw_pairs
        else:
            for comp in PARAMETRIC_COMPARATORS:
                raw_pairs_by_comp[comp] = []

        hourly_raw = {
            comp: summarize_hourly_predictions(raw_pairs_by_comp[comp])
            for comp in MODEL_COMPARATORS
        }
        raw_naive_mae = hourly_raw["seasonal_naive_168h"]["mae_mw"]
        raw_vs_naive = {}
        for comp in PARAMETRIC_COMPARATORS:
            c_mae = hourly_raw[comp]["mae_mw"]
            if c_mae is not None and raw_naive_mae is not None:
                beats = Decimal(c_mae) < Decimal(raw_naive_mae)
                diff_str = _dec_str(float(Decimal(c_mae) - Decimal(raw_naive_mae)), places=6)
            else:
                beats = None
                diff_str = None
            raw_vs_naive[comp] = {
                "beats_seasonal_naive_hourly_mae": beats,
                "minus_naive_mae_mw": diff_str,
            }
        raw_avail_maes = [
            (Decimal(hourly_raw[comp]["mae_mw"]), comp)
            for comp in ("seasonal_naive_168h", *PARAMETRIC_COMPARATORS)
            if hourly_raw[comp]["mae_mw"] is not None
        ]
        raw_best = min(raw_avail_maes, key=lambda pair: pair[0])[1] if raw_avail_maes else None
        unfiltered_sensitivity[part] = {
            "raw_count": len(raw_checks),
            "clean_count": clean_cnt,
            "excluded_demand_anomaly_count": len(raw_checks) - clean_cnt,
            "hourly_raw_sample": hourly_raw,
            "vs_seasonal_naive": raw_vs_naive,
            "best_comparator": raw_best,
        }

    # Compute deterministic row hashes before persistence.
    ac_hasher = hashlib.sha256(b"gridforecast-modeling-availability-rows-v2\n")
    for c in checks:
        _hash_canonical(ac_hasher, [
            c["authority_hour_id"], _iso_z(c["interval_start_utc"]), c["partition"],
            c["local_date"].isoformat(), c["local_hour"], c["local_fold"], _iso_z(c["origin_utc"]),
            c["structural_eligible"], c["target_demand_present"], c["baseline_eligible"],
            c["ols_feature_eligible"], c["demand_quality_eligible"], c["common_eligible"], c["rejection_reasons"],
        ])

    pred_hasher = hashlib.sha256(b"gridforecast-modeling-prediction-rows-v1\n")
    for spec in sorted(prediction_specs, key=lambda p: (p["interval_start_utc"], p["comparator"])):
        _hash_canonical(pred_hasher, [
            spec["authority_hour_id"], spec["comparator"], _iso_z(spec["interval_start_utc"]),
            spec["partition"], spec["local_date"].isoformat(), spec["actual_mw"],
            _dec_str(spec["predicted_mw"], places=6),
        ])

    conditional_gates = _evaluate_monthly_conditional_gates(checks)
    results_json = {
        "schema_version": MODEL_RESULT_SCHEMA,
        "authority": authority_code,
        "experiment_label": EXPERIMENT_LABEL,
        "display_label": EXPERIMENT_DISPLAY_LABEL,
        "availability_checks_sha256": ac_hasher.hexdigest(),
        "predictions_sha256": pred_hasher.hexdigest(),
        "availability_check_count": len(checks),
        "prediction_row_count": len(prediction_specs),
        "sample_loss_summary": prep["loss_summary"],
        "demand_quality_summary": prep["demand_quality_summary"],
        "adr0009_conditional_monthly_gates": conditional_gates,
        "training_fit": {
            "fit_cutoff_utc": _iso_z(fit_cutoff_utc),
            **{
                comp: summarize_hourly_predictions(train_pairs_by_comp[comp])
                for comp in MODEL_COMPARATORS
            },
        },
        "partitions": partition_summaries,
        "unfiltered_eval_sensitivity": unfiltered_sensitivity,
        "caveats": list(MODELING_CAVEATS),
    }
    _, result_sha256 = configuration_identity(results_json)

    with transaction.atomic():
        run = ModelRun(
            authority=authority,
            weather_proxy_run=weather_run,
            start_utc=target_start,
            end_utc=target_end,
            fit_cutoff_utc=fit_cutoff_utc,
            algorithm_version=STUDY_MODEL_ALGORITHM,
            experiment_label=EXPERIMENT_LABEL,
            configuration=config,
            configuration_sha256=config_sha256,
            input_evidence=input_evidence,
            input_sha256=input_sha256,
            preprocessing=preprocessing_json,
            coefficients=coefficients_json,
            results=results_json,
            result_sha256=result_sha256,
            created_at=timezone.now(),
        )
        run.full_clean()
        run.save()

        ac_objs = [
            AvailabilityCheck(
                run=run,
                authority_hour_id=c["authority_hour_id"],
                interval_start_utc=c["interval_start_utc"],
                partition=c["partition"],
                local_date=c["local_date"],
                local_hour=c["local_hour"],
                local_fold=c["local_fold"],
                origin_utc=c["origin_utc"],
                target_label_available_at_utc=c["target_label_available_at_utc"],
                latest_grid_available_at_utc=c["latest_grid_available_at_utc"],
                latest_weather_observed_at_utc=c["latest_weather_observed_at_utc"],
                latest_weather_available_at_utc=c["latest_weather_available_at_utc"],
                grid_delay_hours=c["grid_delay_hours"],
                weather_delay_hours=c["weather_delay_hours"],
                structural_eligible=c["structural_eligible"],
                target_demand_present=c["target_demand_present"],
                baseline_eligible=c["baseline_eligible"],
                ols_feature_eligible=c["ols_feature_eligible"],
                demand_quality_eligible=c["demand_quality_eligible"],
                common_eligible=c["common_eligible"],
                rejection_reasons=c["rejection_reasons"],
                constituent_summary=c["constituent_summary"],
            )
            for c in checks
        ]
        for batch in batched(ac_objs, STUDY_BATCH_SIZE):
            AvailabilityCheck.objects.bulk_create(batch, batch_size=STUDY_BATCH_SIZE)

        ac_id_by_hr = dict(
            AvailabilityCheck.objects.filter(run=run).values_list("authority_hour_id", "id")
        )
        pred_objs = [
            Prediction(
                run=run,
                availability_check_id=ac_id_by_hr[spec["authority_hour_id"]],
                authority_hour_id=spec["authority_hour_id"],
                comparator=spec["comparator"],
                interval_start_utc=spec["interval_start_utc"],
                partition=spec["partition"],
                local_date=spec["local_date"],
                actual_mw=spec["actual_mw"],
                predicted_mw=spec["predicted_mw"],
                error_mw=spec["error_mw"],
                absolute_error_mw=spec["absolute_error_mw"],
            )
            for spec in prediction_specs
        ]
        for batch in batched(pred_objs, STUDY_BATCH_SIZE):
            Prediction.objects.bulk_create(batch, batch_size=STUDY_BATCH_SIZE)

        # Verify no concurrent write mutated inputs while building.
        spine_start = target_start - timedelta(hours=191)
        station_pks = list(
            WeatherProxyMembership.objects.filter(definition_id=weather_run.definition_id).values_list("station_id", flat=True)
        )
        end_wm = compute_modeling_live_watermarks(prep["series"], station_pks, spine_start, target_end)
        _require(
            end_wm == prep["live_watermarks"],
            f"Modeling input tables changed while building {authority_code}; transaction rolled back.",
            "changed_during_build",
        )

    return {
        "authority": authority_code,
        "run_id": run.pk,
        "reused": False,
        "configuration_sha256": run.configuration_sha256,
        "input_sha256": run.input_sha256,
        "result_sha256": run.result_sha256,
        "availability_check_count": len(checks),
        "prediction_count": len(prediction_specs),
    }


def build_study_modeling(
    authorities=None,
    *,
    target_start=TARGET_START,
    target_end=TARGET_END,
    fit_cutoff_utc=FIT_CUTOFF_UTC,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
    enforce_full_year=True,
    verify_study_runs=True,
    proxy_version_prefix=None,
    required_parsers=None,
):
    """Build or verify exact reuse of Phase 4 modeling runs across selected authorities."""
    _require(
        not connection.in_atomic_block,
        "build_study_modeling() must not be called inside an active transaction.",
        "nested_transaction",
    )
    selected = _resolve_authorities(authorities)
    runs = {}
    for code in selected:
        runs[code] = _build_or_reuse_single_authority(
            code,
            target_start=target_start,
            target_end=target_end,
            fit_cutoff_utc=fit_cutoff_utc,
            validation_start=validation_start,
            holdout_start=holdout_start,
            enforce_full_year=enforce_full_year,
            verify_study_runs=verify_study_runs,
            proxy_version_prefix=proxy_version_prefix,
            required_parsers=required_parsers,
        )
    return {
        "algorithm_version": STUDY_MODEL_ALGORITHM,
        "experiment_label": EXPERIMENT_LABEL,
        "authorities": list(selected),
        "runs": runs,
    }


def _check_df_watermarks(authority, start_utc, end_utc):
    df_series = SeriesDefinition.objects.filter(
        authority=authority,
        family=SeriesDefinition.Family.PUBLISHED_FORECAST,
        product="DF",
        counterparty_code="",
        units="MW",
    ).first()
    if df_series is None:
        return {
            "df_series_id": None,
            "df_observations": {"count": 0, "max_id": 0},
            "df_decisions": {"count": 0, "max_id": 0},
            "df_issues": {"count": 0, "max_id": 0},
        }
    hr_filter = {
        "series": df_series,
        "authority_hour__interval_start_utc__gte": start_utc,
        "authority_hour__interval_start_utc__lt": end_utc,
    }

    def _agg(qs):
        res = qs.aggregate(count=Count("id"), max_id=Coalesce(Max("id"), 0))
        return {"count": int(res["count"]), "max_id": int(res["max_id"])}

    return {
        "df_series_id": df_series.pk,
        "df_observations": _agg(PublishedForecastObservation.objects.filter(**hr_filter)),
        "df_decisions": _agg(SelectionDecision.objects.filter(**hr_filter)),
        "df_issues": _agg(QualityIssue.objects.filter(**hr_filter)),
    }


def _verify_single_authority_current(
    authority_code,
    *,
    target_start,
    target_end,
    fit_cutoff_utc,
    validation_start,
    holdout_start,
    enforce_full_year,
    verify_live_inputs,
    verify_study_runs,
    proxy_version_prefix=None,
    required_parsers=None,
):
    if ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists():
        return None, "development_database"
    if verify_study_runs:
        parsers = tuple(STUDY_MODELING_REQUIRED_PARSERS if required_parsers is None else required_parsers)
        for parser in parsers:
            if not ImportRun.objects.filter(parser_name=parser, status=ImportRun.Status.SUCCEEDED).exists():
                return None, "missing_study_import"
        if ImportRun.objects.filter(parser_name__in=parsers).exclude(
            status=ImportRun.Status.SUCCEEDED
        ).exists():
            return None, "incomplete_or_failed_import"

    authority = Authority.objects.filter(code=authority_code).first()
    if authority is None:
        return None, "missing_authority"

    config = study_modeling_configuration(
        authority_code,
        target_start=target_start,
        target_end=target_end,
        fit_cutoff_utc=fit_cutoff_utc,
        validation_start=validation_start,
        holdout_start=holdout_start,
        enforce_full_year=enforce_full_year,
    )
    _, config_sha256 = configuration_identity(config)
    matching = list(
        ModelRun.objects.filter(authority=authority, configuration_sha256=config_sha256)
        .select_related("authority", "weather_proxy_run")
        .order_by("-created_at", "-pk")
    )
    if not matching:
        return None, "not_built"

    run = matching[0]
    try:
        run.full_clean()
    except Exception:
        return None, "corrupt_run"
    if run.configuration != config:
        return None, "corrupt_run"

    # Verify latest WeatherProxyRun identity matches the stored ModelRun.
    version = proxy_version_for_authority(authority_code, version_prefix=proxy_version_prefix)
    weather_qs = WeatherProxyRun.objects.filter(definition__authority=authority, definition__version=version)
    if not enforce_full_year:
        spine_start_check = target_start - timedelta(hours=191)
        weather_qs = weather_qs.filter(
            definition__start_utc__lte=spine_start_check,
            definition__end_utc__gte=target_end,
        )
    latest_weather = weather_qs.order_by("-created_at", "-pk").first()
    if latest_weather is None or latest_weather.pk != run.weather_proxy_run_id:
        return None, "stale_run"

    if verify_live_inputs:
        try:
            prep = prepare_authority_availability_and_features(
                authority_code,
                target_start=target_start,
                target_end=target_end,
                fit_cutoff_utc=fit_cutoff_utc,
                validation_start=validation_start,
                holdout_start=holdout_start,
                enforce_full_year=enforce_full_year,
                verify_study_runs=verify_study_runs,
                proxy_version_prefix=proxy_version_prefix,
                required_parsers=required_parsers,
            )
            df_by_utc, df_sha256, df_watermarks = _load_archived_df_for_comparison(authority, target_start, target_end)
        except (AvailabilityError, ModelingError) as error:
            return None, error.code

        expected_input_evidence = {
            **prep["input_evidence"],
            "archived_df_sha256": df_sha256,
            "df_watermarks": df_watermarks,
        }
        _, expected_input_sha256 = configuration_identity(expected_input_evidence)
        if run.input_sha256 != expected_input_sha256 or run.input_evidence != expected_input_evidence:
            return None, "stale_run"

        ac_cnt, ac_sha, p_cnt, p_sha = _verify_stored_rows_hashes(run)
        if (
            ac_cnt != len(prep["checks"])
            or ac_sha != run.results.get("availability_checks_sha256")
            or p_cnt != run.results.get("prediction_row_count")
            or p_sha != run.results.get("predictions_sha256")
        ):
            return None, "corrupt_run"
        return run, "verified"

    # Fast watermarked read path (zero writes, sub-second).
    from gridforecast.availability import MODELING_SERIES_SPECS
    series = {}
    for product, family, _, _ in MODELING_SERIES_SPECS:
        item = SeriesDefinition.objects.filter(
            authority=authority, product=product, family=family, counterparty_code="", units="MW",
        ).first()
        if item is None:
            return None, "missing_series"
        series[product] = item
    spine_start = target_start - timedelta(hours=191)
    station_pks = list(
        WeatherProxyMembership.objects.filter(definition_id=latest_weather.definition_id).values_list("station_id", flat=True)
    )
    live_wm = compute_modeling_live_watermarks(series, station_pks, spine_start, target_end)
    df_wm = _check_df_watermarks(authority, target_start, target_end)
    if (
        live_wm != run.input_evidence.get("live_watermarks")
        or df_wm != run.input_evidence.get("df_watermarks")
    ):
        return None, "stale_run"

    ac_cnt = AvailabilityCheck.objects.filter(run=run).count()
    p_cnt = Prediction.objects.filter(run=run).count()
    if (
        ac_cnt != run.results.get("availability_check_count")
        or p_cnt != run.results.get("prediction_row_count")
    ):
        return None, "corrupt_run"

    return run, "verified"


def current_study_modeling_runs(
    authorities=None,
    *,
    target_start=TARGET_START,
    target_end=TARGET_END,
    fit_cutoff_utc=FIT_CUTOFF_UTC,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
    enforce_full_year=True,
    verify_live_inputs=False,
    verify_study_runs=True,
    proxy_version_prefix=None,
    required_parsers=None,
):
    """Return {authority_code: (ModelRun_or_None, status_reason)} with zero DB writes."""
    selected = _resolve_authorities(authorities)
    return {
        code: _verify_single_authority_current(
            code,
            target_start=target_start,
            target_end=target_end,
            fit_cutoff_utc=fit_cutoff_utc,
            validation_start=validation_start,
            holdout_start=holdout_start,
            enforce_full_year=enforce_full_year,
            verify_live_inputs=verify_live_inputs,
            verify_study_runs=verify_study_runs,
            proxy_version_prefix=proxy_version_prefix,
            required_parsers=required_parsers,
        )
        for code in selected
    }


def _fmt2(dec_str):
    if dec_str is None:
        return "Unavailable"
    val = Decimal(dec_str).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(Decimal("0.00") if val == 0 else val, ",.2f")


COMPARATOR_DISPLAY_NAMES = {
    "ols_lagged": "OLS (17f)",
    "ridge_lagged": "Ridge (15f)",
    "huber_lagged": "Huber (15f)",
    "quantile_delta_lagged": "Quantile ΔD (18f)",
    "hist_gbr_delta_lagged": "HistGBR ΔD (18f)",
    "seasonal_naive_168h": "Seasonal-Naive (168h)",
}
LINEAR_PARAMETER_COMPARATORS = (*LINEAR_RAW_COMPARATORS, "quantile_delta_lagged")


def render_model_evaluation_markdown(runs_by_authority):
    """Render deterministic model evaluation Markdown from verified ModelRuns."""
    present_authorities = [code for code in AUTHORITIES if runs_by_authority.get(code) is not None]
    _require(bool(present_authorities), "Cannot render model evaluation Markdown without at least one ModelRun.", "not_built")
    sample_run = runs_by_authority[present_authorities[0]]
    is_frozen_2025 = (
        len(present_authorities) == len(AUTHORITIES)
        and sample_run.start_utc == TARGET_START
        and sample_run.end_utc == TARGET_END
        and sample_run.fit_cutoff_utc == FIT_CUTOFF_UTC
        and sample_run.configuration.get("enforce_full_year", True) is True
    )
    if is_frozen_2025:
        cutoff_label = "`2025-08-31T17:00:00Z` cutoff, `55`-hour training embargo"
        funnel_heading = "## 4. Sample Eligibility & Exclusion Funnel (26,280 Expected 2025 Target Hours)"
        sensitivity_subtitle = "Same August 31 clean-trained models scored on clean causal rows vs. all raw structural/feature-eligible evaluation rows."
        params_heading = "## 6. Frozen August 31 Model Parameters, Importances & Provenance"
    else:
        val_start_iso = sample_run.configuration["scope"]["validation_start_utc"]
        val_start_dt = datetime.fromisoformat(val_start_iso)
        embargo_hrs = int((val_start_dt - (sample_run.fit_cutoff_utc - timedelta(hours=GRID_DELAY_HOURS))).total_seconds() // 3600)
        cutoff_iso = _iso_z(sample_run.fit_cutoff_utc)
        cutoff_label = f"`{cutoff_iso}` cutoff, `{embargo_hrs}`-hour training embargo"
        total_expected = sum(
            runs_by_authority[code].results["availability_check_count"] for code in present_authorities
        )
        window_str = f"`{_iso_z(sample_run.start_utc)}` to `{_iso_z(sample_run.end_utc)}`"
        funnel_heading = f"## 4. Sample Eligibility & Exclusion Funnel ({total_expected:,} Expected Target Hours, {window_str})"
        sensitivity_subtitle = f"Same `{cutoff_iso}` clean-trained models scored on clean causal rows vs. all raw structural/feature-eligible evaluation rows."
        params_heading = f"## 6. Frozen `{cutoff_iso}` Model Parameters, Importances & Provenance"

    lines = [
        "# GridForecast Phase 4 Model Evaluation Report",
        "",
        f"> **{EXPERIMENT_DISPLAY_LABEL}** — Single-fit per-authority models ({cutoff_label}) with causal reported-demand anomaly filtering (`<= origin_utc - 49h` stale runs + training-only frozen Tukey `3*IQR` fence): 17-feature OLS, 15-feature Ridge & HuberRegressor on raw demand (`annual_sin`/`annual_cos` omitted), and 18-feature QuantileRegressor (`q=0.5`) & HistGradientBoostingRegressor (`loss='absolute_error'`) on weekly delta `Dt - D(t-168h)` using `D(t-96h)` and `WeatherProxy(t-72h)` vs. elapsed-168h seasonal-naive baseline (`ADRs 0004, 0009, 0010, 0011, 0019, 0058, 0060, 0061, 0065`).",
        "",
        "## 1. Headline Holdout & Validation Comparison (Identical Common-Sample Rows)",
        "",
        "| Authority | Partition | Common Hrs | OLS MAE | Ridge MAE | Huber MAE | Quantile ΔD MAE | HistGBR ΔD MAE | Naive MAE | Quantile − Naive | HistGBR − Naive | OLS WAPE | Ridge WAPE | Huber WAPE | Quantile ΔD WAPE | HistGBR ΔD WAPE | Naive WAPE | Lowest MAE |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        for part in ("validation", "holdout"):
            pdata = run.results["partitions"][part]
            hc = pdata["hourly_common_sample"]
            vs = pdata["vs_seasonal_naive"]
            best = pdata.get("best_comparator")
            outcome = COMPARATOR_DISPLAY_NAMES.get(best, "Tie / Unavailable")
            if best == "seasonal_naive_168h":
                outcome = "Seasonal-naive (168h) lowest MAE"
            lines.append(
                f"| `{code}` | `{part}` | {hc['ols_lagged']['count']:,} | "
                f"{_fmt2(hc['ols_lagged']['mae_mw'])} | {_fmt2(hc['ridge_lagged']['mae_mw'])} | "
                f"{_fmt2(hc['huber_lagged']['mae_mw'])} | {_fmt2(hc['quantile_delta_lagged']['mae_mw'])} | "
                f"{_fmt2(hc['hist_gbr_delta_lagged']['mae_mw'])} | {_fmt2(hc['seasonal_naive_168h']['mae_mw'])} | "
                f"{_fmt2(vs['quantile_delta_lagged']['minus_naive_mae_mw'])} | "
                f"{_fmt2(vs['hist_gbr_delta_lagged']['minus_naive_mae_mw'])} | "
                f"{_fmt2(hc['ols_lagged']['wape_percent'])} | {_fmt2(hc['ridge_lagged']['wape_percent'])} | "
                f"{_fmt2(hc['huber_lagged']['wape_percent'])} | {_fmt2(hc['quantile_delta_lagged']['wape_percent'])} | "
                f"{_fmt2(hc['hist_gbr_delta_lagged']['wape_percent'])} | {_fmt2(hc['seasonal_naive_168h']['wape_percent'])} | "
                f"{outcome} |"
            )

    lines.extend([
        "",
        "## 2. Complete-Local-Day Peak Metrics (Earliest-Tie UTC Rule)",
        "",
        "| Authority | Partition | Complete Days (Excl.) | OLS Peak Mag MAE | Ridge Peak Mag MAE | Huber Peak Mag MAE | Quantile ΔD Peak Mag MAE | HistGBR ΔD Peak Mag MAE | Naive Peak Mag MAE | OLS Timing (h) | Ridge Timing (h) | Huber Timing (h) | Quantile ΔD Timing (h) | HistGBR ΔD Timing (h) | Naive Timing (h) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        for part in ("validation", "holdout"):
            pk = run.results["partitions"][part]["complete_local_day_peaks"]
            c = pk["comparators"]
            lines.append(
                f"| `{code}` | `{part}` | {pk['eligible_days']} / {pk['expected_local_days']} ({pk['excluded_days']} excl.) | "
                f"{_fmt2(c['ols_lagged']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['ridge_lagged']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['huber_lagged']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['quantile_delta_lagged']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['hist_gbr_delta_lagged']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['seasonal_naive_168h']['mean_peak_magnitude_error_mw'])} | "
                f"{_fmt2(c['ols_lagged']['mean_peak_timing_error_hours'])} | "
                f"{_fmt2(c['ridge_lagged']['mean_peak_timing_error_hours'])} | "
                f"{_fmt2(c['huber_lagged']['mean_peak_timing_error_hours'])} | "
                f"{_fmt2(c['quantile_delta_lagged']['mean_peak_timing_error_hours'])} | "
                f"{_fmt2(c['hist_gbr_delta_lagged']['mean_peak_timing_error_hours'])} | "
                f"{_fmt2(c['seasonal_naive_168h']['mean_peak_timing_error_hours'])} |"
            )

    lines.extend([
        "",
        "## 3. Separately Qualified 7-Way Comparison Including Currently Archived EIA DF",
        "",
        "Archived EIA `DF` has unverified historical issue times and is strictly excluded from regression predictors.",
        "",
        "| Authority | Partition | 7-Way Hrs (Dropped Missing DF) | OLS MAE | Ridge MAE | Huber MAE | Quantile ΔD MAE | HistGBR ΔD MAE | Naive MAE | Archived DF MAE | Quantile ΔD WAPE | HistGBR ΔD WAPE | Naive WAPE | Archived DF WAPE |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        for part in ("validation", "holdout"):
            iw = run.results["partitions"][part]["archived_df_intersection"]
            h = iw["hourly"]
            lines.append(
                f"| `{code}` | `{part}` | {h['ols_lagged']['count']:,} ({iw['dropped_common_hours_missing_df']:,} dropped) | "
                f"{_fmt2(h['ols_lagged']['mae_mw'])} | {_fmt2(h['ridge_lagged']['mae_mw'])} | "
                f"{_fmt2(h['huber_lagged']['mae_mw'])} | {_fmt2(h['quantile_delta_lagged']['mae_mw'])} | "
                f"{_fmt2(h['hist_gbr_delta_lagged']['mae_mw'])} | {_fmt2(h['seasonal_naive_168h']['mae_mw'])} | "
                f"{_fmt2(h['archived_df']['mae_mw'])} | {_fmt2(h['quantile_delta_lagged']['wape_percent'])} | "
                f"{_fmt2(h['hist_gbr_delta_lagged']['wape_percent'])} | {_fmt2(h['seasonal_naive_168h']['wape_percent'])} | "
                f"{_fmt2(h['archived_df']['wape_percent'])} |"
            )

    lines.extend([
        "",
        funnel_heading,
        "",
        "| Authority | Partition | Expected Hrs | Structural Eligible | Common Eligible | Demand-Anomaly Excl. | Total Excluded | Primary Exclusion Counts |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        loss = run.results["sample_loss_summary"]["by_partition"]
        for part in ("train", "validation", "holdout"):
            row = loss[part]
            excl = row["expected"] - row["common_eligible"]
            dq_excl = row.get("demand_quality_excluded", 0)
            reasons_txt = ", ".join(f"`{k}`={v}" for k, v in row["reasons"].items()) or "None"
            lines.append(
                f"| `{code}` | `{part}` | {row['expected']:,} | {row['structural_eligible']:,} | "
                f"{row['common_eligible']:,} | {dq_excl:,} | {excl:,} | {reasons_txt} |"
            )

    lines.extend([
        "",
        "### Unfiltered-Evaluation Sensitivity (Clean Causal Eval vs. Raw Unfiltered Eval, ADR-0065)",
        "",
        sensitivity_subtitle,
        "",
        "| Authority | Partition | Clean n | Raw n | Anom Excl. | Clean Naive MAE | Raw Naive MAE | Clean Ridge MAE | Raw Ridge MAE | Clean Huber MAE | Raw Huber MAE | Clean Quantile ΔD | Raw Quantile ΔD | Clean HistGBR ΔD | Raw HistGBR ΔD | Clean Best | Raw Best |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        sens_map = run.results.get("unfiltered_eval_sensitivity", {})
        for part in ("validation", "holdout"):
            pdata = run.results["partitions"][part]
            sdata = sens_map.get(part)
            if not sdata:
                continue
            hc = pdata["hourly_common_sample"]
            hr = sdata["hourly_raw_sample"]
            lines.append(
                f"| `{code}` | `{part}` | {sdata['clean_count']:,} | {sdata['raw_count']:,} | {sdata['excluded_demand_anomaly_count']:,} | "
                f"{_fmt2(hc['seasonal_naive_168h']['mae_mw'])} | {_fmt2(hr['seasonal_naive_168h']['mae_mw'])} | "
                f"{_fmt2(hc['ridge_lagged']['mae_mw'])} | {_fmt2(hr['ridge_lagged']['mae_mw'])} | "
                f"{_fmt2(hc['huber_lagged']['mae_mw'])} | {_fmt2(hr['huber_lagged']['mae_mw'])} | "
                f"{_fmt2(hc['quantile_delta_lagged']['mae_mw'])} | {_fmt2(hr['quantile_delta_lagged']['mae_mw'])} | "
                f"{_fmt2(hc['hist_gbr_delta_lagged']['mae_mw'])} | {_fmt2(hr['hist_gbr_delta_lagged']['mae_mw'])} | "
                f"{COMPARATOR_DISPLAY_NAMES.get(pdata.get('best_comparator'), '—')} | "
                f"{COMPARATOR_DISPLAY_NAMES.get(sdata.get('best_comparator'), '—')} |"
            )

    lines.extend([
        "",
        "## 5. ADR-0009 Monthly Conditional Regression Sample Gate (>= 90% Monthly)",
        "",
        "| Month | SWPP Eligible / Exp | SWPP Status | MISO Eligible / Exp | MISO Status | ERCO Eligible / Exp | ERCO Status |",
        "|---|---|---|---|---|---|---|",
    ])
    months = [m["month"] for m in sample_run.results["adr0009_conditional_monthly_gates"]["months"]]
    by_auth_month = {
        code: {m["month"]: m for m in runs_by_authority[code].results["adr0009_conditional_monthly_gates"]["months"]}
        for code in AUTHORITIES if code in runs_by_authority
    }
    for mkey in months:
        cells = []
        for code in AUTHORITIES:
            m = by_auth_month.get(code, {}).get(mkey)
            if m is None:
                cells.extend(["—", "—"])
            else:
                status = f"{m['coverage_percent']}% ({'PASS' if m['passed'] else '**FAIL**'})"
                cells.extend([f"{m['common_eligible']} / {m['expected']}", status])
        lines.append(f"| `{mkey}` | " + " | ".join(cells) + " |")

    lines.extend([
        "",
        params_heading,
        "",
        "| Authority | Ridge Alpha (CV) | Huber Scale (sigma) | Quantile Alpha (CV) | HistGBR Trees | HistGBR Min Leaf |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is None:
            continue
        models_meta = run.coefficients["models"]
        ridge_meta = models_meta["ridge_lagged"]
        huber_meta = models_meta["huber_lagged"]
        quant_meta = models_meta["quantile_delta_lagged"]
        gbr_meta = models_meta["hist_gbr_delta_lagged"]
        lines.append(
            f"| `{code}` | `{ridge_meta['selected_alpha']}` (`{run.preprocessing['ridge_cv']['mode']}`) | "
            f"`{huber_meta['scale_sigma']}` | `{quant_meta['selected_alpha']}` (`{run.preprocessing['quantile_cv']['mode']}`) | "
            f"{gbr_meta['n_iter']} | {gbr_meta['min_samples_leaf']} |"
        )

    lines.extend([
        "",
        "### Linear Model Original-Unit Coefficients (Implied Raw-Dt Equivalent for `Quantile ΔD`)",
        "",
        "| Feature / Parameter | SWPP OLS (17f) | SWPP Ridge (15f) | SWPP Huber (15f) | SWPP Quantile ΔD (18f) | MISO OLS (17f) | MISO Ridge (15f) | MISO Huber (15f) | MISO Quantile ΔD (18f) | ERCO OLS (17f) | ERCO Ridge (15f) | ERCO Huber (15f) | ERCO Quantile ΔD (18f) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    intercept_cells = ["`(Intercept)`"]
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        for comp in LINEAR_PARAMETER_COMPARATORS:
            intercept_cells.append(
                run.coefficients["models"][comp]["original_unit_intercept"] if run is not None else "—"
            )
    lines.append("| " + " | ".join(intercept_cells) + " |")
    for feat in ALL_PARAMETER_FEATURES:
        feat_cells = [f"`{feat}`"]
        for code in AUTHORITIES:
            run = runs_by_authority.get(code)
            for comp in LINEAR_PARAMETER_COMPARATORS:
                if run is None:
                    feat_cells.append("—")
                else:
                    val = run.coefficients["models"][comp]["original_unit_coefficients"].get(feat)
                    feat_cells.append(val if val is not None else "— (omitted)")
        lines.append("| " + " | ".join(feat_cells) + " |")

    lines.extend([
        "",
        "### HistGBR ΔD (18f) Training Permutation Feature Importances (MAE MW)",
        "",
        "| Feature | SWPP Mean (MW) | SWPP Std (MW) | MISO Mean (MW) | MISO Std (MW) | ERCO Mean (MW) | ERCO Std (MW) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for feat in CLOSER_LAG_FEATURE_NAMES:
        imp_cells = [f"`{feat}`"]
        for code in AUTHORITIES:
            run = runs_by_authority.get(code)
            if run is None:
                imp_cells.extend(["—", "—"])
            else:
                gbr_meta = run.coefficients["models"]["hist_gbr_delta_lagged"]
                imp_cells.append(gbr_meta["permutation_importance_mean_mae_mw"].get(feat, "—"))
                imp_cells.append(gbr_meta["permutation_importance_std_mae_mw"].get(feat, "—"))
        lines.append("| " + " | ".join(imp_cells) + " |")

    lines.extend([
        "",
        "### ModelRun Identities",
        "",
        "| Authority | Run ID | Fit Cutoff (UTC) | `configuration_sha256` | `input_sha256` | `result_sha256` |",
        "|---|---:|---|---|---|---|",
    ])
    for code in AUTHORITIES:
        run = runs_by_authority.get(code)
        if run is not None:
            lines.append(
                f"| `{code}` | {run.pk} | `{_iso_z(run.fit_cutoff_utc)}` | "
                f"`{run.configuration_sha256[:16]}...` | `{run.input_sha256[:16]}...` | `{run.result_sha256[:16]}...` |"
            )

    lines.extend(["", "## 7. Honest Scope & Analytical Caveats", ""])
    for idx, cav in enumerate(MODELING_CAVEATS, 1):
        lines.append(f"{idx}. {cav}")
    lines.append("")
    return "\n".join(lines)
