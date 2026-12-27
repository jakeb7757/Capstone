"""Constituent-level availability ledger and exact ADR-0004 feature builder (ADRs 0004/0007/0010/0011/0058)."""

import calendar
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from fractions import Fraction
import hashlib
import json
import math

from django.db.models import Count, Max
from django.db.models.functions import Coalesce
from django.utils.timezone import is_naive

from gridforecast.demand_quality import (
    DEFAULT_MIN_STALE_RUN_HOURS,
    check_causal_demand_hour,
    compute_tukey_fence,
    detect_demand_anomalies,
)
from gridforecast.ingestion.eia_study import AUTHORITIES, TARGET_END, TARGET_START, WARMUP_START
from gridforecast.ingestion.eia_study_demand import (
    DEVELOPMENT_PARSERS,
    FUEL_IMPORT,
    GENERATION_IMPORT,
    PARSER_NAME as STUDY_DEMAND_PARSER,
    TOTAL_INTERCHANGE_IMPORT,
)
from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.ingestion.noaa_study_import import PARSER_NAME as STUDY_NOAA_PARSER
from gridforecast.models import (
    AggregateGenerationObservation,
    Authority,
    AuthorityHour,
    AuthorityWeatherHour,
    DemandObservation,
    FuelGenerationObservation,
    ImportRun,
    QualityIssue,
    SelectionDecision,
    SeriesDefinition,
    SourceArtifact,
    TotalInterchangeObservation,
    WeatherContributor,
    WeatherProxyDefinition,
    WeatherProxyMembership,
    WeatherProxyRun,
    WeatherStation,
)
from gridforecast.models.analysis import classify_hour_calendar
from gridforecast.models.modeling import GRID_DELAY_HOURS, WEATHER_DELAY_HOURS
from gridforecast.models.revisions import _valid_evidence_snapshot
from gridforecast.weather_proxies import STUDY_PROXY_SPECS, proxy_version_for_authority


TRAIN_START = TARGET_START
TRAIN_END = datetime(2025, 9, 1, 0, tzinfo=UTC)
VALIDATION_START = TRAIN_END
VALIDATION_END = datetime(2025, 11, 1, 0, tzinfo=UTC)
HOLDOUT_START = VALIDATION_END
HOLDOUT_END = TARGET_END

FIT_CUTOFF_UTC = datetime(2025, 8, 31, 17, 0, tzinfo=UTC)
HOLDOUT_READINESS_UTC = datetime(2025, 10, 31, 17, 0, tzinfo=UTC)
LATEST_TRAINING_LABEL_START_UTC = datetime(2025, 8, 29, 16, 0, tzinfo=UTC)
FIRST_SCORED_VALIDATION_UTC = datetime(2025, 9, 1, 5, 0, tzinfo=UTC)
FIRST_SCORED_HOLDOUT_UTC = datetime(2025, 11, 1, 5, 0, tzinfo=UTC)

DEMAND_LAG_HOURS = 168
DEMAND_CLOSER_LAG_HOURS = 96
WEATHER_CLOSER_LAG_HOURS = 72
DEMAND_WINDOW_MAX_LAG_HOURS = 191
DEMAND_WINDOW_LENGTH = 24
HDD_CDD_BASE_C = Fraction(18, 1)

FEATURE_NAMES = (
    "hour_sin",
    "hour_cos",
    "annual_sin",
    "annual_cos",
    "dow_tue",
    "dow_wed",
    "dow_thu",
    "dow_fri",
    "dow_sat",
    "dow_sun",
    "demand_lag_168h_mw",
    "demand_mean_191h_168h_mw",
    "gas_share_lag_168h",
    "wind_share_lag_168h",
    "total_interchange_lag_168h_mw",
    "hdd_18c_lag_168h",
    "cdd_18c_lag_168h",
)

OMITTED_ANNUAL_FEATURES = ("annual_sin", "annual_cos")

NO_ANNUAL_FEATURE_NAMES = tuple(
    name for name in FEATURE_NAMES if name not in OMITTED_ANNUAL_FEATURES
)

CLOSER_LAG_EXTRA_FEATURES = (
    "demand_diff_96h_168h_mw",
    "hdd_18c_lag_72h",
    "cdd_18c_lag_72h",
)

CLOSER_LAG_FEATURE_NAMES = (*NO_ANNUAL_FEATURE_NAMES, *CLOSER_LAG_EXTRA_FEATURES)

WEEKDAY_FEATURE_NAMES = (
    (1, "dow_tue"),
    (2, "dow_wed"),
    (3, "dow_thu"),
    (4, "dow_fri"),
    (5, "dow_sat"),
    (6, "dow_sun"),
)

# PublishedForecastObservation ("DF") is strictly excluded from modeling predictors (ADR-0004).
MODELING_SERIES_SPECS = (
    ("D", SeriesDefinition.Family.DEMAND, DemandObservation, "demand_candidate_id"),
    (
        "NG",
        SeriesDefinition.Family.AGGREGATE_GENERATION,
        AggregateGenerationObservation,
        "aggregate_generation_candidate_id",
    ),
    (
        "FUEL_NG",
        SeriesDefinition.Family.FUEL_GENERATION,
        FuelGenerationObservation,
        "fuel_generation_candidate_id",
    ),
    (
        "FUEL_WND",
        SeriesDefinition.Family.FUEL_GENERATION,
        FuelGenerationObservation,
        "fuel_generation_candidate_id",
    ),
    (
        "TI",
        SeriesDefinition.Family.TOTAL_INTERCHANGE,
        TotalInterchangeObservation,
        "total_interchange_candidate_id",
    ),
)

STUDY_MODELING_REQUIRED_PARSERS = (
    STUDY_DEMAND_PARSER,
    GENERATION_IMPORT.parser_name,
    FUEL_IMPORT.parser_name,
    TOTAL_INTERCHANGE_IMPORT.parser_name,
    STUDY_NOAA_PARSER,
)
API_MODELING_REQUIRED_PARSERS = (
    "eia930-api-v2-region",
    "eia930-api-v2-fuel",
    "noaa-ghcnh-http-v1",
)

CAUSAL_DEMAND_QUALITY_POLICY = "causal-lag-and-target-clean-v1"
QUERY_BATCH_SIZE = 5000


class AvailabilityError(ValueError):
    """Raised when modeling availability prerequisites or inputs cannot be verified."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, message, code="invalid_availability_input"):
    if not condition:
        raise AvailabilityError(code, message)


def _iso_z(instant):
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _hash_canonical(hasher, payload):
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _require_whole_utc_hour(instant, label="interval_start_utc"):
    _require(
        isinstance(instant, datetime) and not is_naive(instant),
        f"{label} must be a timezone-aware datetime.",
        "invalid_timestamp",
    )
    utc_val = instant.astimezone(UTC)
    _require(
        utc_val.minute == 0 and utc_val.second == 0 and utc_val.microsecond == 0,
        f"{label} must align on an exact whole UTC hour.",
        "invalid_timestamp",
    )
    return utc_val


def prediction_origin_utc(interval_start_utc, authority):
    """Return preceding operating-day local noon converted to canonical UTC (ADRs 0007/0010)."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    local_dt = utc_dt.astimezone(authority.operating_timezone)
    preceding_date = local_dt.date() - timedelta(days=1)
    origin_local = datetime(
        preceding_date.year,
        preceding_date.month,
        preceding_date.day,
        12,
        0,
        tzinfo=authority.operating_timezone,
    )
    return origin_local.astimezone(UTC)


