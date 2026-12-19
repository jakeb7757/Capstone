"""Read-only ADR-0009 full-study quality, gap, residual, and backup-sensitivity service."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from fractions import Fraction
import re

from django.db.models import F

from gridforecast.demand_quality import (
    DEFAULT_MIN_STALE_RUN_HOURS, DEMAND_QUALITY_POLICY, detect_demand_anomalies,
)
from gridforecast.ingestion.eia_study import AUTHORITIES, BILATERAL_COUNTERPARTIES, TARGET_END, TARGET_START, WARMUP_START
from gridforecast.ingestion.eia_study_demand import (
    BILATERAL_PARSER_NAME, DEVELOPMENT_PARSERS, FUEL_IMPORT, GENERATION_IMPORT,
    PARSER_NAME as STUDY_DEMAND_PARSER, TOTAL_INTERCHANGE_IMPORT,
)
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.ingestion.noaa_study_import import PARSER_NAME as STUDY_NOAA_PARSER
from gridforecast.models import (
    Authority, AuthorityHour, AuthorityWeatherHour, ImportRun, QualityIssue, SelectionDecision, SeriesDefinition,
    WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.electricity import FUEL_GENERATION_PRODUCTS
from gridforecast.models.revisions import CANDIDATE_FIELDS
from gridforecast.weather_proxies import STUDY_PROXY_SPECS, proxy_value


SCHEMA_VERSION = "gridforecast-study-quality-report-v2"
QUERY_BATCH_SIZE = 5000
CONTIGUOUS_GAP_MIN_HOURS = 24
STUDY_EIA_PARSERS = (
    STUDY_DEMAND_PARSER,
    GENERATION_IMPORT.parser_name,
    FUEL_IMPORT.parser_name,
    TOTAL_INTERCHANGE_IMPORT.parser_name,
    BILATERAL_PARSER_NAME,
)
ALL_STUDY_PARSERS = (*STUDY_EIA_PARSERS, STUDY_NOAA_PARSER)
ADR0009_THRESHOLDS = {
    "demand_annual_pct": 99,
    "demand_monthly_pct": 95,
    "forecast_annual_pct": 99,
    "forecast_monthly_pct": 95,
    "fuel_annual_pct": 95,
    "bilateral_annual_pct": 95,
    "weather_station_annual_pct": 95,
    "weather_station_monthly_pct": 90,
    "weather_composite_annual_pct": 98,
    "conditional_regression_monthly_pct": 90,
    "contiguous_gap_min_hours": CONTIGUOUS_GAP_MIN_HOURS,
}


class StudyQualityError(ValueError):
    """Raised when study database prerequisites or quality report inputs cannot be verified."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _require(condition: bool, code: str, message: str) -> None:
    if not condition:
        raise StudyQualityError(code, message)