def grid_assumed_available_at(interval_start_utc, *, delay_hours=GRID_DELAY_HOURS):
    """Return assumed grid availability instant: interval end + delay_hours (ADR-0010)."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    return utc_dt + timedelta(hours=1 + delay_hours)


def weather_assumed_available_at(observed_at_utc, *, delay_hours=WEATHER_DELAY_HOURS):
    """Return assumed weather report availability instant: observed_at_utc + delay_hours (ADR-0010)."""
    _require(
        isinstance(observed_at_utc, datetime) and not is_naive(observed_at_utc),
        "observed_at_utc must be a timezone-aware datetime.",
        "invalid_timestamp",
    )
    return observed_at_utc.astimezone(UTC) + timedelta(hours=delay_hours)


def check_constituent_cutoff(family, source_timestamp_utc, origin_utc, *, kind="grid", delay_hours=None):
    """Evaluate a single grid or weather constituent against origin_utc under ADR-0010 delays."""
    origin = _require_whole_utc_hour(origin_utc, "origin_utc")
    if kind == "grid":
        effective_delay = GRID_DELAY_HOURS if delay_hours is None else delay_hours
        assumed_available = grid_assumed_available_at(source_timestamp_utc, delay_hours=effective_delay)
    elif kind == "weather":
        effective_delay = WEATHER_DELAY_HOURS if delay_hours is None else delay_hours
        assumed_available = weather_assumed_available_at(source_timestamp_utc, delay_hours=effective_delay)
    else:
        raise AvailabilityError("invalid_constituent_kind", f"Unsupported constituent kind: {kind!r}.")
    return {
        "family": family,
        "kind": kind,
        "delay_hours": effective_delay,
        "source_timestamp_utc": _iso_z(source_timestamp_utc),
        "assumed_available_at_utc": _iso_z(assumed_available),
        "origin_utc": _iso_z(origin),
        "passed": assumed_available <= origin,
        "assumed_available_dt": assumed_available,
    }


def classify_partition(
    interval_start_utc,
    *,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
):
    """Classify canonical UTC interval start into train, validation, or holdout."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    if utc_dt < validation_start:
        return "train"
    if utc_dt < holdout_start:
        return "validation"
    return "holdout"


def check_structural_boundary(
    interval_start_utc,
    authority,
    *,
    partition=None,
    fit_cutoff_utc=FIT_CUTOFF_UTC,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
):
    """Enforce ADR-0011 training embargo and leading local-day boundary exclusions."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    resolved_partition = partition or classify_partition(
        utc_dt, validation_start=validation_start, holdout_start=holdout_start,
    )
    origin_utc = prediction_origin_utc(utc_dt, authority)
    cal = classify_hour_calendar(utc_dt, authority)

    if resolved_partition == "train":
        if grid_assumed_available_at(utc_dt) > fit_cutoff_utc:
            return False, "train_label_embargo"
        return True, None

    if origin_utc < fit_cutoff_utc:
        return False, "origin_before_fit_cutoff"

    split_start_date = (
        validation_start.astimezone(UTC).date()
        if resolved_partition == "validation"
        else holdout_start.astimezone(UTC).date()
    )
    if cal["local_date"] < split_start_date:
        return False, "split_boundary_prior_local_day"
    return True, None


def build_feature_row(
    interval_start_utc,
    authority,
    *,
    demand_lag_168h_mw,
    demand_window_24h_mw,
    ng_lag_168h_mw,
    fuel_ng_lag_168h_mw,
    fuel_wnd_lag_168h_mw,
    ti_lag_168h_mw,
    temperature_c_lag_168h,
    demand_lag_96h_mw=None,
    temperature_c_lag_72h=None,
):
    """Construct exact ADR-0004 17-feature vector, plus optional ADR-0061 closer-lag predictors."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    cal = classify_hour_calendar(utc_dt, authority)
    local_date = cal["local_date"]
    local_hour = cal["local_hour"]

    _require(type(demand_lag_168h_mw) is int, "demand_lag_168h_mw must be an exact integer.", "invalid_feature")
    _require(
        isinstance(demand_window_24h_mw, (list, tuple))
        and len(demand_window_24h_mw) == DEMAND_WINDOW_LENGTH
        and all(type(v) is int for v in demand_window_24h_mw),
        "demand_window_24h_mw requires all 24 exact integer MW observations.",
        "invalid_feature",
    )
    _require(
        type(ng_lag_168h_mw) is int and ng_lag_168h_mw > 0,
        "ng_lag_168h_mw must be a strictly positive integer.",
        "invalid_feature",
    )
    _require(type(fuel_ng_lag_168h_mw) is int, "fuel_ng_lag_168h_mw must be an integer.", "invalid_feature")
    _require(type(fuel_wnd_lag_168h_mw) is int, "fuel_wnd_lag_168h_mw must be an integer.", "invalid_feature")
    _require(type(ti_lag_168h_mw) is int, "ti_lag_168h_mw must be an integer.", "invalid_feature")
    _require(
        isinstance(temperature_c_lag_168h, (Fraction, int, float)) and not isinstance(temperature_c_lag_168h, bool),
        "temperature_c_lag_168h must be numeric.",
        "invalid_feature",
    )
    _require(
        (demand_lag_96h_mw is None) == (temperature_c_lag_72h is None),
        "demand_lag_96h_mw and temperature_c_lag_72h must both be supplied or both omitted.",
        "invalid_feature",
    )

    hour_angle = 2.0 * math.pi * (local_hour / 24.0)
    day_of_year = local_date.timetuple().tm_yday
    days_in_year = 366 if calendar.isleap(local_date.year) else 365
    annual_angle = 2.0 * math.pi * ((day_of_year - 1) / float(days_in_year))

    weekday = local_date.weekday()  # Monday == 0 is the reference level.
    temp_float = float(temperature_c_lag_168h)
    _require(math.isfinite(temp_float), "temperature_c_lag_168h must be finite.", "invalid_feature")

    row = {
        "hour_sin": math.sin(hour_angle),
        "hour_cos": math.cos(hour_angle),
        "annual_sin": math.sin(annual_angle),
        "annual_cos": math.cos(annual_angle),
        **{name: 1.0 if weekday == day_idx else 0.0 for day_idx, name in WEEKDAY_FEATURE_NAMES},
        "demand_lag_168h_mw": float(demand_lag_168h_mw),
        "demand_mean_191h_168h_mw": sum(demand_window_24h_mw) / float(DEMAND_WINDOW_LENGTH),
        "gas_share_lag_168h": fuel_ng_lag_168h_mw / float(ng_lag_168h_mw),
        "wind_share_lag_168h": fuel_wnd_lag_168h_mw / float(ng_lag_168h_mw),
        "total_interchange_lag_168h_mw": float(ti_lag_168h_mw),
        "hdd_18c_lag_168h": max(18.0 - temp_float, 0.0),
        "cdd_18c_lag_168h": max(temp_float - 18.0, 0.0),
    }

    if demand_lag_96h_mw is not None:
        _require(type(demand_lag_96h_mw) is int, "demand_lag_96h_mw must be an exact integer.", "invalid_feature")
        _require(
            isinstance(temperature_c_lag_72h, (Fraction, int, float)) and not isinstance(temperature_c_lag_72h, bool),
            "temperature_c_lag_72h must be numeric.",
            "invalid_feature",
        )
        temp_72_float = float(temperature_c_lag_72h)
        _require(math.isfinite(temp_72_float), "temperature_c_lag_72h must be finite.", "invalid_feature")
        row["demand_diff_96h_168h_mw"] = float(demand_lag_96h_mw - demand_lag_168h_mw)
        row["hdd_18c_lag_72h"] = max(18.0 - temp_72_float, 0.0)
        row["cdd_18c_lag_72h"] = max(temp_72_float - 18.0, 0.0)

    return row