def _iso_z(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _quantile_linear(sorted_values: Sequence[float | int | Fraction], q: Fraction) -> float:
    """Compute linear-interpolated quantile over non-empty ascending values."""
    count = len(sorted_values)
    if count == 1:
        return round(float(sorted_values[0]), 2)
    pos = q * (count - 1)
    low = int(pos)
    frac = pos - low
    if frac == 0 or low >= count - 1:
        return round(float(sorted_values[min(low, count - 1)]), 2)
    interpolated = Fraction(sorted_values[low]) * (1 - frac) + Fraction(sorted_values[low + 1]) * frac
    return round(float(interpolated), 2)


def evaluate_gate(observed: int, expected: int, threshold_pct: int | Fraction) -> dict:
    """Evaluate exact fractional coverage against an ADR-0009 percentage threshold."""
    threshold_frac = Fraction(threshold_pct)
    if expected <= 0:
        return {
            "observed": observed,
            "expected": expected,
            "missing": 0,
            "coverage_pct": None,
            "threshold_pct": float(threshold_frac),
            "passed": False,
        }
    passed = Fraction(observed * 100, expected) >= threshold_frac
    return {
        "observed": observed,
        "expected": expected,
        "missing": expected - observed,
        "coverage_pct": round(float(Fraction(observed * 100, expected)), 2),
        "threshold_pct": float(threshold_frac),
        "passed": passed,
    }


def find_contiguous_gaps(
    expected_hours: Sequence[datetime],
    present_hours: set[datetime],
    *,
    min_hours: int = CONTIGUOUS_GAP_MIN_HOURS,
) -> list[dict]:
    """Identify every contiguous run of strictly > min_hours missing consecutive UTC hours."""
    gaps: list[dict] = []
    run: list[datetime] = []
    one_hour = timedelta(hours=1)
    for instant in sorted(expected_hours):
        utc_hr = instant.astimezone(UTC)
        if utc_hr in present_hours:
            if len(run) > min_hours:
                gaps.append({
                    "start_utc": _iso_z(run[0]),
                    "end_utc": _iso_z(run[-1]),
                    "end_exclusive_utc": _iso_z(run[-1] + one_hour),
                    "hours": len(run),
                })
            run = []
            continue
        if run and utc_hr - run[-1] == one_hour:
            run.append(utc_hr)
        else:
            if len(run) > min_hours:
                gaps.append({
                    "start_utc": _iso_z(run[0]),
                    "end_utc": _iso_z(run[-1]),
                    "end_exclusive_utc": _iso_z(run[-1] + one_hour),
                    "hours": len(run),
                })
            run = [utc_hr]
    if len(run) > min_hours:
        gaps.append({
            "start_utc": _iso_z(run[0]),
            "end_utc": _iso_z(run[-1]),
            "end_exclusive_utc": _iso_z(run[-1] + one_hour),
            "hours": len(run),
        })
    return gaps


def summarize_residuals(values: Sequence[int]) -> dict:
    """Summarize signed MW residuals using exact sorting and Fraction means/quantiles."""
    count = len(values)
    if count == 0:
        return {
            "count": 0,
            "zero_count": 0,
            "nonzero_count": 0,
            "positive_count": 0,
            "negative_count": 0,
            "min_mw": None,
            "max_mw": None,
            "mean_mw": None,
            "median_mw": None,
            "mean_abs_mw": None,
            "median_abs_mw": None,
            "p95_abs_mw": None,
            "max_abs_mw": None,
        }
    sorted_vals = sorted(values)
    sorted_abs = sorted(abs(v) for v in values)
    zero_count = sum(1 for v in values if v == 0)
    positive_count = sum(1 for v in values if v > 0)
    negative_count = sum(1 for v in values if v < 0)
    return {
        "count": count,
        "zero_count": zero_count,
        "nonzero_count": count - zero_count,
        "positive_count": positive_count,
        "negative_count": negative_count,
        "min_mw": sorted_vals[0],
        "max_mw": sorted_vals[-1],
        "mean_mw": round(float(Fraction(sum(values), count)), 2),
        "median_mw": _quantile_linear(sorted_vals, Fraction(1, 2)),
        "mean_abs_mw": round(float(Fraction(sum(sorted_abs), count)), 2),
        "median_abs_mw": _quantile_linear(sorted_abs, Fraction(1, 2)),
        "p95_abs_mw": _quantile_linear(sorted_abs, Fraction(95, 100)),
        "max_abs_mw": sorted_abs[-1],
    }


def summarize_component_sums(
    aggregate_by_hour: dict[datetime, int],
    components_by_hour: dict[datetime, dict[str, int]],
    active_series_keys: Sequence[str],
) -> dict:
    """Compare sum(selected components) against aggregate without zero-filling missing components."""
    active_set = set(active_series_keys)
    active_count = len(active_set)
    complete_diffs: list[int] = []
    partial_diffs: list[int] = []
    zero_component_hours = 0

    for utc_hr in sorted(aggregate_by_hour):
        agg_val = aggregate_by_hour[utc_hr]
        hour_components = components_by_hour.get(utc_hr, {})
        present_vals = [val for key, val in hour_components.items() if key in active_set]
        if not present_vals:
            zero_component_hours += 1
            continue
        diff = sum(present_vals) - agg_val
        if active_count > 0 and len(present_vals) == active_count:
            complete_diffs.append(diff)
        else:
            partial_diffs.append(diff)

    return {
        "aggregate_hours": len(aggregate_by_hour),
        "active_series_count": active_count,
        "complete_hours": len(complete_diffs),
        "partial_hours": len(partial_diffs),
        "zero_component_hours": zero_component_hours,
        "complete_diff": summarize_residuals(complete_diffs),
        "partial_diff": summarize_residuals(partial_diffs),
    }


def summarize_backup_sensitivity(
    expected_hours: Sequence[datetime],
    primary_proxy_by_hour: dict[datetime, Fraction | None],
    primary_contributor_counts: dict[datetime, int],
    backup_tenths_by_hour: dict[datetime, int | None],
    *,
    primary_count: int,
    minimum_stations: int,
    backup_icao: str,
    backup_ghcnh_id: str,
) -> dict:
    """Evaluate read-only backup-station sensitivity without modifying primary composites."""
    expected_count = len(expected_hours)
    backup_selected = 0
    primary_missing = 0
    backup_available_in_gaps = 0
    recoverable_hours = 0
    diffs_c: list[Fraction] = []
    abs_diffs_c: list[Fraction] = []

    for instant in sorted(expected_hours):
        utc_hr = instant.astimezone(UTC)
        primary_c = primary_proxy_by_hour.get(utc_hr)
        contrib_n = primary_contributor_counts.get(utc_hr, 0)
        backup_tenths = backup_tenths_by_hour.get(utc_hr)
        if backup_tenths is not None:
            backup_selected += 1
        if primary_c is None:
            primary_missing += 1
            if backup_tenths is not None:
                backup_available_in_gaps += 1
                if contrib_n + 1 >= minimum_stations:
                    recoverable_hours += 1
        elif backup_tenths is not None:
            diff_c = Fraction(backup_tenths, 10) - primary_c
            diffs_c.append(diff_c)
            abs_diffs_c.append(abs(diff_c))

    overlap_count = len(diffs_c)
    sorted_abs_c = sorted(abs_diffs_c)
    return {
        "backup_icao": backup_icao,
        "backup_ghcnh_id": backup_ghcnh_id,
        "backup_excluded_from_primary_composite": True,
        "primary_count": primary_count,
        "minimum_stations": minimum_stations,
        "expected_hours": expected_count,
        "backup_selected_hours": backup_selected,
        "backup_missing_hours": expected_count - backup_selected,
        "backup_annual_pct": round(float(Fraction(backup_selected * 100, expected_count)), 2) if expected_count else None,
        "primary_missing_hours": primary_missing,
        "backup_available_during_primary_missing_hours": backup_available_in_gaps,
        "recoverable_hours_with_backup": recoverable_hours,
        "unrecoverable_hours_even_with_backup": primary_missing - recoverable_hours,
        "overlap_hours": overlap_count,
        "mean_diff_c": round(float(sum(diffs_c) / overlap_count), 2) if overlap_count else None,
        "median_abs_diff_c": _quantile_linear(sorted_abs_c, Fraction(1, 2)) if overlap_count else None,
        "p95_abs_diff_c": _quantile_linear(sorted_abs_c, Fraction(95, 100)) if overlap_count else None,
        "max_abs_diff_c": round(float(sorted_abs_c[-1]), 2) if overlap_count else None,
    }


def _check_window_bounds(warmup_start: datetime, target_start: datetime, target_end: datetime, enforce_full_year: bool) -> tuple[list[datetime], list[datetime]]:
    for label, instant in (("warmup_start", warmup_start), ("target_start", target_start), ("target_end", target_end)):
        _require(
            isinstance(instant, datetime) and instant.tzinfo is not None and instant.utcoffset() is not None,
            "invalid_window",
            f"{label} must be a timezone-aware datetime.",
        )
        utc_val = instant.astimezone(UTC)
        _require(
            utc_val.minute == 0 and utc_val.second == 0 and utc_val.microsecond == 0,
            "invalid_window",
            f"{label} must align on an exact whole UTC hour.",
        )
    warmup_utc = warmup_start.astimezone(UTC)
    target_start_utc = target_start.astimezone(UTC)
    target_end_utc = target_end.astimezone(UTC)
    _require(warmup_utc <= target_start_utc < target_end_utc, "invalid_window", "Window requires warmup_start <= target_start < target_end.")
    if enforce_full_year:
        _require(
            warmup_utc == WARMUP_START and target_start_utc == TARGET_START and target_end_utc == TARGET_END,
            "invalid_window",
            "Full-year quality evaluation requires Dec 2024 warm-up and full 2025 UTC boundaries.",
        )
    warmup_hours = [warmup_utc + timedelta(hours=i) for i in range(int((target_start_utc - warmup_utc).total_seconds() // 3600))]
    target_hours = [target_start_utc + timedelta(hours=i) for i in range(int((target_end_utc - target_start_utc).total_seconds() // 3600))]
    return warmup_hours, target_hours


def _verify_database_prerequisites(verify_study_runs: bool) -> dict:
    _require(
        not ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists(),
        "development_database",
        "Development slice ImportRuns detected; run full-study quality evaluation against config.study_settings.",
    )
    run_status_counts: dict[str, dict[str, int]] = {}
    if verify_study_runs:
        non_succeeded = list(
            ImportRun.objects.filter(parser_name__in=ALL_STUDY_PARSERS)
            .exclude(status=ImportRun.Status.SUCCEEDED)
            .values_list("parser_name", "status")
        )
        _require(
            not non_succeeded,
            "incomplete_or_failed_import",
            f"All study ImportRuns must have status='succeeded'; found {non_succeeded[0]}." if non_succeeded else "",
        )
        for parser in ALL_STUDY_PARSERS:
            count = ImportRun.objects.filter(parser_name=parser, status=ImportRun.Status.SUCCEEDED).count()
            _require(
                count > 0,
                "missing_study_import",
                f"Missing succeeded ImportRun for required study parser {parser!r}.",
            )
            run_status_counts[parser] = {"succeeded": count}
    return run_status_counts


def _load_authorities_and_spine(
    warmup_hours: Sequence[datetime],
    target_hours: Sequence[datetime],
    warmup_start: datetime,
    target_end: datetime,
) -> tuple[dict[str, Authority], dict[int, tuple[str, datetime]], dict[str, dict[datetime, int]], dict]:
    authorities: dict[str, Authority] = {}
    for code in AUTHORITIES:
        try:
            auth = Authority.objects.get(code=code)
            auth.full_clean()
        except Exception as error:
            raise StudyQualityError("incomplete_spine", f"Missing or invalid Authority row for {code}.") from error
        authorities[code] = auth

    expected_warmup_set = set(warmup_hours)
    expected_target_set = set(target_hours)
    expected_all_set = expected_warmup_set | expected_target_set
    auth_by_id = {auth.pk: auth.code for auth in authorities.values()}

    hour_lookup: dict[int, tuple[str, datetime]] = {}
    hour_ids_by_auth: dict[str, dict[datetime, int]] = {code: {} for code in AUTHORITIES}
    rows = AuthorityHour.objects.filter(
        authority_id__in=list(auth_by_id),
        interval_start_utc__gte=warmup_start,
        interval_start_utc__lt=target_end,
    ).values_list("pk", "authority_id", "interval_start_utc")
    for pk, auth_id, interval_start in rows.iterator(chunk_size=QUERY_BATCH_SIZE):
        code = auth_by_id[auth_id]
        utc_hr = interval_start.astimezone(UTC)
        _require(
            utc_hr in expected_all_set and utc_hr not in hour_ids_by_auth[code],
            "incomplete_spine",
            f"Unexpected or duplicate AuthorityHour for {code} at {_iso_z(utc_hr)}.",
        )
        hour_ids_by_auth[code][utc_hr] = pk
        hour_lookup[pk] = (code, utc_hr)

    for code in AUTHORITIES:
        present = set(hour_ids_by_auth[code])
        _require(
            present == expected_all_set,
            "incomplete_spine",
            f"AuthorityHour spine incomplete for {code}: expected {len(expected_all_set)}, got {len(present)}.",
        )

    join_check = {
        "target_authority_hours": len(expected_target_set) * len(AUTHORITIES),
        "warmup_authority_hours": len(expected_warmup_set) * len(AUTHORITIES),
        "per_authority_target_hours": len(expected_target_set),
        "per_authority_warmup_hours": len(expected_warmup_set),
        "zero_duplication_verified": True,
    }
    return authorities, hour_lookup, hour_ids_by_auth, join_check


def _load_study_series(authorities: dict[str, Authority], enforce_full_year: bool) -> tuple[dict[int, tuple[str, str, str, str]], dict[tuple[str, str, str, str], int]]:
    series_rows = list(
        SeriesDefinition.objects.filter(authority_id__in=[a.pk for a in authorities.values()])
        .order_by("pk")
        .values_list("pk", "authority__code", "family", "product", "counterparty_code")
    )
    series_meta: dict[int, tuple[str, str, str, str]] = {}
    series_by_key: dict[tuple[str, str, str, str], int] = {}
    for pk, auth_code, family, product, counterparty in series_rows:
        key = (auth_code, family, product, counterparty)
        series_meta[pk] = key
        series_by_key[key] = pk

    required_core = [
        (auth_code, family, product, "")
        for auth_code in AUTHORITIES
        for family, product in (
            (SeriesDefinition.Family.DEMAND, "D"),
            (SeriesDefinition.Family.PUBLISHED_FORECAST, "DF"),
            (SeriesDefinition.Family.AGGREGATE_GENERATION, "NG"),
            (SeriesDefinition.Family.TOTAL_INTERCHANGE, "TI"),
        )
    ]
    for key in required_core:
        _require(key in series_by_key, "missing_series", f"Missing required SeriesDefinition {key}.")

    if enforce_full_year:
        for auth_code in AUTHORITIES:
            for product in FUEL_GENERATION_PRODUCTS:
                key = (auth_code, SeriesDefinition.Family.FUEL_GENERATION, product, "")
                _require(key in series_by_key, "missing_series", f"Missing required fuel SeriesDefinition {key}.")
            for counterparty in BILATERAL_COUNTERPARTIES[auth_code]:
                key = (auth_code, SeriesDefinition.Family.BILATERAL_INTERCHANGE, "BI", counterparty)
                _require(key in series_by_key, "missing_series", f"Missing required bilateral SeriesDefinition {key}.")

    return series_meta, series_by_key


def _load_electricity_selections_and_issues(
    series_meta: dict[int, tuple[str, str, str, str]],
    hour_lookup: dict[int, tuple[str, datetime]],
    warmup_start: datetime,
    target_end: datetime,
) -> tuple[dict[int, dict[datetime, int]], dict[int, dict[datetime, str]]]:
    by_family_sids: dict[str, list[int]] = defaultdict(list)
    for sid, (_, family, _, _) in series_meta.items():
        by_family_sids[family].append(sid)

    selected_values: dict[int, dict[datetime, int]] = {sid: {} for sid in series_meta}

    for family, (fk_field, _) in CANDIDATE_FIELDS.items():
        family_sids = by_family_sids.get(family, [])
        if not family_sids:
            continue
        latest_for_family: dict[tuple[int, int], tuple[str, int | None, int | None, str | None]] = {}
        qs = (
            SelectionDecision.objects.filter(
                series_id__in=family_sids,
                authority_hour__interval_start_utc__gte=warmup_start,
                authority_hour__interval_start_utc__lt=target_end,
            )
            .order_by("series_id", "authority_hour_id", "sequence")
            .values_list(
                "series_id",
                "authority_hour_id",
                "outcome",
                f"{fk_field}_id",
                f"{fk_field}__value_mw",
                f"{fk_field}__source_record__import_run__status",
            )
        )
        for sid, hr_id, outcome, cand_id, value_mw, run_status in qs.iterator(chunk_size=QUERY_BATCH_SIZE):
            latest_for_family[(sid, hr_id)] = (outcome, cand_id, value_mw, run_status)

        for (sid, hr_id), (outcome, cand_id, value_mw, run_status) in latest_for_family.items():
            if outcome == SelectionDecision.Outcome.UNRESOLVED:
                raise StudyQualityError(
                    "unresolved_selection",
                    f"Unresolved SelectionDecision present for series={series_meta[sid]} hour_id={hr_id}.",
                )
            if outcome == SelectionDecision.Outcome.SELECTED:
                _require(
                    cand_id is not None and type(value_mw) is int and run_status == ImportRun.Status.SUCCEEDED,
                    "invalid_selection",
                    f"Selected decision for {series_meta[sid]} hour_id={hr_id} lacks a succeeded candidate value.",
                )
                _, utc_hr = hour_lookup[hr_id]
                selected_values[sid][utc_hr] = value_mw

    issues_by_series: dict[int, dict[datetime, str]] = {sid: {} for sid in series_meta}
    issue_rows = (
        QualityIssue.objects.filter(
            series_id__in=list(series_meta),
            authority_hour__interval_start_utc__gte=warmup_start,
            authority_hour__interval_start_utc__lt=target_end,
        )
        .order_by("series_id", "authority_hour_id", "pk")
        .values_list("series_id", "authority_hour_id", "code")
    )
    for sid, hr_id, code in issue_rows.iterator(chunk_size=QUERY_BATCH_SIZE):
        _, utc_hr = hour_lookup[hr_id]
        issues_by_series[sid].setdefault(utc_hr, code)

    return selected_values, issues_by_series


def _load_weather_selections_and_proxies(
    authorities: dict[str, Authority],
    hour_lookup: dict[int, tuple[str, datetime]],
    hour_ids_by_auth: dict[str, dict[datetime, int]],
    expected_all_set: set[datetime],
    warmup_start: datetime,
    target_end: datetime,
) -> tuple[dict[str, dict[datetime, int]], dict[str, dict]]:
    stations_by_ghcnh = {
        st.ghcnh_id: st
        for st in WeatherStation.objects.filter(ghcnh_id__in=[s.ghcnh_id for s in STATIONS_13])
    }
    missing_stations = [s.icao for s in STATIONS_13 if s.ghcnh_id not in stations_by_ghcnh]
    _require(
        not missing_stations,
        "missing_weather_station",
        f"Missing required study WeatherStation rows: {', '.join(missing_stations)}.",
    )

    station_by_pk = {st.pk: s for s in STATIONS_13 for st in (stations_by_ghcnh[s.ghcnh_id],)}
    latest_weather: dict[tuple[int, datetime], tuple[str, int | None, int | None, str | None]] = {}
    weather_rows = (
        WeatherSelectionDecision.objects.filter(
            station_id__in=list(station_by_pk),
            interval_start_utc__gte=warmup_start,
            interval_start_utc__lt=target_end,
        )
        .order_by("station_id", "interval_start_utc", "sequence")
        .values_list(
            "station_id",
            "interval_start_utc",
            "outcome",
            "candidate_id",
            "candidate__temperature_tenths_c",
            "candidate__source_record__import_run__status",
        )
    )
    for st_pk, interval_start, outcome, cand_id, temp_tenths, run_status in weather_rows.iterator(chunk_size=QUERY_BATCH_SIZE):
        latest_weather[(st_pk, interval_start.astimezone(UTC))] = (outcome, cand_id, temp_tenths, run_status)

    station_selected_tenths: dict[str, dict[datetime, int]] = {s.icao: {} for s in STATIONS_13}
    for st_spec in STATIONS_13:
        st_pk = stations_by_ghcnh[st_spec.ghcnh_id].pk
        seen_hours: set[datetime] = set()
        for utc_hr in expected_all_set:
            entry = latest_weather.get((st_pk, utc_hr))
            _require(
                entry is not None,
                "missing_weather_decision",
                f"Missing WeatherSelectionDecision for {st_spec.icao} at {_iso_z(utc_hr)}.",
            )
            seen_hours.add(utc_hr)
            outcome, cand_id, temp_tenths, run_status = entry
            _require(
                outcome in ("selected", "excluded"),
                "unresolved_weather_selection",
                f"Unresolved WeatherSelectionDecision for {st_spec.icao} at {_iso_z(utc_hr)}.",
            )
            if outcome == "selected":
                _require(
                    cand_id is not None and type(temp_tenths) is int and run_status == ImportRun.Status.SUCCEEDED,
                    "invalid_weather_selection",
                    f"Selected weather decision for {st_spec.icao} at {_iso_z(utc_hr)} lacks succeeded integer tenths C.",
                )
                station_selected_tenths[st_spec.icao][utc_hr] = temp_tenths

    proxy_data_by_auth: dict[str, dict] = {}
    for auth_code in AUTHORITIES:
        spec = STUDY_PROXY_SPECS[auth_code]
        definition = WeatherProxyDefinition.objects.filter(
            authority=authorities[auth_code],
            version=spec["version"],
            start_utc=warmup_start,
            end_utc=target_end,
        ).first()
        _require(
            definition is not None,
            "missing_weather_proxy_definition",
            f"Missing WeatherProxyDefinition for {auth_code} ({spec['version']}).",
        )
        _require(
            definition.primary_count == spec["primary_count"] and definition.minimum_stations == spec["minimum_stations"],
            "invalid_weather_proxy_definition",
            f"WeatherProxyDefinition bounds disagree for {auth_code}.",
        )
        member_icaos = tuple(
            WeatherProxyMembership.objects.filter(definition=definition)
            .order_by("ordinal")
            .values_list("icao", flat=True)
        )
        _require(
            member_icaos == spec["primaries"] and spec["backup"] not in member_icaos,
            "invalid_weather_proxy_membership",
            f"WeatherProxyMembership for {auth_code} must contain only {spec['primaries']} (backup {spec['backup']} excluded).",
        )
        run = WeatherProxyRun.objects.filter(definition=definition).order_by("-created_at", "-pk").first()
        _require(run is not None, "missing_weather_proxy_run", f"Missing WeatherProxyRun for {auth_code}.")

        proxy_c_by_hr: dict[datetime, Fraction | None] = {}
        contrib_by_hr: dict[datetime, int] = {}
        awh_rows = (
            AuthorityWeatherHour.objects.filter(run=run)
            .values_list(
                "authority_hour_id", "contributor_count", "temperature_numerator",
                "temperature_denominator", "exclusion_reason",
            )
        )
        seen_awh_hours: set[datetime] = set()
        for hr_id, c_count, t_num, t_den, ex_reason in awh_rows.iterator(chunk_size=QUERY_BATCH_SIZE):
            hr_auth, utc_hr = hour_lookup[hr_id]
            _require(hr_auth == auth_code, "invalid_weather_proxy_run", f"Foreign AuthorityHour linked in {auth_code} proxy run.")
            seen_awh_hours.add(utc_hr)
            expected_temps = [
                station_selected_tenths[icao][utc_hr]
                for icao in spec["primaries"]
                if utc_hr in station_selected_tenths[icao]
            ]
            expected_val = proxy_value(
                expected_temps,
                primary_count=spec["primary_count"],
                minimum_stations=spec["minimum_stations"],
            )
            _require(
                (c_count, t_num, t_den, ex_reason) == (
                    expected_val["contributor_count"],
                    expected_val["temperature_numerator"],
                    expected_val["temperature_denominator"],
                    expected_val["exclusion_reason"],
                ),
                "stale_weather_proxy_run",
                f"AuthorityWeatherHour for {auth_code} at {_iso_z(utc_hr)} disagrees with latest reviewed weather selections.",
            )
            contrib_by_hr[utc_hr] = c_count
            proxy_c_by_hr[utc_hr] = Fraction(t_num, t_den) if t_num is not None else None

        _require(
            seen_awh_hours == expected_all_set,
            "incomplete_weather_proxy_run",
            f"AuthorityWeatherHour coverage incomplete for {auth_code} proxy run {run.pk}.",
        )
        proxy_data_by_auth[auth_code] = {
            "definition_id": definition.pk,
            "run_id": run.pk,
            "input_sha256": run.input_sha256,
            "primaries": list(spec["primaries"]),
            "backup": spec["backup"],
            "primary_count": spec["primary_count"],
            "minimum_stations": spec["minimum_stations"],
            "proxy_c_by_hr": proxy_c_by_hr,
            "contrib_by_hr": contrib_by_hr,
        }

    return station_selected_tenths, proxy_data_by_auth


def _month_buckets(target_hours: Sequence[datetime]) -> dict[str, list[datetime]]:
    buckets: dict[str, list[datetime]] = defaultdict(list)
    for instant in target_hours:
        utc_hr = instant.astimezone(UTC)
        buckets[f"{utc_hr.year:04d}-{utc_hr.month:02d}"].append(utc_hr)
    return dict(sorted(buckets.items()))


def _contiguous_windows(hours_subset: Sequence[datetime]) -> list[dict]:
    """Group contiguous UTC hours (even short structural absence runs) cleanly."""
    if not hours_subset:
        return []
    one_hour = timedelta(hours=1)
    ordered = sorted(h.astimezone(UTC) for h in hours_subset)
    windows: list[dict] = []
    start = prev = ordered[0]
    for cur in ordered[1:]:
        if cur - prev == one_hour:
            prev = cur
        else:
            windows.append({
                "start_utc": _iso_z(start),
                "end_utc": _iso_z(prev),
                "end_exclusive_utc": _iso_z(prev + one_hour),
                "hours": int((prev - start).total_seconds() // 3600) + 1,
            })
            start = prev = cur
    windows.append({
        "start_utc": _iso_z(start),
        "end_utc": _iso_z(prev),
        "end_exclusive_utc": _iso_z(prev + one_hour),
        "hours": int((prev - start).total_seconds() // 3600) + 1,
    })
    return windows


def evaluate_study_quality(
    *,
    target_start: datetime = TARGET_START,
    target_end: datetime = TARGET_END,
    warmup_start: datetime = WARMUP_START,
    enforce_full_year: bool = True,
    verify_study_runs: bool = True,
) -> dict:
    """Compute complete read-only ADR-0009 study quality metrics, gaps, residuals, and backup sensitivity."""
    warmup_hours, target_hours = _check_window_bounds(warmup_start, target_start, target_end, enforce_full_year)
    expected_warmup_set = set(warmup_hours)
    expected_target_set = set(target_hours)
    expected_all_set = expected_warmup_set | expected_target_set
    month_buckets = _month_buckets(target_hours)

    import_run_counts = _verify_database_prerequisites(verify_study_runs)
    authorities, hour_lookup, hour_ids_by_auth, join_check = _load_authorities_and_spine(
        warmup_hours, target_hours, warmup_start.astimezone(UTC), target_end.astimezone(UTC),
    )
    series_meta, series_by_key = _load_study_series(authorities, enforce_full_year)
    selected_values, issues_by_series = _load_electricity_selections_and_issues(
        series_meta, hour_lookup, warmup_start.astimezone(UTC), target_end.astimezone(UTC),
    )
    station_selected_tenths, proxy_data_by_auth = _load_weather_selections_and_proxies(
        authorities, hour_lookup, hour_ids_by_auth, expected_all_set,
        warmup_start.astimezone(UTC), target_end.astimezone(UTC),
    )

    failed_gates: list[dict] = []
    all_gaps_gt_24h: list[dict] = []

    def record_gate(category: str, auth_code: str, target: str, scope: str, gate: dict, detail: str) -> dict:
        if not gate["passed"]:
            failed_gates.append({
                "category": category,
                "authority": auth_code,
                "target": target,
                "scope": scope,
                "observed": gate["observed"],
                "expected": gate["expected"],
                "coverage_pct": gate["coverage_pct"],
                "threshold_pct": gate["threshold_pct"],
                "detail": detail,
            })
        return gate

    def record_gaps(category: str, auth_code: str, target: str, gaps: list[dict]) -> list[dict]:
        for gap in gaps:
            all_gaps_gt_24h.append({
                "category": category,
                "authority": auth_code,
                "target": target,
                **gap,
            })
        return gaps

    # 1. Core balance (D, DF, NG, TI) + Paired coverage + Warm-up accounting
    core_balance: dict[str, dict] = {}
    warmup_summary: dict[str, dict] = {}
    demand_anomalies_by_auth: dict[str, dict] = {}
    warmup_anomalies_by_auth: dict[str, dict] = {}
    residuals_by_auth: dict[str, dict] = {}
    fuel_report_by_auth: dict[str, dict] = {}
    fuel_sums_by_auth: dict[str, dict] = {}
    bilateral_report_by_auth: dict[str, dict] = {}
    bilateral_sums_by_auth: dict[str, dict] = {}

    family_specs = (
        ("D", SeriesDefinition.Family.DEMAND, "D", ADR0009_THRESHOLDS["demand_annual_pct"], ADR0009_THRESHOLDS["demand_monthly_pct"]),
        ("DF", SeriesDefinition.Family.PUBLISHED_FORECAST, "DF", ADR0009_THRESHOLDS["forecast_annual_pct"], ADR0009_THRESHOLDS["forecast_monthly_pct"]),
        ("NG", SeriesDefinition.Family.AGGREGATE_GENERATION, "NG", None, None),
        ("TI", SeriesDefinition.Family.TOTAL_INTERCHANGE, "TI", None, None),
    )

    for auth_code in AUTHORITIES:
        core_series_vals: dict[str, dict[datetime, int]] = {}
        auth_core: dict[str, dict] = {}
        for label, family, product, annual_thresh, monthly_thresh in family_specs:
            sid = series_by_key[(auth_code, family, product, "")]
            all_vals = selected_values[sid]
            core_series_vals[label] = {hr: val for hr, val in all_vals.items() if hr in expected_target_set}
            present_target = set(core_series_vals[label])
            annual_info = (
                record_gate(
                    f"core_{label}", auth_code, f"{auth_code} {label}", "annual",
                    evaluate_gate(len(present_target), len(target_hours), annual_thresh),
                    f"{auth_code} {label} annual coverage below {annual_thresh}%",
                )
                if annual_thresh is not None else {
                    "observed": len(present_target),
                    "expected": len(target_hours),
                    "missing": len(target_hours) - len(present_target),
                    "coverage_pct": round(float(Fraction(len(present_target) * 100, len(target_hours))), 2),
                }
            )
            monthly_info: dict[str, dict] = {}
            for month_key, month_hrs in month_buckets.items():
                obs_m = sum(1 for hr in month_hrs if hr in present_target)
                if monthly_thresh is not None:
                    monthly_info[month_key] = record_gate(
                        f"core_{label}", auth_code, f"{auth_code} {label}", month_key,
                        evaluate_gate(obs_m, len(month_hrs), monthly_thresh),
                        f"{auth_code} {label} {month_key} coverage below {monthly_thresh}%",
                    )
                else:
                    monthly_info[month_key] = {
                        "observed": obs_m,
                        "expected": len(month_hrs),
                        "missing": len(month_hrs) - obs_m,
                        "coverage_pct": round(float(Fraction(obs_m * 100, len(month_hrs))), 2),
                    }
            gaps = record_gaps("electricity_core", auth_code, f"{auth_code}:{label}", find_contiguous_gaps(target_hours, present_target))
            auth_core[label] = {
                "annual": annual_info,
                "monthly": monthly_info,
                "gaps_gt_24h": gaps,
            }

        # Paired D+DF and D+DF+Weather coverage (diagnostic for Phase 3 & preview for Phase 4 conditional gate)
        d_target = set(core_series_vals["D"])
        df_target = set(core_series_vals["DF"])
        proxy_usable_target = {
            hr for hr in target_hours if proxy_data_by_auth[auth_code]["proxy_c_by_hr"].get(hr) is not None
        }
        paired_d_df = d_target & df_target
        paired_d_df_weather = paired_d_df & proxy_usable_target
        auth_core["paired_d_df"] = {
            "annual": {
                "observed": len(paired_d_df),
                "expected": len(target_hours),
                "missing": len(target_hours) - len(paired_d_df),
                "coverage_pct": round(float(Fraction(len(paired_d_df) * 100, len(target_hours))), 2),
            },
            "monthly": {
                m_key: {
                    "observed": sum(1 for hr in m_hrs if hr in paired_d_df),
                    "expected": len(m_hrs),
                    "coverage_pct": round(float(Fraction(sum(1 for hr in m_hrs if hr in paired_d_df) * 100, len(m_hrs))), 2),
                }
                for m_key, m_hrs in month_buckets.items()
            },
        }
        auth_core["paired_d_df_weather"] = {
            "annual": {
                "observed": len(paired_d_df_weather),
                "expected": len(target_hours),
                "missing": len(target_hours) - len(paired_d_df_weather),
                "coverage_pct": round(float(Fraction(len(paired_d_df_weather) * 100, len(target_hours))), 2),
            },
            "monthly": {
                m_key: {
                    "observed": sum(1 for hr in m_hrs if hr in paired_d_df_weather),
                    "expected": len(m_hrs),
                    "coverage_pct": round(float(Fraction(sum(1 for hr in m_hrs if hr in paired_d_df_weather) * 100, len(m_hrs))), 2),
                }
                for m_key, m_hrs in month_buckets.items()
            },
        }
        core_balance[auth_code] = auth_core

        # Demand stale-run & outlier diagnostics (ADR-0064, post-selection, read-only)
        target_anom = detect_demand_anomalies([(hr, core_series_vals["D"].get(hr)) for hr in target_hours])
        reasons_by_hr = target_anom["reasons_by_hour"]
        enriched_outliers = []
        for item in target_anom["outliers"]:
            utc_hr = datetime.fromisoformat(item["interval_start_utc"].replace("Z", "+00:00")).astimezone(UTC)
            ng_val = core_series_vals["NG"].get(utc_hr)
            ti_val = core_series_vals["TI"].get(utc_hr)
            resid_val = (item["value_mw"] - (ng_val - ti_val)) if (ng_val is not None and ti_val is not None) else None
            enriched_outliers.append({
                **item,
                "forecast_mw": core_series_vals["DF"].get(utc_hr),
                "ng_mw": ng_val,
                "ti_mw": ti_val,
                "accounting_residual_mw": resid_val,
            })

        monthly_flagged: dict[str, dict] = {}
        for m_key, m_hrs in month_buckets.items():
            obs_m = sum(1 for hr in m_hrs if hr in d_target)
            flagged_m = sum(1 for hr in m_hrs if hr in reasons_by_hr)
            stale_m = sum(1 for hr in m_hrs if "demand_stale_run" in reasons_by_hr.get(hr, ()))
            outlier_m = sum(1 for hr in m_hrs if "demand_outlier" in reasons_by_hr.get(hr, ()))
            clean_obs_m = obs_m - flagged_m
            m_gate = evaluate_gate(clean_obs_m, len(m_hrs), ADR0009_THRESHOLDS["demand_monthly_pct"])
            monthly_flagged[m_key] = {
                "raw_observed": obs_m,
                "flagged_hours": flagged_m,
                "stale_run_hours": stale_m,
                "outlier_hours": outlier_m,
                "clean_observed": clean_obs_m,
                "expected": len(m_hrs),
                "clean_coverage_pct": m_gate["coverage_pct"],
                "clean_gate_95_passed": m_gate["passed"],
            }

        clean_d_annual = evaluate_gate(
            len(d_target) - target_anom["flagged_hours"],
            len(target_hours),
            ADR0009_THRESHOLDS["demand_annual_pct"],
        )
        demand_anomalies_by_auth[auth_code] = {
            "policy": target_anom["policy"],
            "min_stale_run_hours": target_anom["min_stale_run_hours"],
            "observed_hours": target_anom["observed_hours"],
            "flagged_hours": target_anom["flagged_hours"],
            "stale_run_count": target_anom["stale_run_count"],
            "stale_run_hours": target_anom["stale_run_hours"],
            "max_stale_run_hours": target_anom["max_stale_run_hours"],
            "outlier_hours": target_anom["outlier_hours"],
            "tukey_fence": target_anom["tukey_fence"],
            "stale_runs": target_anom["stale_runs"],
            "outliers": enriched_outliers,
            "raw_d_annual": auth_core["D"]["annual"],
            "clean_d_annual": clean_d_annual,
            "monthly": monthly_flagged,
        }

        d_sid = series_by_key[(auth_code, SeriesDefinition.Family.DEMAND, "D", "")]
        warmup_d_vals = {hr: val for hr, val in selected_values[d_sid].items() if hr in expected_warmup_set}
        warmup_anom = detect_demand_anomalies([(hr, warmup_d_vals.get(hr)) for hr in warmup_hours])
        warmup_anomalies_by_auth[auth_code] = {
            "observed_hours": warmup_anom["observed_hours"],
            "flagged_hours": warmup_anom["flagged_hours"],
            "stale_run_count": warmup_anom["stale_run_count"],
            "stale_run_hours": warmup_anom["stale_run_hours"],
            "outlier_hours": warmup_anom["outlier_hours"],
        }

        # Accounting residual: EIA-930 TI is net exports, so Demand approx equals NG - TI -> D - (NG - TI).
        residual_values = [
            core_series_vals["D"][hr] - (core_series_vals["NG"][hr] - core_series_vals["TI"][hr])
            for hr in target_hours
            if hr in core_series_vals["D"] and hr in core_series_vals["NG"] and hr in core_series_vals["TI"]
        ]
        residuals_by_auth[auth_code] = {
            "formula": "D - (NG - TI)",
            "ti_convention": "EIA-930 Total Interchange represents net exports (D - NG + TI).",
            "paired_hours": len(residual_values),
            "summary": summarize_residuals(residual_values),
        }

        # 2. Fuel generation by authority
        fuel_series_ids = sorted(
            (
                (prod, sid)
                for (a_code, fam, prod, _), sid in series_by_key.items()
                if a_code == auth_code and fam == SeriesDefinition.Family.FUEL_GENERATION
            ),
            key=lambda item: FUEL_GENERATION_PRODUCTS.index(item[0]) if item[0] in FUEL_GENERATION_PRODUCTS else 999,
        )
        fuel_by_hr: dict[datetime, dict[str, int]] = defaultdict(dict)
        active_fuels: dict[str, dict] = {}
        structural_non_reporting_fuels: list[str] = []
        fuel_valid_total = 0

        for prod, sid in fuel_series_ids:
            vals_target = {hr: val for hr, val in selected_values[sid].items() if hr in expected_target_set}
            present_hrs = set(vals_target)
            target_issues = {hr: code for hr, code in issues_by_series[sid].items() if hr in expected_target_set}
            blank_count = sum(
                1 for hr, code in target_issues.items()
                if hr not in present_hrs and code == QualityIssue.Code.MISSING
            )
            if not present_hrs and blank_count == len(target_hours):
                structural_non_reporting_fuels.append(prod)
                continue
            fuel_valid_total += len(present_hrs)
            for hr, val in vals_target.items():
                fuel_by_hr[hr][prod] = val
            gate = record_gate(
                "fuel_generation", auth_code, f"{auth_code} {prod}", "annual",
                evaluate_gate(len(present_hrs), len(target_hours), ADR0009_THRESHOLDS["fuel_annual_pct"]),
                f"Active fuel series {auth_code} {prod} annual coverage below {ADR0009_THRESHOLDS['fuel_annual_pct']}%",
            )
            gaps = record_gaps("fuel_generation", auth_code, f"{auth_code}:{prod}", find_contiguous_gaps(target_hours, present_hrs))
            active_fuels[prod] = {
                **gate,
                "reported_blank_hours": blank_count,
                "gaps_gt_24h": gaps,
            }

        fuel_report_by_auth[auth_code] = {
            "total_series": len(fuel_series_ids),
            "active_series_count": len(active_fuels),
            "structurally_non_reporting_count": len(structural_non_reporting_fuels),
            "structurally_non_reporting_series": structural_non_reporting_fuels,
            "valid_observations": fuel_valid_total,
            "active_series": active_fuels,
        }
        fuel_sums_by_auth[auth_code] = summarize_component_sums(
            core_series_vals["NG"], fuel_by_hr, list(active_fuels.keys()),
        )

        # 3. Bilateral interchange by authority
        bi_series_ids = sorted(
            (cp, sid)
            for (a_code, fam, _, cp), sid in series_by_key.items()
            if a_code == auth_code and fam == SeriesDefinition.Family.BILATERAL_INTERCHANGE
        )
        bi_by_hr: dict[datetime, dict[str, int]] = defaultdict(dict)
        bi_series_reports: dict[str, dict] = {}
        bi_valid_total = 0

        for cp, sid in bi_series_ids:
            vals_target = {hr: val for hr, val in selected_values[sid].items() if hr in expected_target_set}
            present_selected = set(vals_target)
            target_issues = {hr: code for hr, code in issues_by_series[sid].items() if hr in expected_target_set}
            source_present_hours = present_selected | set(target_issues)
            blank_or_rejected_hours = sum(1 for hr in target_issues if hr not in present_selected)
            absent_source_hours = [hr for hr in target_hours if hr not in source_present_hours]
            for hr, val in vals_target.items():
                bi_by_hr[hr][cp] = val
            bi_valid_total += len(present_selected)

            # Evaluate >= 95% over source-present hours AND also record full-year 8,760 denominator for clarity.
            eligible_gate = record_gate(
                "bilateral_interchange", auth_code, f"{auth_code}-{cp}", "annual_source_present",
                evaluate_gate(len(present_selected), len(source_present_hours), ADR0009_THRESHOLDS["bilateral_annual_pct"]),
                f"Bilateral series {auth_code}-{cp} below {ADR0009_THRESHOLDS['bilateral_annual_pct']}% of source-present hours",
            )
            full_year_gate = evaluate_gate(len(present_selected), len(target_hours), ADR0009_THRESHOLDS["bilateral_annual_pct"])
            # Flag >24h missing gaps across source-present hours so pre-June SIKE non-existence is not conflated with outage.
            present_spine = [hr for hr in target_hours if hr in source_present_hours]
            gaps = record_gaps("bilateral_interchange", auth_code, f"{auth_code}-{cp}", find_contiguous_gaps(present_spine, present_selected))
            structural_windows = _contiguous_windows(absent_source_hours)
            bi_series_reports[cp] = {
                "observed": len(present_selected),
                "expected_full_year": len(target_hours),
                "source_present_hours": len(source_present_hours),
                "reported_blank_hours": blank_or_rejected_hours,
                "absent_source_hours": len(absent_source_hours),
                "full_year_coverage_pct": full_year_gate["coverage_pct"],
                "eligible_coverage_pct": eligible_gate["coverage_pct"],
                "threshold_pct": eligible_gate["threshold_pct"],
                "passed": eligible_gate["passed"],
                "structural_absence_windows": structural_windows,
                "gaps_gt_24h": gaps,
            }

        bilateral_report_by_auth[auth_code] = {
            "counterparty_count": len(bi_series_ids),
            "valid_observations": bi_valid_total,
            "counterparties": bi_series_reports,
        }
        bilateral_sums_by_auth[auth_code] = summarize_component_sums(
            core_series_vals["TI"], bi_by_hr, [cp for cp, _ in bi_series_ids],
        )

        # Warm-up summary (Dec 2024 separated cleanly from 2025 target gates)
        warmup_fuel_obs = sum(
            1 for _, sid in fuel_series_ids for hr in selected_values[sid] if hr in expected_warmup_set
        )
        warmup_bi_obs = sum(
            1 for _, sid in bi_series_ids for hr in selected_values[sid] if hr in expected_warmup_set
        )
        warmup_summary[auth_code] = {
            "expected_hours": len(warmup_hours),
            "D": sum(1 for hr in selected_values[series_by_key[(auth_code, SeriesDefinition.Family.DEMAND, "D", "")]] if hr in expected_warmup_set),
            "DF": sum(1 for hr in selected_values[series_by_key[(auth_code, SeriesDefinition.Family.PUBLISHED_FORECAST, "DF", "")]] if hr in expected_warmup_set),
            "NG": sum(1 for hr in selected_values[series_by_key[(auth_code, SeriesDefinition.Family.AGGREGATE_GENERATION, "NG", "")]] if hr in expected_warmup_set),
            "TI": sum(1 for hr in selected_values[series_by_key[(auth_code, SeriesDefinition.Family.TOTAL_INTERCHANGE, "TI", "")]] if hr in expected_warmup_set),
            "fuel_valid_observations": warmup_fuel_obs,
            "bilateral_valid_observations": warmup_bi_obs,
            "weather_composite_usable_hours": sum(
                1 for hr in warmup_hours if proxy_data_by_auth[auth_code]["proxy_c_by_hr"].get(hr) is not None
            ),
        }

    # 4. NOAA Weather Stations (10 primary + 3 backup) & 3 Regional Composites + Backup Sensitivity
    weather_stations_report: dict[str, dict] = {}
    for st_spec in STATIONS_13:
        st_target = {hr: val for hr, val in station_selected_tenths[st_spec.icao].items() if hr in expected_target_set}
        st_warmup = {hr: val for hr, val in station_selected_tenths[st_spec.icao].items() if hr in expected_warmup_set}
        present_target = set(st_target)
        is_primary = st_spec.role == "primary"

        annual_raw = evaluate_gate(len(present_target), len(target_hours), ADR0009_THRESHOLDS["weather_station_annual_pct"])
        if is_primary:
            record_gate(
                "weather_station_primary", st_spec.authority, f"{st_spec.icao} ({st_spec.ghcnh_id})", "annual",
                annual_raw, f"Primary station {st_spec.icao} annual coverage below {ADR0009_THRESHOLDS['weather_station_annual_pct']}%",
            )
        monthly_info: dict[str, dict] = {}
        for m_key, m_hrs in month_buckets.items():
            obs_m = sum(1 for hr in m_hrs if hr in present_target)
            m_gate = evaluate_gate(obs_m, len(m_hrs), ADR0009_THRESHOLDS["weather_station_monthly_pct"])
            if is_primary:
                record_gate(
                    "weather_station_primary", st_spec.authority, f"{st_spec.icao} ({st_spec.ghcnh_id})", m_key,
                    m_gate, f"Primary station {st_spec.icao} {m_key} coverage below {ADR0009_THRESHOLDS['weather_station_monthly_pct']}%",
                )
            monthly_info[m_key] = m_gate
        gaps = find_contiguous_gaps(target_hours, present_target)
        if is_primary:
            record_gaps("weather_station_primary", st_spec.authority, st_spec.icao, gaps)
        weather_stations_report[st_spec.icao] = {
            "icao": st_spec.icao,
            "ghcnh_id": st_spec.ghcnh_id,
            "authority": st_spec.authority,
            "role": st_spec.role,
            "warmup_selected_hours": len(st_warmup),
            "annual": annual_raw,
            "monthly": monthly_info,
            "gaps_gt_24h": gaps,
        }

    weather_composites_report: dict[str, dict] = {}
    backup_sensitivity_report: dict[str, dict] = {}
    station_by_icao = {s.icao: s for s in STATIONS_13}

    for auth_code in AUTHORITIES:
        pdata = proxy_data_by_auth[auth_code]
        usable_target = {hr for hr in target_hours if pdata["proxy_c_by_hr"].get(hr) is not None}
        comp_gate = record_gate(
            "weather_composite", auth_code, f"{auth_code} primary composite", "annual",
            evaluate_gate(len(usable_target), len(target_hours), ADR0009_THRESHOLDS["weather_composite_annual_pct"]),
            f"{auth_code} regional weather composite annual coverage below {ADR0009_THRESHOLDS['weather_composite_annual_pct']}%",
        )
        contrib_dist = Counter(str(pdata["contrib_by_hr"][hr]) for hr in target_hours)
        renormalized_hours = sum(
            1 for hr in usable_target if pdata["contrib_by_hr"][hr] < pdata["primary_count"]
        )
        gaps = record_gaps("weather_composite", auth_code, f"{auth_code}:composite", find_contiguous_gaps(target_hours, usable_target))
        weather_composites_report[auth_code] = {
            "definition_id": pdata["definition_id"],
            "run_id": pdata["run_id"],
            "primaries": pdata["primaries"],
            "backup_excluded": pdata["backup"],
            "primary_count": pdata["primary_count"],
            "minimum_stations": pdata["minimum_stations"],
            "annual": comp_gate,
            "monthly": {
                m_key: {
                    "observed": sum(1 for hr in m_hrs if hr in usable_target),
                    "expected": len(m_hrs),
                    "coverage_pct": round(float(Fraction(sum(1 for hr in m_hrs if hr in usable_target) * 100, len(m_hrs))), 2),
                }
                for m_key, m_hrs in month_buckets.items()
            },
            "contributor_count_distribution": dict(sorted(contrib_dist.items())),
            "renormalized_hours": renormalized_hours,
            "insufficient_primaries_hours": len(target_hours) - len(usable_target),
            "gaps_gt_24h": gaps,
        }

        backup_icao = pdata["backup"]
        backup_spec = station_by_icao[backup_icao]
        backup_target_tenths = {
            hr: val for hr, val in station_selected_tenths[backup_icao].items() if hr in expected_target_set
        }
        backup_sensitivity_report[auth_code] = summarize_backup_sensitivity(
            target_hours,
            {hr: pdata["proxy_c_by_hr"][hr] for hr in target_hours},
            {hr: pdata["contrib_by_hr"][hr] for hr in target_hours},
            backup_target_tenths,
            primary_count=pdata["primary_count"],
            minimum_stations=pdata["minimum_stations"],
            backup_icao=backup_icao,
            backup_ghcnh_id=backup_spec.ghcnh_id,
        )

    all_gaps_gt_24h.sort(key=lambda item: (item["category"], item["authority"], item["target"], item["start_utc"]))

    return {
        "schema_version": SCHEMA_VERSION,
        "window": {
            "warmup_start_utc": _iso_z(warmup_start),
            "target_start_utc": _iso_z(target_start),
            "target_end_exclusive_utc": _iso_z(target_end),
            "enforce_full_year": enforce_full_year,
        },
        "thresholds": ADR0009_THRESHOLDS,
        "conditional_regression_sample_gate_status": "deferred_to_phase4_pr43_pr44",
        "import_runs_verified": import_run_counts,
        "join_multiplicity_check": join_check,
        "warmup_dec_2024": warmup_summary,
        "core_balance": core_balance,
        "fuel_generation": {
            "total_valid_observations": sum(v["valid_observations"] for v in fuel_report_by_auth.values()),
            "by_authority": fuel_report_by_auth,
        },
        "bilateral_interchange": {
            "total_valid_observations": sum(v["valid_observations"] for v in bilateral_report_by_auth.values()),
            "by_authority": bilateral_report_by_auth,
        },
        "weather": {
            "stations": weather_stations_report,
            "composites": weather_composites_report,
        },
        "accounting_residuals": residuals_by_auth,
        "component_sums": {
            "fuel_sum_vs_ng": fuel_sums_by_auth,
            "bilateral_sum_vs_ti": bilateral_sums_by_auth,
        },
        "backup_station_sensitivity": backup_sensitivity_report,
        "demand_anomalies": {
            "policy": DEMAND_QUALITY_POLICY,
            "min_stale_run_hours": DEFAULT_MIN_STALE_RUN_HOURS,
            "total_flagged_hours": sum(v["flagged_hours"] for v in demand_anomalies_by_auth.values()),
            "total_stale_run_count": sum(v["stale_run_count"] for v in demand_anomalies_by_auth.values()),
            "total_stale_run_hours": sum(v["stale_run_hours"] for v in demand_anomalies_by_auth.values()),
            "total_outlier_hours": sum(v["outlier_hours"] for v in demand_anomalies_by_auth.values()),
            "by_authority": demand_anomalies_by_auth,
            "warmup_dec_2024": warmup_anomalies_by_auth,
        },
        "gaps_gt_24h": all_gaps_gt_24h,
        "failed_gates": failed_gates,
        "all_gates_passed": len(failed_gates) == 0,
    }


def render_ingestion_summary_markdown(report: dict) -> str:
    """Render deterministic ADR-0009 Markdown summary from evaluate_study_quality output."""
    lines: list[str] = []
    win = report["window"]
    join_check = report["join_multiplicity_check"]
    status_label = "PASSED (all evaluated gates satisfied)" if report["all_gates_passed"] else f"FAILED ({len(report['failed_gates'])} gate failure(s) disclosed)"

    lines.append("# GridForecast Full-Study Ingestion & ADR-0009 Quality Summary")
    lines.append("")
    lines.append(f"- **Schema Version:** `{report['schema_version']}`")
    lines.append(f"- **Target Study Window:** `{win['target_start_utc']}` to `{win['target_end_exclusive_utc']}` (`{join_check['target_authority_hours']:,}` expected authority-hours = `{join_check['per_authority_target_hours']:,}` x 3 authorities)")
    lines.append(f"- **Warm-Up Window (Separated):** `{win['warmup_start_utc']}` to `{win['target_start_utc']}` (`{join_check['warmup_authority_hours']:,}` expected authority-hours = `{join_check['per_authority_warmup_hours']:,}` x 3 authorities)")
    lines.append(f"- **Overall ADR-0009 Gate Status:** **{status_label}**")
    lines.append(f"- **Join Multiplicity Check:** Verified `zero_duplication_verified={join_check['zero_duplication_verified']}` (`{join_check['target_authority_hours']:,}` target hours across 83 EIA series and 13 weather stations with zero row fan-out)")
    lines.append("- **Conditional Regression Sample Gate (>= 90% Monthly):** Explicitly **deferred to Phase 4 (PR #43 / PR #44)** where the 48h grid / 24h weather availability ledger and lagged predictors are materialized; raw paired `D+DF` and `D+DF+Weather` coverage are reported below.")
    da = report.get("demand_anomalies", {})
    if da:
        lines.append(
            f"- **Reported-Demand Anomaly Diagnostics (ADR-0064):** Flagged **{da.get('total_flagged_hours', 0):,}** target hours "
            f"(`{da.get('total_stale_run_count', 0)}` contiguous stale runs `>={da.get('min_stale_run_hours', 6)}h` totaling "
            f"`{da.get('total_stale_run_hours', 0):,}` hrs; `{da.get('total_outlier_hours', 0):,}` outlier hrs) without altering raw `SourceRecord` or `SelectionDecision` rows."
        )
    lines.append("")

    # 1. Executive Failed Gates
    lines.append("## 1. ADR-0009 Failed Gates Inventory")
    lines.append("")
    if not report["failed_gates"]:
        lines.append("All evaluated ADR-0009 coverage gates passed.")
    else:
        lines.append("| Category | Authority | Series / Station | Scope | Observed / Expected | Coverage % | Threshold % | Detail |")
        lines.append("|---|---|---|---|---:|---:|---:|---|")
        for g in report["failed_gates"]:
            cov = f"{g['coverage_pct']:.2f}%" if g["coverage_pct"] is not None else "N/A"
            lines.append(
                f"| `{g['category']}` | {g['authority']} | {g['target']} | `{g['scope']}` | "
                f"{g['observed']:,} / {g['expected']:,} | {cov} | {g['threshold_pct']:.2f}% | {g['detail']} |"
            )
    lines.append("")

    # 2. Spine & Warm-Up Reconciliation
    lines.append("## 2. Authority-Hour Spine & Warm-Up Reconciliation (Dec 2024 vs 2025 Target)")
    lines.append("")
    lines.append("| Authority | Warm-Up Hours (Dec 2024) | Warm-Up D | Warm-Up DF | Warm-Up NG | Warm-Up TI | Warm-Up Fuel Obs | Warm-Up Bilateral Obs | Warm-Up Composite Weather | Target 2025 Expected Hours |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for auth in AUTHORITIES:
        w = report["warmup_dec_2024"][auth]
        lines.append(
            f"| {auth} | {w['expected_hours']:,} | {w['D']:,} | {w['DF']:,} | {w['NG']:,} | {w['TI']:,} | "
            f"{w['fuel_valid_observations']:,} | {w['bilateral_valid_observations']:,} | "
            f"{w['weather_composite_usable_hours']:,} | {join_check['per_authority_target_hours']:,} |"
        )
    lines.append("")

    # 3. Core Balance Coverage (Annual & Monthly)
    lines.append("## 3. Core Balance Coverage (`D`, `DF`, `NG`, `TI`, Paired Samples — 2025 Target)")
    lines.append("")
    lines.append("| Authority | D (Gate >=99%) | DF (Gate >=99%) | NG (Diagnostic) | TI (Diagnostic) | Paired D+DF | Paired D+DF+Weather |")
    lines.append("|---|---|---|---|---|---|---|")
    for auth in AUTHORITIES:
        c = report["core_balance"][auth]
        d_s = f"{c['D']['annual']['observed']:,}/{c['D']['annual']['expected']:,} ({c['D']['annual']['coverage_pct']:.2f}%, {'PASS' if c['D']['annual']['passed'] else 'FAIL'})"
        df_s = f"{c['DF']['annual']['observed']:,}/{c['DF']['annual']['expected']:,} ({c['DF']['annual']['coverage_pct']:.2f}%, {'PASS' if c['DF']['annual']['passed'] else 'FAIL'})"
        ng_s = f"{c['NG']['annual']['observed']:,}/{c['NG']['annual']['expected']:,} ({c['NG']['annual']['coverage_pct']:.2f}%)"
        ti_s = f"{c['TI']['annual']['observed']:,}/{c['TI']['annual']['expected']:,} ({c['TI']['annual']['coverage_pct']:.2f}%)"
        p_s = f"{c['paired_d_df']['annual']['observed']:,}/{c['paired_d_df']['annual']['expected']:,} ({c['paired_d_df']['annual']['coverage_pct']:.2f}%)"
        pw_s = f"{c['paired_d_df_weather']['annual']['observed']:,}/{c['paired_d_df_weather']['annual']['expected']:,} ({c['paired_d_df_weather']['annual']['coverage_pct']:.2f}%)"
        lines.append(f"| {auth} | {d_s} | {df_s} | {ng_s} | {ti_s} | {p_s} | {pw_s} |")
    lines.append("")

    lines.append("### Monthly `D` and `DF` Coverage (ADR-0009 Monthly Gate >= 95%)")
    lines.append("")
    lines.append("| Month | SWPP D | SWPP DF | MISO D | MISO DF | ERCO D | ERCO DF |")
    lines.append("|---|---|---|---|---|---|---|")
    all_months = sorted(report["core_balance"]["SWPP"]["D"]["monthly"].keys())
    for m_key in all_months:
        cells = []
        for auth in AUTHORITIES:
            for prod in ("D", "DF"):
                m = report["core_balance"][auth][prod]["monthly"][m_key]
                flag = "PASS" if m["passed"] else "**FAIL**"
                cells.append(f"{m['observed']}/{m['expected']} ({m['coverage_pct']:.2f}% {flag})")
        lines.append(f"| `{m_key}` | {' | '.join(cells)} |")
    lines.append("")

    # 4. Fuel Generation
    fuel = report["fuel_generation"]
    lines.append(f"## 4. Generation by Fuel (`{fuel['total_valid_observations']:,}` Valid 2025 Observations)")
    lines.append("")
    lines.append("All-blank fuel columns in EIA-930 (`0` valid observations and `QualityIssue.Code.MISSING` on every hour) are classified as **structurally non-reporting** and separated from missing-observation gate failures on active series (`>= 95%` annual threshold).")
    lines.append("")
    lines.append("| Authority | Total Fuel Series | Active Series | Structurally Non-Reporting Series | 2025 Valid Fuel Obs | Active Gate Failures (<95%) |")
    lines.append("|---|---:|---:|---:|---:|---|")
    for auth in AUTHORITIES:
        fa = fuel["by_authority"][auth]
        fails = [f"{p} ({d['observed']:,}/{d['expected']:,} = {d['coverage_pct']:.2f}%)" for p, d in fa["active_series"].items() if not d["passed"]]
        fail_str = ", ".join(fails) if fails else "None"
        snr_str = ", ".join(fa["structurally_non_reporting_series"])
        lines.append(
            f"| {auth} | {fa['total_series']} | {fa['active_series_count']} | "
            f"{fa['structurally_non_reporting_count']} (`{snr_str}`) | {fa['valid_observations']:,} | {fail_str} |"
        )
    lines.append("")

    # 5. Bilateral Interchange
    bi = report["bilateral_interchange"]
    lines.append(f"## 5. Bilateral Interchange (`{bi['total_valid_observations']:,}` Valid 2025 Observations)")
    lines.append("")
    lines.append("Pre-June 2025 `SIKE` non-existence in EIA-930 six-month CSVs (`absent_source_hour`) is tracked separately from reported blanks within source-present hours; ADR-0009 `>= 95%` gates evaluate valid observations over source-present hours while full-year `/ 8,760` percentages remain disclosed beside them.")
    lines.append("")
    lines.append("| Authority | Counterparty | Valid Obs | Reported Blanks | Absent Source Hrs | Source-Present Hrs | Eligible % (>=95%) | Full-Year % | Status |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---|")
    for auth in AUTHORITIES:
        ba = bi["by_authority"][auth]
        for cp, d in sorted(ba["counterparties"].items()):
            elig_s = f"{d['eligible_coverage_pct']:.2f}%" if d["eligible_coverage_pct"] is not None else "N/A"
            fy_s = f"{d['full_year_coverage_pct']:.2f}%" if d["full_year_coverage_pct"] is not None else "N/A"
            st = "PASS" if d["passed"] else "**FAIL**"
            lines.append(
                f"| {auth} | `{cp}` | {d['observed']:,} | {d['reported_blank_hours']:,} | {d['absent_source_hours']:,} | "
                f"{d['source_present_hours']:,} | {elig_s} | {fy_s} | {st} |"
            )
    lines.append("")

    # 6. Weather Stations & Composites
    lines.append("## 6. NOAA Weather Stations & Regional Composites (2025 Target)")
    lines.append("")
    lines.append("### Regional Primary Composites (ADR-0009 Annual Gate >= 98%)")
    lines.append("")
    lines.append("| Authority | Primaries (Min Required) | Excluded Backup | Usable / Expected | Coverage % | Gate Status | Renormalized Hrs | Insufficient Primaries Hrs |")
    lines.append("|---|---|---|---|---:|---|---:|---:|")
    for auth in AUTHORITIES:
        wc = report["weather"]["composites"][auth]
        st = "PASS" if wc["annual"]["passed"] else "**FAIL**"
        lines.append(
            f"| {auth} | {', '.join(wc['primaries'])} ({wc['minimum_stations']}/{wc['primary_count']}) | `{wc['backup_excluded']}` | "
            f"{wc['annual']['observed']:,} / {wc['annual']['expected']:,} | {wc['annual']['coverage_pct']:.2f}% | {st} | "
            f"{wc['renormalized_hours']:,} | {wc['insufficient_primaries_hours']:,} |"
        )
    lines.append("")

    lines.append("### Station Coverage (10 Primary Stations Gated >=95% Annual / >=90% Monthly; 3 Backups Informational)")
    lines.append("")
    lines.append("| Station | GHCNh ID | Authority | Role | Warm-Up Selected | 2025 Annual Observed / Expected | Annual % | Lowest 2025 Month | Station Gate Status |")
    lines.append("|---|---|---|---|---:|---:|---:|---|---|")
    for st_spec in STATIONS_13:
        ws = report["weather"]["stations"][st_spec.icao]
        worst_m, worst_data = min(
            ws["monthly"].items(),
            key=lambda kv: (kv[1]["coverage_pct"] if kv[1]["coverage_pct"] is not None else -1.0, kv[0]),
        )
        failed_months = [m for m, md in ws["monthly"].items() if not md["passed"]]
        if ws["role"] != "primary":
            st_label = "Backup (Informational)"
        elif not ws["annual"]["passed"] or failed_months:
            st_label = f"**FAIL** (months <90%: {', '.join(failed_months) or 'none'})"
        else:
            st_label = "PASS"
        lines.append(
            f"| `{ws['icao']}` | `{ws['ghcnh_id']}` | {ws['authority']} | {ws['role']} | {ws['warmup_selected_hours']:,} | "
            f"{ws['annual']['observed']:,} / {ws['annual']['expected']:,} | {ws['annual']['coverage_pct']:.2f}% | "
            f"`{worst_m}` ({worst_data['coverage_pct']:.2f}%) | {st_label} |"
        )
    lines.append("")

    # 7. Contiguous Gaps > 24h
    lines.append("## 7. Contiguous Missing-Data Gaps Strictly Exceeding 24 UTC Hours (> 24h)")
    lines.append("")
    if not report["gaps_gt_24h"]:
        lines.append("No contiguous gaps strictly greater than 24 UTC hours detected.")
    else:
        lines.append("| Category | Authority | Target Series / Station | Gap Start (UTC) | Last Missing Hour (UTC) | Resume Exclusive (UTC) | Missing Hours |")
        lines.append("|---|---|---|---|---|---|---:|")
        for gap in report["gaps_gt_24h"]:
            lines.append(
                f"| `{gap['category']}` | {gap['authority']} | `{gap['target']}` | "
                f"`{gap['start_utc']}` | `{gap['end_utc']}` | `{gap['end_exclusive_utc']}` | {gap['hours']:,} |"
            )
    lines.append("")

    # 8. Accounting Residuals & Partial Component Sums
    lines.append("## 8. Accounting Residuals & Partial Component Sums")
    lines.append("")
    lines.append("In EIA-930 `BALANCE` reports, `Total Interchange (TI)` represents net exports (`Demand ~ Net Generation - Total Interchange`), so the accounting balance residual is signed `D - (NG - TI)` (`= D - NG + TI`). Missing fuel or bilateral observations are never zero-filled.")
    lines.append("")
    lines.append("### Balance Accounting Residual: `D - (NG - TI)` (MW)")
    lines.append("")
    lines.append("| Authority | Paired Hours | Zero Residual Hrs | Min (MW) | Median (MW) | Mean (MW) | Median Abs (MW) | P95 Abs (MW) | Max Abs (MW) | Max (MW) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for auth in AUTHORITIES:
        r = report["accounting_residuals"][auth]["summary"]
        lines.append(
            f"| {auth} | {r['count']:,} | {r['zero_count']:,} | {r['min_mw']} | {r['median_mw']} | {r['mean_mw']} | "
            f"{r['median_abs_mw']} | {r['p95_abs_mw']} | {r['max_abs_mw']} | {r['max_mw']} |"
        )
    lines.append("")

    lines.append("### Partial Component Sums: `sum(fuel) - NG` and `sum(bilateral) - TI`")
    lines.append("")
    lines.append("| Comparison | Authority | Aggregate Hrs | Complete-Active Hrs | Complete Median Abs Diff (MW) | Partial Hrs | Partial Median Abs Diff (MW) | Zero-Component Hrs |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for comp_key, label in (("fuel_sum_vs_ng", "Fuel Sum vs NG"), ("bilateral_sum_vs_ti", "Bilateral Sum vs TI")):
        for auth in AUTHORITIES:
            cs = report["component_sums"][comp_key][auth]
            c_med = cs["complete_diff"]["median_abs_mw"] if cs["complete_diff"]["count"] else "N/A"
            p_med = cs["partial_diff"]["median_abs_mw"] if cs["partial_diff"]["count"] else "N/A"
            lines.append(
                f"| {label} | {auth} | {cs['aggregate_hours']:,} | {cs['complete_hours']:,} | {c_med} | "
                f"{cs['partial_hours']:,} | {p_med} | {cs['zero_component_hours']:,} |"
            )
    lines.append("")

    # 9. Backup-Station Sensitivity
    lines.append("## 9. Read-Only Backup-Station Sensitivity (`KAMA`, `KIND`, `KAUS`)")
    lines.append("")
    lines.append("Backup stations remain strictly excluded from `WeatherProxyMembership` and `AuthorityWeatherHour`. This diagnostic measures backup coverage during primary composite missing hours and overlapping-hour temperature differences (`backup - primary`).")
    lines.append("")
    lines.append("| Authority | Backup ICAO (`GHCNh`) | Backup Annual Coverage | Primary Composite Missing Hrs | Backup Available During Gaps | Gap Hrs Recoverable w/ Backup | Unrecoverable Even w/ Backup | Overlap Hrs | Mean Diff (C) | Median Abs Diff (C) | P95 Abs Diff (C) | Max Abs Diff (C) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for auth in AUTHORITIES:
        b = report["backup_station_sensitivity"][auth]
        lines.append(
            f"| {auth} | `{b['backup_icao']}` (`{b['backup_ghcnh_id']}`) | {b['backup_selected_hours']:,}/{b['expected_hours']:,} ({b['backup_annual_pct']:.2f}%) | "
            f"{b['primary_missing_hours']:,} | {b['backup_available_during_primary_missing_hours']:,} | "
            f"{b['recoverable_hours_with_backup']:,} | {b['unrecoverable_hours_even_with_backup']:,} | "
            f"{b['overlap_hours']:,} | {b['mean_diff_c']} | {b['median_abs_diff_c']} | {b['p95_abs_diff_c']} | {b['max_abs_diff_c']} |"
        )
    lines.append("")

    # 10. Reported-Demand Stale-Run & Outlier Diagnostics (ADR-0064)
    da = report.get("demand_anomalies")
    if da:
        lines.append(f"## 10. Reported-Demand Stale-Run & Outlier Diagnostics (ADR-0064, `{da['policy']}`)")
        lines.append("")
        lines.append(
            f"Post-selection diagnostics detect contiguous `>={da['min_stale_run_hours']}h` identical reported-demand (`D`) runs "
            "and exact Tukey extreme (`[Q1 - 3*IQR, Q3 + 3*IQR]`) or non-positive (`D <= 0`) outliers without mutating raw source or selection records."
        )
        lines.append("")
        lines.append("| Authority | Stale Runs (>=6h) | Stale Hours | Max Run (h) | Outliers | Total Flagged Hrs | Raw D Annual | Clean D Annual | Warm-Up Flagged |")
        lines.append("|---|---:|---:|---:|---:|---:|---|---|---:|")
        for auth in AUTHORITIES:
            ad = da["by_authority"][auth]
            wu = da["warmup_dec_2024"][auth]
            raw_a = ad["raw_d_annual"]
            cln_a = ad["clean_d_annual"]
            lines.append(
                f"| {auth} | {ad['stale_run_count']:,} | {ad['stale_run_hours']:,} | {ad['max_stale_run_hours']:,} | "
                f"{ad['outlier_hours']:,} | {ad['flagged_hours']:,} | "
                f"{raw_a['observed']:,}/{raw_a['expected']:,} ({raw_a['coverage_pct']:.2f}%) | "
                f"{cln_a['observed']:,}/{cln_a['expected']:,} ({cln_a['coverage_pct']:.2f}%) | {wu['flagged_hours']:,} |"
            )
        lines.append("")

        all_stale_runs = [
            (auth, run)
            for auth in AUTHORITIES
            for run in da["by_authority"][auth]["stale_runs"]
        ]
        if all_stale_runs:
            lines.append("### Contiguous Repeated-Value Demand Runs (`>= 6` UTC Hours)")
            lines.append("")
            lines.append("| Authority | Start (UTC) | Last Hour (UTC) | End Exclusive (UTC) | Hours | Repeated D (MW) |")
            lines.append("|---|---|---|---|---:|---:|")
            for auth, run in all_stale_runs:
                lines.append(
                    f"| {auth} | `{run['start_utc']}` | `{run['end_utc']}` | `{run['end_exclusive_utc']}` | "
                    f"{run['hours']:,} | {run['value_mw']:,} |"
                )
            lines.append("")

        all_outliers = [
            (auth, item, da["by_authority"][auth]["tukey_fence"])
            for auth in AUTHORITIES
            for item in da["by_authority"][auth]["outliers"]
        ]
        if all_outliers:
            lines.append("### Extreme Demand Outliers (`D <= 0` or Outside `[Q1 - 3*IQR, Q3 + 3*IQR]`)")
            lines.append("")
            lines.append("| Authority | UTC Hour | D (MW) | DF (MW) | NG (MW) | TI (MW) | D - (NG - TI) | Trigger | Tukey Fence [Lower, Upper] (MW) |")
            lines.append("|---|---|---:|---:|---:|---:|---:|---|---|")
            for auth, item, fence in all_outliers:
                if fence:
                    lo = round(fence["lower_mw"]["numerator"] / fence["lower_mw"]["denominator"], 2)
                    hi = round(fence["upper_mw"]["numerator"] / fence["upper_mw"]["denominator"], 2)
                    fence_str = f"[{lo:,.2f}, {hi:,.2f}]"
                else:
                    fence_str = "N/A"
                df_s = f"{item['forecast_mw']:,}" if item["forecast_mw"] is not None else "N/A"
                ng_s = f"{item['ng_mw']:,}" if item["ng_mw"] is not None else "N/A"
                ti_s = f"{item['ti_mw']:,}" if item["ti_mw"] is not None else "N/A"
                res_s = f"{item['accounting_residual_mw']:,}" if item["accounting_residual_mw"] is not None else "N/A"
                lines.append(
                    f"| {auth} | `{item['interval_start_utc']}` | {item['value_mw']:,} | {df_s} | {ng_s} | {ti_s} | {res_s} | `{item['trigger']}` | {fence_str} |"
                )
            lines.append("")

        flagged_months = [
            (auth, m_key, m_info)
            for auth in AUTHORITIES
            for m_key, m_info in sorted(da["by_authority"][auth]["monthly"].items())
            if m_info["flagged_hours"] > 0
        ]
        if flagged_months:
            lines.append("### Monthly Clean-Demand Coverage (Months with Flagged Hours)")
            lines.append("")
            lines.append("| Authority | UTC Month | Raw D | Flagged Hrs (Stale / Outlier) | Clean D | Clean % | >=95% Reference |")
            lines.append("|---|---|---:|---|---:|---:|---|")
            for auth, m_key, m_info in flagged_months:
                ref_status = "PASS" if m_info["clean_gate_95_passed"] else "Below 95%"
                lines.append(
                    f"| {auth} | `{m_key}` | {m_info['raw_observed']}/{m_info['expected']} | "
                    f"{m_info['flagged_hours']} ({m_info['stale_run_hours']} / {m_info['outlier_hours']}) | "
                    f"{m_info['clean_observed']}/{m_info['expected']} | {m_info['clean_coverage_pct']:.2f}% | {ref_status} |"
                )
            lines.append("")

    # 11. Honest Caveats
    lines.append("## 11. Honest Limitations & Analytical Scope Caveats")
    lines.append("")
    lines.append("1. **Failed gates remain failures:** Passing ingestion/selection checks does not waive ADR-0009 thresholds; `ERCO` December 2025 `D`/`DF` (`93.55%`), `ERCO` `FUEL_UES` (`94.86%`), `SWPP` bilateral interchange (`738h` December outage + `SIKE`), `MISO-SIKE` (`0.47%`), and `KMAF` October 2025 (`83.47%`) are explicitly retained and surfaced alongside downstream metrics.")
    lines.append("2. **Zero fabrication or interpolation:** Missing EIA values retain `QualityIssue(MISSING)` / `absent_source_hour`, insufficient-primary weather hours retain `NULL`, and partial component sums exclude unreported contributors without zero-fill.")
    lines.append("3. **Regional airport proxies:** NOAA composite temperatures represent reviewed equal-weight point observations across selected airport stations (`KOKC`/`KICT`/`KOMA`, `KMSP`/`KDTW`/`KMSY`, `KDFW`/`KIAH`/`KSAT`/`KMAF`), not balancing-authority-wide meteorological exposure or historical forecasts.")
    lines.append("4. **Retrospective archive status:** Archived EIA-930 observations and forecasts may incorporate post-publication revisions and lack verified historical forecast issue timestamps.")
    lines.append("")
    return "\n".join(lines)