def feature_vector_tuple(feature_row, feature_names=FEATURE_NAMES):
    """Project a feature dictionary onto the requested canonical ordered feature tuple."""
    return tuple(float(feature_row[name]) for name in feature_names)


def _add_reason(reasons, reason):
    if reason not in reasons:
        reasons.append(reason)


def _evaluate_weather_proxy_lag(
    weather_lookup,
    lag_dt,
    *,
    lag_suffix,
    missing_reason,
    origin_utc,
    weather_delay_hours,
    reasons,
    failed_constituents,
):
    """Evaluate regional weather proxy and every contributor report timestamp for one lag."""
    weather_entry = weather_lookup.get(lag_dt)
    contributors_summary = []
    latest_observed = None
    latest_available = None
    weather_ok = False
    temp_val = None

    if weather_entry and weather_entry["eligible"]:
        temp_val = weather_entry["temperature_c"]
        contributors = weather_entry["contributors"]
        if not contributors:
            _add_reason(reasons, missing_reason)
        else:
            all_contrib_ok = True
            for contrib in contributors:
                obs_dt = contrib["observed_at_utc"].astimezone(UTC)
                family_name = f"NOAA_{contrib['ghcnh_id']}" if not lag_suffix else f"NOAA_{contrib['ghcnh_id']}_{lag_suffix}"
                w_check = check_constituent_cutoff(
                    family_name,
                    obs_dt,
                    origin_utc,
                    kind="weather",
                    delay_hours=weather_delay_hours,
                )
                avail_dt = w_check["assumed_available_dt"]
                if latest_observed is None or obs_dt > latest_observed:
                    latest_observed = obs_dt
                    latest_available = avail_dt
                contributors_summary.append({
                    "station_ghcnh_id": contrib["ghcnh_id"],
                    "observed_at_utc": _iso_z(obs_dt),
                    "assumed_available_at_utc": _iso_z(avail_dt),
                    "passed": w_check["passed"],
                })
                if not w_check["passed"]:
                    all_contrib_ok = False
                    _add_reason(reasons, "weather_constituent_after_origin")
                    failed_constituents.append({
                        "family": family_name,
                        "kind": "weather",
                        "source_timestamp_utc": _iso_z(obs_dt),
                        "assumed_available_at_utc": _iso_z(avail_dt),
                        "origin_utc": _iso_z(origin_utc),
                        "reason": "after_origin",
                    })
            weather_ok = all_contrib_ok
    else:
        _add_reason(reasons, missing_reason)
        failed_constituents.append({
            "family": f"AuthorityWeatherHour_{lag_suffix or 'lag_168h'}",
            "kind": "weather",
            "source_timestamp_utc": _iso_z(lag_dt),
            "reason": (weather_entry or {}).get("reason", "insufficient_primaries_or_missing"),
        })

    return temp_val, contributors_summary, latest_observed, latest_available, weather_ok


def evaluate_hour_availability(
    interval_start_utc,
    authority,
    *,
    partition=None,
    fit_cutoff_utc=FIT_CUTOFF_UTC,
    validation_start=VALIDATION_START,
    holdout_start=HOLDOUT_START,
    grid_lookup,
    weather_lookup,
    grid_delay_hours=GRID_DELAY_HOURS,
    weather_delay_hours=WEATHER_DELAY_HOURS,
    d_by_utc=None,
    train_tukey_fence=None,
    eval_target_anomalies=None,
):
    """Evaluate constituent availability, exclusions, and ADR-0004 features for one target hour."""
    utc_dt = _require_whole_utc_hour(interval_start_utc)
    resolved_partition = partition or classify_partition(
        utc_dt, validation_start=validation_start, holdout_start=holdout_start,
    )
    cal = classify_hour_calendar(utc_dt, authority)
    origin_utc = prediction_origin_utc(utc_dt, authority)
    target_label_avail = grid_assumed_available_at(utc_dt, delay_hours=grid_delay_hours)

    reasons = []
    failed_constituents = []
    grid_available_instants = []

    structural_eligible, structural_reason = check_structural_boundary(
        utc_dt,
        authority,
        partition=resolved_partition,
        fit_cutoff_utc=fit_cutoff_utc,
        validation_start=validation_start,
        holdout_start=holdout_start,
    )
    if not structural_eligible:
        _add_reason(reasons, structural_reason)

    # Target demand D(t) is an outcome label; never used as a predictor.
    target_entry = grid_lookup.get(("D", utc_dt))
    target_demand_mw = target_entry["value_mw"] if target_entry and target_entry["eligible"] else None
    target_demand_present = target_demand_mw is not None
    if not target_demand_present:
        _add_reason(reasons, "missing_target_demand")

    # 1. Baseline & lagged demand constituent D(t - 168h).
    lag_168_dt = utc_dt - timedelta(hours=DEMAND_LAG_HOURS)
    lag_168_d_entry = grid_lookup.get(("D", lag_168_dt))
    baseline_grid_ok = False
    if lag_168_d_entry and lag_168_d_entry["eligible"]:
        check = check_constituent_cutoff(
            "D_lag_168h", lag_168_dt, origin_utc, kind="grid", delay_hours=grid_delay_hours,
        )
        grid_available_instants.append(check["assumed_available_dt"])
        if check["passed"]:
            baseline_grid_ok = True
        else:
            _add_reason(reasons, "grid_constituent_after_origin")
            failed_constituents.append({k: v for k, v in check.items() if k != "assumed_available_dt"} | {"reason": "after_origin"})
    else:
        _add_reason(reasons, "missing_demand_lag_168h")
        failed_constituents.append({
            "family": "D_lag_168h",
            "kind": "grid",
            "source_timestamp_utc": _iso_z(lag_168_dt),
            "reason": (lag_168_d_entry or {}).get("reason", "missing_selected_observation"),
        })

    baseline_eligible = bool(structural_eligible and target_demand_present and baseline_grid_ok)

    # 2. Rolling 24-hour demand window D(t - 191h .. t - 168h) inclusive.
    demand_window_values = []
    window_missing = False
    window_cutoff_failed = False
    for lag_h in range(DEMAND_WINDOW_MAX_LAG_HOURS, DEMAND_LAG_HOURS - 1, -1):
        w_dt = utc_dt - timedelta(hours=lag_h)
        w_entry = grid_lookup.get(("D", w_dt))
        if w_entry and w_entry["eligible"]:
            check = check_constituent_cutoff(
                f"D_lag_{lag_h}h", w_dt, origin_utc, kind="grid", delay_hours=grid_delay_hours,
            )
            grid_available_instants.append(check["assumed_available_dt"])
            if check["passed"]:
                demand_window_values.append(w_entry["value_mw"])
            else:
                window_cutoff_failed = True
                failed_constituents.append({k: v for k, v in check.items() if k != "assumed_available_dt"} | {"reason": "after_origin"})
        else:
            window_missing = True
            failed_constituents.append({
                "family": f"D_lag_{lag_h}h",
                "kind": "grid",
                "source_timestamp_utc": _iso_z(w_dt),
                "reason": (w_entry or {}).get("reason", "missing_selected_observation"),
            })
    if window_cutoff_failed:
        _add_reason(reasons, "grid_constituent_after_origin")
    if window_missing:
        _add_reason(reasons, "missing_demand_window_191h_168h")
    demand_window_ok = (len(demand_window_values) == DEMAND_WINDOW_LENGTH) and not window_missing and not window_cutoff_failed

    # 3. Remaining lag-168h grid predictors: NG (>0), FUEL_NG, FUEL_WND, signed TI.
    def _check_lag168_series(product, missing_reason, *, require_positive=False, nonpositive_reason=None):
        entry = grid_lookup.get((product, lag_168_dt))
        if not entry or not entry["eligible"]:
            _add_reason(reasons, missing_reason)
            failed_constituents.append({
                "family": f"{product}_lag_168h",
                "kind": "grid",
                "source_timestamp_utc": _iso_z(lag_168_dt),
                "reason": (entry or {}).get("reason", "missing_selected_observation"),
            })
            return None, False
        check = check_constituent_cutoff(
            f"{product}_lag_168h", lag_168_dt, origin_utc, kind="grid", delay_hours=grid_delay_hours,
        )
        grid_available_instants.append(check["assumed_available_dt"])
        if not check["passed"]:
            _add_reason(reasons, "grid_constituent_after_origin")
            failed_constituents.append({k: v for k, v in check.items() if k != "assumed_available_dt"} | {"reason": "after_origin"})
            return None, False
        val = entry["value_mw"]
        if require_positive and val <= 0:
            _add_reason(reasons, nonpositive_reason)
            failed_constituents.append({
                "family": f"{product}_lag_168h",
                "kind": "grid",
                "source_timestamp_utc": _iso_z(lag_168_dt),
                "reason": nonpositive_reason,
            })
            return None, False
        return val, True

    ng_val, ng_ok = _check_lag168_series(
        "NG",
        "missing_aggregate_ng_lag_168h",
        require_positive=True,
        nonpositive_reason="nonpositive_aggregate_ng_lag_168h",
    )
    fuel_ng_val, fuel_ng_ok = _check_lag168_series("FUEL_NG", "missing_fuel_ng_lag_168h")
    fuel_wnd_val, fuel_wnd_ok = _check_lag168_series("FUEL_WND", "missing_fuel_wnd_lag_168h")
    ti_val, ti_ok = _check_lag168_series("TI", "missing_total_interchange_lag_168h")

    # 4. Closer-lag D(t - 96h) grid demand constituent (ADR-0010/0061).
    lag_96_dt = utc_dt - timedelta(hours=DEMAND_CLOSER_LAG_HOURS)
    lag_96_d_entry = grid_lookup.get(("D", lag_96_dt))
    d_lag_96_ok = False
    if lag_96_d_entry and lag_96_d_entry["eligible"]:
        check_96 = check_constituent_cutoff(
            "D_lag_96h", lag_96_dt, origin_utc, kind="grid", delay_hours=grid_delay_hours,
        )
        grid_available_instants.append(check_96["assumed_available_dt"])
        if check_96["passed"]:
            d_lag_96_ok = True
        else:
            _add_reason(reasons, "grid_constituent_after_origin")
            failed_constituents.append(
                {k: v for k, v in check_96.items() if k != "assumed_available_dt"} | {"reason": "after_origin"}
            )
    else:
        _add_reason(reasons, "missing_demand_lag_96h")
        failed_constituents.append({
            "family": "D_lag_96h",
            "kind": "grid",
            "source_timestamp_utc": _iso_z(lag_96_dt),
            "reason": (lag_96_d_entry or {}).get("reason", "missing_selected_observation"),
        })

    # 5. Lag-168h and closer lag-72h regional weather proxies + every WeatherContributor timestamp.
    temp_lag_168h, weather_contributors_summary, latest_w_obs_168, latest_w_avail_168, weather_ok = (
        _evaluate_weather_proxy_lag(
            weather_lookup,
            lag_168_dt,
            lag_suffix="",
            missing_reason="missing_weather_proxy_lag_168h",
            origin_utc=origin_utc,
            weather_delay_hours=weather_delay_hours,
            reasons=reasons,
            failed_constituents=failed_constituents,
        )
    )
    lag_72_dt = utc_dt - timedelta(hours=WEATHER_CLOSER_LAG_HOURS)
    temp_lag_72h, weather_lag_72h_contributors_summary, latest_w_obs_72, latest_w_avail_72, weather_72_ok = (
        _evaluate_weather_proxy_lag(
            weather_lookup,
            lag_72_dt,
            lag_suffix="lag_72h",
            missing_reason="missing_weather_proxy_lag_72h",
            origin_utc=origin_utc,
            weather_delay_hours=weather_delay_hours,
            reasons=reasons,
            failed_constituents=failed_constituents,
        )
    )

    weather_obs_candidates = [dt for dt in (latest_w_obs_168, latest_w_obs_72) if dt is not None]
    weather_avail_candidates = [dt for dt in (latest_w_avail_168, latest_w_avail_72) if dt is not None]
    latest_weather_observed = max(weather_obs_candidates) if weather_obs_candidates else None
    latest_weather_available = max(weather_avail_candidates) if weather_avail_candidates else None

    ols_feature_eligible = bool(
        baseline_grid_ok
        and demand_window_ok
        and ng_ok
        and fuel_ng_ok
        and fuel_wnd_ok
        and ti_ok
        and weather_ok
        and d_lag_96_ok
        and weather_72_ok
    )

    # 6. Causal demand-anomaly checks on lag constituents and target demand (ADR-0065).
    d_map = d_by_utc
    if d_map is None:
        d_map = {
            dt: entry["value_mw"]
            for (prod, dt), entry in grid_lookup.items()
            if prod == "D" and entry.get("eligible")
        }
    grid_cutoff = origin_utc - timedelta(hours=1 + grid_delay_hours)
    train_label_cutoff = fit_cutoff_utc - timedelta(hours=1 + grid_delay_hours)

    lag_168_anom = (
        check_causal_demand_hour(
            d_map, lag_168_dt, available_cutoff_utc=grid_cutoff, tukey_fence=train_tukey_fence,
        )
        if baseline_grid_ok else []
    )
    if lag_168_anom:
        _add_reason(reasons, "causal_demand_lag_168h_anomaly")

    lag_96_anom = (
        check_causal_demand_hour(
            d_map, lag_96_dt, available_cutoff_utc=grid_cutoff, tukey_fence=train_tukey_fence,
        )
        if d_lag_96_ok else []
    )
    if lag_96_anom:
        _add_reason(reasons, "causal_demand_lag_96h_anomaly")

    window_flagged_hours = 0
    if demand_window_ok:
        for lag_h in range(DEMAND_WINDOW_MAX_LAG_HOURS, DEMAND_LAG_HOURS - 1, -1):
            w_dt = utc_dt - timedelta(hours=lag_h)
            if check_causal_demand_hour(
                d_map, w_dt, available_cutoff_utc=grid_cutoff, tukey_fence=train_tukey_fence,
            ):
                window_flagged_hours += 1
        if window_flagged_hours > 0:
            _add_reason(reasons, "causal_demand_window_anomaly")

    target_anom = []
    if target_demand_present:
        if resolved_partition == "train":
            target_anom = check_causal_demand_hour(
                d_map, utc_dt, available_cutoff_utc=train_label_cutoff, tukey_fence=train_tukey_fence,
            )
            if target_anom:
                _add_reason(reasons, "causal_target_demand_anomaly")
        else:
            if eval_target_anomalies is not None:
                target_anom = list(eval_target_anomalies.get(utc_dt, ()))
            else:
                target_anom = check_causal_demand_hour(
                    d_map, utc_dt, available_cutoff_utc=utc_dt, tukey_fence=train_tukey_fence,
                )
            if target_anom:
                _add_reason(reasons, "target_demand_anomaly")

    demand_lag_anomaly = bool(lag_168_anom or lag_96_anom or window_flagged_hours > 0)
    demand_target_anomaly = bool(target_anom)
    demand_quality_eligible = not (demand_lag_anomaly or demand_target_anomaly)

    common_eligible = bool(
        structural_eligible
        and target_demand_present
        and baseline_eligible
        and ols_feature_eligible
        and demand_quality_eligible
    )

    # Materialize feature_values whenever ols_feature_eligible is True so modeling.py can
    # compute read-only raw-eval sensitivity without refitting.
    feature_values = None
    if ols_feature_eligible:
        feature_values = build_feature_row(
            utc_dt,
            authority,
            demand_lag_168h_mw=lag_168_d_entry["value_mw"],
            demand_window_24h_mw=demand_window_values,
            ng_lag_168h_mw=ng_val,
            fuel_ng_lag_168h_mw=fuel_ng_val,
            fuel_wnd_lag_168h_mw=fuel_wnd_val,
            ti_lag_168h_mw=ti_val,
            temperature_c_lag_168h=temp_lag_168h,
            demand_lag_96h_mw=lag_96_d_entry["value_mw"],
            temperature_c_lag_72h=temp_lag_72h,
        )

    latest_grid_avail = max(grid_available_instants) if grid_available_instants else None
    constituent_summary = {
        "calendar_availability": "calendar_known_ahead",
        "demand_window_resolved_count": len(demand_window_values),
        "weather_contributor_count": len(weather_contributors_summary),
        "weather_contributors": weather_contributors_summary,
        "weather_lag_72h_contributor_count": len(weather_lag_72h_contributors_summary),
        "weather_lag_72h_contributors": weather_lag_72h_contributors_summary,
        "demand_quality": {
            "eligible": demand_quality_eligible,
            "lag_168h_reasons": lag_168_anom,
            "lag_96h_reasons": lag_96_anom,
            "window_flagged_hours": window_flagged_hours,
            "target_reasons": target_anom,
        },
        "failed_constituents": failed_constituents,
    }

    return {
        "interval_start_utc": utc_dt,
        "partition": resolved_partition,
        "local_date": cal["local_date"],
        "local_hour": cal["local_hour"],
        "local_fold": cal["local_fold"],
        "origin_utc": origin_utc,
        "target_label_available_at_utc": target_label_avail,
        "latest_grid_available_at_utc": latest_grid_avail,
        "latest_weather_observed_at_utc": latest_weather_observed,
        "latest_weather_available_at_utc": latest_weather_available,
        "grid_delay_hours": grid_delay_hours,
        "weather_delay_hours": weather_delay_hours,
        "structural_eligible": structural_eligible,
        "target_demand_present": target_demand_present,
        "baseline_eligible": baseline_eligible,
        "ols_feature_eligible": ols_feature_eligible,
        "demand_quality_eligible": demand_quality_eligible,
        "demand_lag_anomaly": demand_lag_anomaly,
        "demand_target_anomaly": demand_target_anomaly,
        "common_eligible": common_eligible,
        "rejection_reasons": reasons,
        "constituent_summary": constituent_summary,
        "target_demand_mw": target_demand_mw,
        "demand_lag_168h_mw": lag_168_d_entry["value_mw"] if baseline_grid_ok else None,
        "feature_values": feature_values,
    }


def _verify_study_database(*, verify_study_runs, required_parsers=STUDY_MODELING_REQUIRED_PARSERS):
    _require(
        not ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists(),
        "Development slice ImportRuns detected; Phase 4 study modeling requires full-study inputs.",
        "development_database",
    )
    if verify_study_runs:
        parsers = tuple(required_parsers)
        non_succeeded = list(
            ImportRun.objects.filter(parser_name__in=parsers)
            .exclude(status=ImportRun.Status.SUCCEEDED)
            .values_list("parser_name", "status")
        )
        _require(
            not non_succeeded,
            f"All required study ImportRuns must have status='succeeded'; found {non_succeeded[0]}."
            if non_succeeded else "",
            "incomplete_or_failed_import",
        )
        for parser in parsers:
            _require(
                ImportRun.objects.filter(parser_name=parser, status=ImportRun.Status.SUCCEEDED).exists(),
                f"Missing succeeded ImportRun for required study parser {parser!r}.",
                "missing_study_import",
            )


def _load_authority_and_modeling_series(authority_code):
    _require(authority_code in AUTHORITIES, f"Unsupported authority: {authority_code}.", "invalid_authority")
    authority = Authority.objects.filter(code=authority_code).first()
    _require(authority is not None, f"Missing Authority row for {authority_code}.", "missing_authority")
    authority.full_clean()

    series = {}
    for product, family, _, _ in MODELING_SERIES_SPECS:
        item = SeriesDefinition.objects.filter(
            authority=authority, product=product, family=family, counterparty_code="", units="MW",
        ).first()
        _require(item is not None, f"Missing {authority_code} {product} SeriesDefinition.", "missing_series")
        item.full_clean()
        series[product] = item
    return authority, series


def _load_weather_proxy_run(
    authority, window_start_utc, window_end_utc, *, enforce_full_year, proxy_version_prefix=None,
):
    spec = STUDY_PROXY_SPECS[authority.code]
    version = proxy_version_for_authority(authority.code, version_prefix=proxy_version_prefix)
    defn_qs = WeatherProxyDefinition.objects.filter(authority=authority, version=version)
    if enforce_full_year:
        defn_qs = defn_qs.filter(start_utc=WARMUP_START, end_utc=TARGET_END)
    else:
        defn_qs = defn_qs.filter(start_utc__lte=window_start_utc, end_utc__gte=window_end_utc).order_by("-pk")
    definition = defn_qs.first()
    _require(definition is not None, f"Missing WeatherProxyDefinition for {authority.code}.", "weather_not_built")
    definition.full_clean()

    members = list(WeatherProxyMembership.objects.filter(definition=definition).order_by("ordinal"))
    _require(
        tuple(m.icao for m in members) == spec["primaries"] and spec["backup"] not in {m.icao for m in members},
        f"WeatherProxyMembership disagrees for {authority.code}.",
        "weather_invalid_derived_evidence",
    )
    for member in members:
        member.full_clean()

    weather_run = WeatherProxyRun.objects.filter(definition=definition).order_by("-created_at", "-pk").first()
    _require(weather_run is not None, f"Missing WeatherProxyRun for {authority.code}.", "weather_not_built")
    weather_run.full_clean()
    return weather_run, spec


def _load_hour_spine(authority, spine_start_utc, target_end_utc):
    total_hours = int((target_end_utc - spine_start_utc).total_seconds() // 3600)
    expected = [spine_start_utc + timedelta(hours=i) for i in range(total_hours)]
    hours = list(
        AuthorityHour.objects.filter(
            authority=authority,
            interval_start_utc__gte=spine_start_utc,
            interval_start_utc__lt=target_end_utc,
        )
        .order_by("interval_start_utc")
        .values_list("pk", "interval_start_utc")
    )
    actual_instants = [iv.astimezone(UTC) for _, iv in hours]
    _require(
        actual_instants == expected,
        f"Incomplete {authority.code} AuthorityHour spine over [{_iso_z(spine_start_utc)}, {_iso_z(target_end_utc)}) "
        f"({len(hours)}/{total_hours}).",
        "incomplete_spine",
    )
    hour_by_id = {pk: iv.astimezone(UTC) for pk, iv in hours}
    hour_id_by_utc = {iv.astimezone(UTC): pk for pk, iv in hours}
    return hours, hour_by_id, hour_id_by_utc


def _provenance_summary(import_ids):
    if not import_ids:
        return [], {}
    runs = list(ImportRun.objects.filter(pk__in=import_ids).order_by("pk"))
    _require({r.pk for r in runs} == import_ids, "Missing ImportRun referenced by modeling evidence.", "invalid_evidence")
    parent_hashes = {r.configuration.get("parent_sha256") for r in runs if isinstance(r.configuration, dict)} - {None}
    if parent_hashes:
        parents = list(SourceArtifact.objects.filter(sha256__in=parent_hashes))
        _require({a.sha256 for a in parents} == parent_hashes, "Original parent artifact missing.", "invalid_evidence")
        for parent in parents:
            parent.full_clean()
    artifact_ids = {r.artifact_id for r in runs}
    artifacts = list(SourceArtifact.objects.filter(pk__in=artifact_ids))
    _require({a.pk for a in artifacts} == artifact_ids, "Missing SourceArtifact.", "invalid_evidence")
    for item in [*runs, *artifacts]:
        item.full_clean()
    statuses = {r.pk: r.status for r in runs}
    summary = [
        {
            "id": r.pk,
            "artifact_id": r.artifact_id,
            "parser_name": r.parser_name,
            "parser_version": r.parser_version,
            "configuration_sha256": r.configuration_sha256,
            "status": r.status,
        }
        for r in runs
    ]
    return summary, statuses


def compute_modeling_live_watermarks(series, station_pks, spine_start_utc, target_end_utc):
    """Compute append-only (count, max_id) watermarks over modeling input tables."""
    series_ids = [series[product].pk for product, _, _, _ in MODELING_SERIES_SPECS]
    hour_filter = {
        "authority_hour__interval_start_utc__gte": spine_start_utc,
        "authority_hour__interval_start_utc__lt": target_end_utc,
    }

    def _agg(qs):
        res = qs.aggregate(count=Count("id"), max_id=Coalesce(Max("id"), 0))
        return {"count": int(res["count"]), "max_id": int(res["max_id"])}

    return {
        "demand_observations": _agg(DemandObservation.objects.filter(series_id=series["D"].pk, **hour_filter)),
        "aggregate_generation_observations": _agg(
            AggregateGenerationObservation.objects.filter(series_id=series["NG"].pk, **hour_filter)
        ),
        "fuel_generation_observations": _agg(
            FuelGenerationObservation.objects.filter(
                series_id__in=[series["FUEL_NG"].pk, series["FUEL_WND"].pk], **hour_filter,
            )
        ),
        "total_interchange_observations": _agg(
            TotalInterchangeObservation.objects.filter(series_id=series["TI"].pk, **hour_filter)
        ),
        "quality_issues": _agg(QualityIssue.objects.filter(series_id__in=series_ids, **hour_filter)),
        "selection_decisions": _agg(SelectionDecision.objects.filter(series_id__in=series_ids, **hour_filter)),
        "weather_proxy_runs": _agg(
            WeatherProxyRun.objects.filter(definition__authority_id=series["D"].authority_id)
        ),
    }


def prepare_authority_availability_and_features(
    authority_code,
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
    """Verify live study inputs, build constituent availability ledger, and extract ADR-0004 features."""
    _verify_study_database(
        verify_study_runs=verify_study_runs,
        required_parsers=STUDY_MODELING_REQUIRED_PARSERS if required_parsers is None else required_parsers,
    )
    start_utc = _require_whole_utc_hour(target_start, "target_start")
    end_utc = _require_whole_utc_hour(target_end, "target_end")
    _require(start_utc < end_utc, "target_start must precede target_end.", "invalid_window")
    if enforce_full_year:
        _require(
            start_utc == TARGET_START and end_utc == TARGET_END,
            "Full-study modeling requires [2025-01-01T00:00:00Z, 2026-01-01T00:00:00Z).",
            "invalid_window",
        )

    spine_start_utc = start_utc - timedelta(hours=DEMAND_WINDOW_MAX_LAG_HOURS)
    authority, series = _load_authority_and_modeling_series(authority_code)
    weather_run, _ = _load_weather_proxy_run(
        authority,
        spine_start_utc,
        end_utc,
        enforce_full_year=enforce_full_year,
        proxy_version_prefix=proxy_version_prefix,
    )
    hours, hour_by_id, _ = _load_hour_spine(authority, spine_start_utc, end_utc)

    # 1. Load weather proxies and all primary WeatherContributor station observation timestamps.
    weather_rows = {}
    awh_qs = (
        AuthorityWeatherHour.objects.filter(
            run=weather_run,
            authority_hour__interval_start_utc__gte=spine_start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .values_list("id", "authority_hour_id", "contributor_count", "temperature_numerator", "temperature_denominator", "exclusion_reason")
        .iterator(chunk_size=QUERY_BATCH_SIZE)
    )
    for awh_id, hr_id, contrib_cnt, t_num, t_den, ex_reason in awh_qs:
        _require(
            hr_id in hour_by_id and hr_id not in weather_rows,
            "Weather proxy join is invalid or duplicated.",
            "weather_graph_corrupt",
        )
        weather_rows[hr_id] = {
            "id": awh_id,
            "contributor_count": contrib_cnt,
            "temperature_numerator": t_num,
            "temperature_denominator": t_den,
            "exclusion_reason": ex_reason,
            "contributors": [],
        }

    contrib_qs = (
        WeatherContributor.objects.filter(
            authority_weather_hour__run=weather_run,
            authority_weather_hour__authority_hour__interval_start_utc__gte=spine_start_utc,
            authority_weather_hour__authority_hour__interval_start_utc__lt=end_utc,
        )
        .values_list(
            "authority_weather_hour__authority_hour_id",
            "station_hour__station__ghcnh_id",
            "station_hour__outcome",
            "station_hour__candidate_id",
            "station_hour__candidate__observed_at_utc",
        )
        .iterator(chunk_size=QUERY_BATCH_SIZE)
    )
    for hr_id, ghcnh_id, outcome, cand_id, observed_at_utc in contrib_qs:
        _require(
            hr_id in weather_rows and outcome == "selected" and cand_id is not None and observed_at_utc is not None,
            "WeatherContributor references missing or unselected station point.",
            "weather_graph_corrupt",
        )
        weather_rows[hr_id]["contributors"].append({
            "ghcnh_id": ghcnh_id,
            "observed_at_utc": observed_at_utc.astimezone(UTC),
        })

    weather_lookup = {}
    weather_hasher = hashlib.sha256(b"gridforecast-modeling-weather-v1\n")
    for hr_id, utc_dt in hours:
        row = weather_rows.get(hr_id)
        _require(row is not None, f"Incomplete AuthorityWeatherHour rows for {authority_code}.", "weather_graph_corrupt")
        if row["temperature_numerator"] is not None:
            _require(
                len(row["contributors"]) == row["contributor_count"] and row["contributor_count"] > 0,
                "Valid AuthorityWeatherHour contributor count disagrees with WeatherContributor rows.",
                "weather_graph_corrupt",
            )
            weather_lookup[utc_dt] = {
                "eligible": True,
                "temperature_c": Fraction(row["temperature_numerator"], row["temperature_denominator"]),
                "contributors": sorted(row["contributors"], key=lambda c: c["ghcnh_id"]),
                "reason": "",
            }
        else:
            weather_lookup[utc_dt] = {
                "eligible": False,
                "temperature_c": None,
                "contributors": [],
                "reason": row["exclusion_reason"] or "insufficient_primaries",
            }
        _hash_canonical(weather_hasher, [
            _iso_z(utc_dt),
            row["id"],
            row["contributor_count"],
            row["temperature_numerator"],
            row["temperature_denominator"],
            row["exclusion_reason"],
            [[c["ghcnh_id"], _iso_z(c["observed_at_utc"])] for c in weather_lookup[utc_dt]["contributors"]],
        ])

    # 2. Load candidates, QualityIssues, and SelectionDecisions for the 5 modeling series (never DF).
    import_ids = set()
    candidates_by_key = defaultdict(dict)
    for product, _, model, _ in MODELING_SERIES_SPECS:
        sid = series[product].pk
        c_qs = (
            model.objects.filter(
                series_id=sid,
                authority_hour__interval_start_utc__gte=spine_start_utc,
                authority_hour__interval_start_utc__lt=end_utc,
            )
            .order_by("id")
            .values_list(
                "id", "authority_hour_id", "source_record_id", "source_value_field",
                "value_mw", "source_record__import_run_id", "source_record__raw_payload",
            )
            .iterator(chunk_size=QUERY_BATCH_SIZE)
        )
        for cand_id, hr_id, rec_id, field, value_mw, imp_id, raw_payload in c_qs:
            try:
                _require(
                    isinstance(raw_payload, dict)
                    and isinstance(field, str) and bool(field) and len(field) <= 128 and field == field.strip()
                    and field in raw_payload
                    and value_mw == parse_whole_mw(raw_payload[field]),
                    "Electricity modeling candidate disagrees with its raw source.",
                    "invalid_evidence",
                )
            except MWValueError as error:
                raise AvailabilityError("invalid_evidence", "Electricity modeling raw source is invalid.") from error
            _require(hr_id in hour_by_id, "Candidate linked outside modeling spine.", "invalid_evidence")
            import_ids.add(imp_id)
            candidates_by_key[(sid, hr_id)][cand_id] = (rec_id, imp_id, value_mw)

    issues_by_key = defaultdict(list)
    series_ids = [series[product].pk for product, _, _, _ in MODELING_SERIES_SPECS]
    i_qs = (
        QualityIssue.objects.filter(
            series_id__in=series_ids,
            authority_hour__interval_start_utc__gte=spine_start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("id")
        .values_list(
            "id", "series_id", "authority_hour_id", "source_record_id",
            "code", "message", "created_at", "source_record__import_run_id",
        )
        .iterator(chunk_size=QUERY_BATCH_SIZE)
    )
    for q_id, sid, hr_id, rec_id, code, message, created_at, imp_id in i_qs:
        _require(
            code in QualityIssue.Code.values and isinstance(message, str) and bool(message.strip())
            and created_at is not None and not is_naive(created_at) and hr_id in hour_by_id,
            "Malformed electricity quality issue.",
            "invalid_evidence",
        )
        if imp_id is not None:
            import_ids.add(imp_id)
        issues_by_key[(sid, hr_id)].append((q_id, rec_id, code))

    latest_decisions = {}
    d_qs = (
        SelectionDecision.objects.filter(
            series_id__in=series_ids,
            authority_hour__interval_start_utc__gte=spine_start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("series_id", "authority_hour_id", "sequence")
        .values_list(
            "id", "series_id", "authority_hour_id", "sequence", "outcome",
            "demand_candidate_id", "aggregate_generation_candidate_id",
            "fuel_generation_candidate_id", "total_interchange_candidate_id",
            "reviewed_evidence", "reviewer", "reason", "decided_at",
        )
        .iterator(chunk_size=QUERY_BATCH_SIZE)
    )
    for (
        dec_id, sid, hr_id, seq, outcome, d_cand_id, ng_cand_id, fuel_cand_id, ti_cand_id,
        rev_ev, reviewer, reason, decided_at,
    ) in d_qs:
        chosen_by_sid = {
            series["D"].pk: d_cand_id,
            series["NG"].pk: ng_cand_id,
            series["FUEL_NG"].pk: fuel_cand_id,
            series["FUEL_WND"].pk: fuel_cand_id,
            series["TI"].pk: ti_cand_id,
        }
        chosen_id = chosen_by_sid[sid]
        other_ids = [
            cand_val
            for cand_name, cand_val in (
                ("D", d_cand_id), ("NG", ng_cand_id), ("FUEL", fuel_cand_id), ("TI", ti_cand_id),
            )
            if cand_val is not None and (
                (cand_name == "D" and sid != series["D"].pk)
                or (cand_name == "NG" and sid != series["NG"].pk)
                or (cand_name == "FUEL" and sid not in (series["FUEL_NG"].pk, series["FUEL_WND"].pk))
                or (cand_name == "TI" and sid != series["TI"].pk)
            )
        ]
        _require(
            hr_id in hour_by_id
            and seq > 0
            and isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 120
            and isinstance(reason, str) and bool(reason.strip())
            and decided_at is not None and not is_naive(decided_at)
            and _valid_evidence_snapshot(rev_ev),
            "Malformed electricity SelectionDecision.",
            "invalid_evidence",
        )
        key = (sid, hr_id)
        if outcome == SelectionDecision.Outcome.SELECTED:
            _require(
                not other_ids and chosen_id in candidates_by_key[key] and chosen_id in rev_ev["candidate_ids"],
                "SelectionDecision references a foreign or unreviewed candidate.",
                "invalid_evidence",
            )
        else:
            _require(
                outcome in ("excluded", "unresolved") and chosen_id is None and not other_ids,
                "Excluded or unresolved SelectionDecision cannot select a candidate.",
                "invalid_evidence",
            )
        latest_decisions[key] = (dec_id, seq, outcome, chosen_id, rev_ev)

    imports_list, import_statuses = _provenance_summary(import_ids)

    # 3. Resolve current valid observations per (product, utc_dt) and hash grid evidence.
    grid_lookup = {}
    grid_hasher = hashlib.sha256(b"gridforecast-modeling-electricity-v1\n")
    for hr_id, utc_dt in hours:
        for product, _, _, _ in MODELING_SERIES_SPECS:
            sid = series[product].pk
            key = (sid, hr_id)
            cands = candidates_by_key.get(key, {})
            issues = issues_by_key.get(key, [])
            decision = latest_decisions.get(key)

            if decision is None:
                grid_lookup[(product, utc_dt)] = {"eligible": False, "value_mw": None, "reason": "no_decision"}
                _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), None, "no_decision"])
                continue

            dec_id, seq, outcome, chosen_id, rev_ev = decision
            current_ev = {
                "candidate_ids": sorted(cands),
                "quality_issue_ids": sorted(q[0] for q in issues),
            }
            if rev_ev != current_ev:
                grid_lookup[(product, utc_dt)] = {"eligible": False, "value_mw": None, "reason": "stale_evidence"}
                _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), dec_id, "stale_evidence"])
                continue
            if outcome != SelectionDecision.Outcome.SELECTED or chosen_id is None:
                grid_lookup[(product, utc_dt)] = {"eligible": False, "value_mw": None, "reason": f"decision_{outcome}"}
                _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), dec_id, f"decision_{outcome}"])
                continue

            rec_id, imp_id, value_mw = cands[chosen_id]
            if import_statuses.get(imp_id) != ImportRun.Status.SUCCEEDED:
                grid_lookup[(product, utc_dt)] = {"eligible": False, "value_mw": None, "reason": "import_not_succeeded"}
                _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), dec_id, "import_not_succeeded"])
                continue

            issue_blocked = any(
                code == QualityIssue.Code.CONFLICT
                or (q_rec_id is None and code != QualityIssue.Code.MISSING)
                or (q_rec_id == rec_id and code != QualityIssue.Code.MISSING)
                for _, q_rec_id, code in issues
            )
            if issue_blocked:
                grid_lookup[(product, utc_dt)] = {"eligible": False, "value_mw": None, "reason": "blocked_quality_issue"}
                _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), dec_id, "blocked_quality_issue"])
                continue

            grid_lookup[(product, utc_dt)] = {
                "eligible": True,
                "value_mw": value_mw,
                "decision_id": dec_id,
                "candidate_id": chosen_id,
                "reason": "",
            }
            _hash_canonical(grid_hasher, [product, _iso_z(utc_dt), dec_id, chosen_id, value_mw])

    # 4. Compute training-only frozen Tukey fence & target-window anomaly map, then evaluate target hours.
    d_by_utc = {
        dt: entry["value_mw"]
        for (prod, dt), entry in grid_lookup.items()
        if prod == "D" and entry["eligible"]
    }
    train_fence_end_inclusive = min(
        fit_cutoff_utc - timedelta(hours=1 + GRID_DELAY_HOURS),
        validation_start - timedelta(hours=1),
    )
    train_d_vals = [
        val for dt, val in sorted(d_by_utc.items())
        if start_utc <= dt <= train_fence_end_inclusive
    ]
    train_tukey_fence = compute_tukey_fence(train_d_vals) if len(train_d_vals) >= 24 else None
    eval_target_anomalies = detect_demand_anomalies([
        (utc_dt, d_by_utc.get(utc_dt))
        for _, utc_dt in hours
        if start_utc <= utc_dt < end_utc
    ])["reasons_by_hour"]

    checks = []
    loss_summary = {
        "total_target_hours": 0,
        "by_partition": {
            part: {
                "expected": 0,
                "structural_eligible": 0,
                "baseline_eligible": 0,
                "common_eligible": 0,
                "demand_quality_excluded": 0,
                "lag_anomaly_excluded": 0,
                "target_anomaly_excluded": 0,
                "reasons": Counter(),
            }
            for part in ("train", "validation", "holdout")
        },
        "rejection_reasons": Counter(),
    }

    for hr_id, utc_dt in hours:
        if not (start_utc <= utc_dt < end_utc):
            continue
        evaluated = evaluate_hour_availability(
            utc_dt,
            authority,
            fit_cutoff_utc=fit_cutoff_utc,
            validation_start=validation_start,
            holdout_start=holdout_start,
            grid_lookup=grid_lookup,
            weather_lookup=weather_lookup,
            d_by_utc=d_by_utc,
            train_tukey_fence=train_tukey_fence,
            eval_target_anomalies=eval_target_anomalies,
        )
        evaluated["authority_hour_id"] = hr_id
        checks.append(evaluated)

        loss_summary["total_target_hours"] += 1
        part_bucket = loss_summary["by_partition"][evaluated["partition"]]
        part_bucket["expected"] += 1
        if evaluated["structural_eligible"]:
            part_bucket["structural_eligible"] += 1
        if evaluated["baseline_eligible"]:
            part_bucket["baseline_eligible"] += 1
        if evaluated["common_eligible"]:
            part_bucket["common_eligible"] += 1
        elif (
            evaluated["structural_eligible"]
            and evaluated["target_demand_present"]
            and evaluated["baseline_eligible"]
            and evaluated["ols_feature_eligible"]
            and not evaluated["demand_quality_eligible"]
        ):
            part_bucket["demand_quality_excluded"] += 1
            if evaluated["demand_lag_anomaly"]:
                part_bucket["lag_anomaly_excluded"] += 1
            if evaluated["demand_target_anomaly"]:
                part_bucket["target_anomaly_excluded"] += 1
        for reason in evaluated["rejection_reasons"]:
            part_bucket["reasons"][reason] += 1
            loss_summary["rejection_reasons"][reason] += 1

    # Convert Counters to plain sorted dicts for canonical JSON compatibility.
    loss_summary["rejection_reasons"] = dict(sorted(loss_summary["rejection_reasons"].items()))
    for part_bucket in loss_summary["by_partition"].values():
        part_bucket["reasons"] = dict(sorted(part_bucket["reasons"].items()))

    demand_quality_summary = {
        "policy": CAUSAL_DEMAND_QUALITY_POLICY,
        "min_stale_run_hours": DEFAULT_MIN_STALE_RUN_HOURS,
        "train_fence_window": {
            "start_utc": _iso_z(start_utc),
            "end_inclusive_utc": _iso_z(train_fence_end_inclusive),
        },
        "train_fence_observation_count": len(train_d_vals),
        "train_tukey_fence": train_tukey_fence,
        "by_partition": {
            part: {
                "demand_quality_excluded": loss_summary["by_partition"][part]["demand_quality_excluded"],
                "lag_anomaly_excluded": loss_summary["by_partition"][part]["lag_anomaly_excluded"],
                "target_anomaly_excluded": loss_summary["by_partition"][part]["target_anomaly_excluded"],
            }
            for part in ("train", "validation", "holdout")
        },
    }

    station_pks = list(
        WeatherProxyMembership.objects.filter(definition_id=weather_run.definition_id).values_list("station_id", flat=True)
    )
    live_watermarks = compute_modeling_live_watermarks(series, station_pks, spine_start_utc, end_utc)

    input_evidence = {
        "schema_version": "gridforecast-modeling-input-v1",
        "authority": authority_code,
        "spine_start_utc": _iso_z(spine_start_utc),
        "target_start_utc": _iso_z(start_utc),
        "target_end_utc": _iso_z(end_utc),
        "fit_cutoff_utc": _iso_z(fit_cutoff_utc),
        "electricity_modeling_sha256": grid_hasher.hexdigest(),
        "weather_modeling_sha256": weather_hasher.hexdigest(),
        "weather_proxy_run": {
            "run_id": weather_run.pk,
            "definition_id": weather_run.definition_id,
            "input_sha256": weather_run.input_sha256,
            "definition_sha256": weather_run.definition.configuration_sha256,
        },
        "series_ids": {product: series[product].pk for product, _, _, _ in MODELING_SERIES_SPECS},
        "imports": imports_list,
        "live_watermarks": live_watermarks,
    }
    _, input_sha256 = configuration_identity(input_evidence)

    return {
        "authority": authority,
        "weather_proxy_run": weather_run,
        "series": series,
        "input_evidence": input_evidence,
        "input_sha256": input_sha256,
        "live_watermarks": live_watermarks,
        "checks": checks,
        "loss_summary": loss_summary,
        "demand_quality_summary": demand_quality_summary,
    }
