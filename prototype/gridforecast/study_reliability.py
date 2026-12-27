"""Full-study 2025 three-authority reliability persistence and query engine (ADR-0057)."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
import hashlib
import heapq
from itertools import batched
import json
import re

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import connection, transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Abs, Coalesce
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.demand_quality import (
    DEFAULT_MIN_STALE_RUN_HOURS, DEMAND_ANOMALY_REASONS, DEMAND_QUALITY_POLICY,
    detect_demand_anomalies,
)
from gridforecast.ingestion.eia_study import AUTHORITIES, TARGET_END, TARGET_START, WARMUP_START
from gridforecast.ingestion.eia_study_demand import (
    DEVELOPMENT_PARSERS,
    PARSER_NAME as STUDY_DEMAND_PARSER,
)
from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.ingestion.noaa_study_import import PARSER_NAME as STUDY_NOAA_PARSER
from gridforecast.models import (
    AnalysisHour, AnalysisRun, Authority, AuthorityHour, AuthorityWeatherHour, DemandObservation,
    ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition,
    SourceArtifact, WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun,
    WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.analysis import (
    ANALYSIS_SEASONS, MONTH_TO_SEASON, TEMP_REGIMES, classify_hour_calendar, classify_temp_regime,
)
from gridforecast.models.provenance import sha256_validator
from gridforecast.models.revisions import _valid_evidence_snapshot
from gridforecast.models.weather_review import valid_weather_evidence
from gridforecast.weather_proxies import STUDY_PROXY_SPECS, proxy_value, proxy_version_for_authority


STUDY_ALGORITHM = "study-2025-paired-errors-v2"
STUDY_CONFIG_SCHEMA = "gridforecast-study-reliability-config-v2"
STUDY_INPUT_SCHEMA = "gridforecast-study-reliability-input-v1"
STUDY_RESULT_SCHEMA = "gridforecast-study-reliability-result-v2"
STUDY_BATCH_SIZE = 5000
VALID_MONTHS = tuple(f"2025-{month:02d}" for month in range(1, 13))
STUDY_DATE_MIN = date(2025, 1, 1)
STUDY_DATE_MAX = date(2025, 12, 31)
SAMPLE_MODES = ("available", "common")
DEMAND_QUALITY_MODES = ("clean", "all", "flagged")
DEFAULT_DEMAND_QUALITY = "clean"
STUDY_REQUIRED_PARSERS = (STUDY_DEMAND_PARSER, STUDY_NOAA_PARSER)
API_RELIABILITY_REQUIRED_PARSERS = ("eia930-api-v2-region", "noaa-ghcnh-http-v1")
STUDY_PRODUCTS = (
    ("D", SeriesDefinition.Family.DEMAND, DemandObservation, "demand_candidate_id"),
    ("DF", SeriesDefinition.Family.PUBLISHED_FORECAST, PublishedForecastObservation, "forecast_candidate_id"),
)
ADR0009_RELIABILITY_THRESHOLDS = {
    "demand_annual_pct": 99,
    "demand_monthly_pct": 95,
    "forecast_annual_pct": 99,
    "forecast_monthly_pct": 95,
    "weather_composite_annual_pct": 98,
    "weather_station_annual_pct": 95,
    "weather_station_monthly_pct": 90,
}
STUDY_CAVEATS = (
    "Retrospective comparison of currently archived EIA-930 published forecasts; historical issue timestamps and release vintages are unverified.",
    "Observed NOAA station combinations are unweighted airport temperature proxies, not balancing-authority-wide meteorological exposure or historical forecasts.",
    "Winter season combines January, February, and December within calendar year 2025 (non-contiguous); cross-authority common hours intersect exact UTC interval starts.",
    "Failed ADR-0009 coverage gates (including ERCO Dec 2025 D/DF at 93.55% and KMAF Oct 2025 at 83.47%) remain explicitly retained without interpolation or exclusion waivers.",
    "Reported-demand stale runs (>=6 identical consecutive hours) and Tukey 3*IQR / non-positive outliers are flagged on AnalysisHour (ADR-0064), excluded by default (demand_quality=clean), and inspectable via demand_quality=all or flagged.",
)
SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
MONTH_RE = re.compile(r"\A2025-(0[1-9]|1[0-2])\Z")
ANY_MONTH_RE = re.compile(r"\A\d{4}-(0[1-9]|1[0-2])\Z")
DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
LOCAL_HOUR_RE = re.compile(r"\A[0-9]{1,2}\Z")


def _hash_canonical(hasher, payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _fraction(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator}


class AnalysisError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, message, code="invalid_evidence"):
    if not condition:
        raise AnalysisError(code, message)


def _same(left, right):
    return configuration_identity({"value": left})[0] == configuration_identity({"value": right})[0]


def _keys(value, names):
    _require(isinstance(value, dict) and set(value) == set(names), "Unexpected evidence object schema.")


def _integer(value, *, minimum=None):
    _require(type(value) is int and (minimum is None or value >= minimum), "Expected a plain integer in its allowed range.")


def _instant(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _authority(value):
    return {"id": value.pk, "code": value.code, "name": value.name, "operating_clock": value.operating_clock}


def _series(value):
    return {"id": value.pk, "family": value.family, "product": value.product,
            "units": value.units, "description": value.description}


def _validate_sample(sample, count):
    _keys(sample, ("count", "error_sum_mw", "absolute_error_sum_mw", "absolute_actual_sum_mw",
                   "mae_mw", "bias_mw", "wape_percent", "metric_reason", "wape_reason"))
    for field in ("count", "error_sum_mw", "absolute_error_sum_mw", "absolute_actual_sum_mw"):
        _integer(sample[field], minimum=None if field == "error_sum_mw" else 0)
    _require(sample["count"] == count and abs(sample["error_sum_mw"]) <= sample["absolute_error_sum_mw"],
             "Sample count/statistic shape disagrees.")
    n, absolute, denominator = sample["count"], sample["absolute_error_sum_mw"], sample["absolute_actual_sum_mw"]
    expected = {"mae_mw": _fraction(absolute, n) if n else None,
                "bias_mw": _fraction(sample["error_sum_mw"], n) if n else None,
                "wape_percent": _fraction(100 * absolute, denominator) if n and denominator else None,
                "metric_reason": "" if n else "no_eligible_pairs",
                "wape_reason": "no_eligible_pairs" if not n else "" if denominator else "zero_actual_denominator"}
    _require(all(_same(sample[k], v) for k, v in expected.items()), "Metric fractions/reasons disagree with retained statistics.")
    _require(n > 0 or sample["error_sum_mw"] == absolute == denominator == 0, "Empty sample has nonempty statistics.")


def summarize_pairs_from_sums(count, error_sum_mw, absolute_error_sum_mw, absolute_actual_sum_mw):
    """Build exact integer sufficient statistics and rational fractions with zero binary floats."""
    _integer(count, minimum=0)
    _integer(error_sum_mw)
    _integer(absolute_error_sum_mw, minimum=0)
    _integer(absolute_actual_sum_mw, minimum=0)
    return {
        "count": count,
        "error_sum_mw": error_sum_mw,
        "absolute_error_sum_mw": absolute_error_sum_mw,
        "absolute_actual_sum_mw": absolute_actual_sum_mw,
        "mae_mw": _fraction(absolute_error_sum_mw, count) if count else None,
        "bias_mw": _fraction(error_sum_mw, count) if count else None,
        "wape_percent": _fraction(100 * absolute_error_sum_mw, absolute_actual_sum_mw)
        if count and absolute_actual_sum_mw else None,
        "metric_reason": "" if count else "no_eligible_pairs",
        "wape_reason": "no_eligible_pairs" if not count else "" if absolute_actual_sum_mw else "zero_actual_denominator",
    }


def exact_gate(observed, expected, threshold_pct):
    """Exact rational coverage gate evaluation using float-free JSON objects."""
    _integer(observed, minimum=0)
    _integer(expected, minimum=0)
    _integer(threshold_pct, minimum=0)
    if expected <= 0:
        return {
            "observed": observed,
            "expected": expected,
            "missing": 0,
            "coverage_percent": None,
            "threshold_pct": threshold_pct,
            "passed": False,
        }
    return {
        "observed": observed,
        "expected": expected,
        "missing": expected - observed,
        "coverage_percent": _fraction(100 * observed, expected),
        "threshold_pct": threshold_pct,
        "passed": observed * 100 >= threshold_pct * expected,
    }


def _resolve_authorities(authorities):
    if authorities is None:
        return AUTHORITIES
    if isinstance(authorities, str):
        authorities = AUTHORITIES if authorities == "all" else (authorities,)
    resolved = tuple(authorities)
    unknown = [a for a in resolved if a not in AUTHORITIES]
    _require(bool(resolved) and not unknown, f"Unsupported authority selection: {', '.join(unknown) or 'none'}.", "invalid_authority")
    return tuple(a for a in AUTHORITIES if a in set(resolved))


def _check_target_window(target_start, target_end, *, enforce_full_year):
    for label, instant in (("target_start", target_start), ("target_end", target_end)):
        _require(isinstance(instant, datetime) and not is_naive(instant), f"{label} must be a timezone-aware datetime.", "invalid_window")
        utc_val = instant.astimezone(UTC)
        _require(
            utc_val.minute == 0 and utc_val.second == 0 and utc_val.microsecond == 0,
            f"{label} must align on an exact whole UTC hour.",
            "invalid_window",
        )
    start_utc = target_start.astimezone(UTC)
    end_utc = target_end.astimezone(UTC)
    _require(start_utc < end_utc, "Target window requires target_start < target_end.", "invalid_window")
    if enforce_full_year:
        _require(
            start_utc == TARGET_START and end_utc == TARGET_END,
            "Full-study reliability requires [2025-01-01T00:00:00Z, 2026-01-01T00:00:00Z).",
            "invalid_window",
        )
    return start_utc, end_utc


def study_analysis_configuration(
    authority_code,
    *,
    target_start=TARGET_START,
    target_end=TARGET_END,
    enforce_full_year=True,
):
    _require(authority_code in AUTHORITIES, f"Unsupported authority: {authority_code}.", "invalid_authority")
    start_utc, end_utc = _check_target_window(target_start, target_end, enforce_full_year=enforce_full_year)
    operating_clock = Authority.OperatingClock.FIXED_EST if authority_code == "MISO" else Authority.OperatingClock.CENTRAL
    return {
        "schema_version": STUDY_CONFIG_SCHEMA,
        "scope": {
            "authority": authority_code,
            "start_utc": _instant(start_utc),
            "end_exclusive_utc": _instant(end_utc),
        },
        "enforce_full_year": bool(enforce_full_year),
        "operating_clock": operating_clock,
        "algorithm_version": STUDY_ALGORITHM,
        "input_schema": STUDY_INPUT_SCHEMA,
        "result_schema": STUDY_RESULT_SCHEMA,
        "error_sign": "forecast_minus_actual",
        "metric_units": {"mae": "MW", "bias": "MW", "wape": "percent"},
        "quality_policy": "reviewed-conflict-selected-source-or-key-issues-v1",
        "demand_quality_policy": DEMAND_QUALITY_POLICY,
        "demand_stale_run_min_hours": DEFAULT_MIN_STALE_RUN_HOURS,
        "sample_policy": "paired-and-weather-matched-v1",
        "temp_regime_policy": "exact-rational-0c-18c-v1",
        "season_policy": "meteorological-calendar-month-v1",
        "wape_denominator": "sum_absolute_actual",
    }


def _verify_study_database(*, verify_study_runs, required_parsers=STUDY_REQUIRED_PARSERS):
    _require(
        not ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists(),
        "Development slice ImportRuns detected; run full-study reliability against config.study_settings.",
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
            f"All required study ImportRuns must have status='succeeded'; found {non_succeeded[0]}." if non_succeeded else "",
            "incomplete_or_failed_import",
        )
        for parser in parsers:
            _require(
                ImportRun.objects.filter(parser_name=parser, status=ImportRun.Status.SUCCEEDED).exists(),
                f"Missing succeeded ImportRun for required study parser {parser!r}.",
                "missing_study_import",
            )


def _weather_identity(weather_run):
    return {
        "run_id": weather_run.pk,
        "definition_id": weather_run.definition_id,
        "input_sha256": weather_run.input_sha256,
        "definition_sha256": weather_run.definition.configuration_sha256,
    }


def _load_authority_and_series(authority_code):
    authority = Authority.objects.filter(code=authority_code).first()
    _require(authority is not None, f"Missing Authority row for {authority_code}.", "missing_authority")
    authority.full_clean()
    series = {}
    for product, family, _, _ in STUDY_PRODUCTS:
        item = SeriesDefinition.objects.filter(authority=authority, product=product, family=family, units="MW").first()
        _require(item is not None, f"Missing {authority_code} {product} series.", "missing_series")
        item.full_clean()
        series[product] = item
    return authority, series


def _load_target_spine(authority, start_utc, end_utc):
    total_hours = int((end_utc - start_utc).total_seconds() // 3600)
    expected = [start_utc + timedelta(hours=i) for i in range(total_hours)]
    hours = list(
        AuthorityHour.objects.filter(
            authority=authority,
            interval_start_utc__gte=start_utc,
            interval_start_utc__lt=end_utc,
        )
        .order_by("interval_start_utc")
        .values_list("pk", "interval_start_utc")
    )
    actual_instants = [iv.astimezone(UTC) for _, iv in hours]
    _require(
        actual_instants == expected,
        f"Incomplete {authority.code} AuthorityHour spine for target window ({len(hours)}/{total_hours}).",
        "incomplete_spine",
    )
    hour_by_id = {pk: iv.astimezone(UTC) for pk, iv in hours}
    return hours, hour_by_id


def _load_weather_proxy_definition_and_run(
    authority, start_utc, end_utc, *, enforce_full_year, proxy_version_prefix=None,
):
    spec = STUDY_PROXY_SPECS[authority.code]
    version = proxy_version_for_authority(authority.code, version_prefix=proxy_version_prefix)
    defn_qs = WeatherProxyDefinition.objects.filter(authority=authority, version=version)
    if enforce_full_year:
        defn_qs = defn_qs.filter(start_utc=WARMUP_START, end_utc=TARGET_END)
    else:
        defn_qs = defn_qs.filter(start_utc__lte=start_utc, end_utc__gte=end_utc).order_by("-pk")
    definition = defn_qs.first()
    _require(definition is not None, f"Missing WeatherProxyDefinition for {authority.code}.", "weather_not_built")
    definition.full_clean()
    _require(
        definition.primary_count == spec["primary_count"] and definition.minimum_stations == spec["minimum_stations"],
        f"WeatherProxyDefinition bounds disagree for {authority.code}.",
        "weather_invalid_derived_evidence",
    )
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
    return definition, weather_run, spec


def _primary_station_map(authority_code, spec):
    spec_by_icao = {s.icao: s for s in STATIONS_13}
    stations = {
        st.ghcnh_id: st
        for st in WeatherStation.objects.filter(ghcnh_id__in=[spec_by_icao[icao].ghcnh_id for icao in spec["primaries"]])
    }
    ordered = []
    for icao in spec["primaries"]:
        st_spec = spec_by_icao[icao]
        st = stations.get(st_spec.ghcnh_id)
        _require(st is not None, f"Missing WeatherStation {icao} ({authority_code}).", "weather_missing_station")
        ordered.append((icao, st_spec.ghcnh_id, st))
    return ordered


def _compute_live_watermarks(series, station_pks, start_utc, end_utc):
    d_scope = {"series_id": series["D"].pk, "authority_hour__interval_start_utc__gte": start_utc, "authority_hour__interval_start_utc__lt": end_utc}
    df_scope = {"series_id": series["DF"].pk, "authority_hour__interval_start_utc__gte": start_utc, "authority_hour__interval_start_utc__lt": end_utc}
    both_scope = {"series_id__in": [series["D"].pk, series["DF"].pk], "authority_hour__interval_start_utc__gte": start_utc, "authority_hour__interval_start_utc__lt": end_utc}
    w_scope = {"station_id__in": station_pks, "interval_start_utc__gte": start_utc, "interval_start_utc__lt": end_utc}

    def agg(qs):
        res = qs.aggregate(count=Count("id"), max_id=Coalesce(Max("id"), 0))
        return {"count": int(res["count"]), "max_id": int(res["max_id"])}

    return {
        "demand_observations": agg(DemandObservation.objects.filter(**d_scope)),
        "forecast_observations": agg(PublishedForecastObservation.objects.filter(**df_scope)),
        "quality_issues": agg(QualityIssue.objects.filter(**both_scope)),
        "selection_decisions": agg(SelectionDecision.objects.filter(**both_scope)),
        "weather_decisions": agg(WeatherSelectionDecision.objects.filter(**w_scope)),
    }


def _provenance_summary(import_ids):
    if not import_ids:
        return [], {}
    runs = list(ImportRun.objects.filter(pk__in=import_ids).order_by("pk"))
    _require({r.pk for r in runs} == import_ids, "Missing source ImportRun referenced by evidence.", "invalid_evidence")
    parent_hashes = {r.configuration.get("parent_sha256") for r in runs if isinstance(r.configuration, dict)} - {None}
    if parent_hashes:
        parents = list(SourceArtifact.objects.filter(sha256__in=parent_hashes))
        _require({a.sha256 for a in parents} == parent_hashes, "Original parent artifact is missing.", "invalid_evidence")
        for parent in parents:
            parent.full_clean()
    artifact_ids = {r.artifact_id for r in runs}
    artifacts = list(SourceArtifact.objects.filter(pk__in=artifact_ids))
    _require({a.pk for a in artifacts} == artifact_ids, "Missing imported artifact.", "invalid_evidence")
    for item in [*runs, *artifacts]:
        item.full_clean()
    statuses = {r.pk: r.status for r in runs}
    imports_list = [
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
    return imports_list, statuses


def _gather_study_authority_inputs(
    authority_code,
    start_utc,
    end_utc,
    *,
    enforce_full_year,
    verify_study_runs,
    proxy_version_prefix=None,
    required_parsers=None,
):
    _verify_study_database(
        verify_study_runs=verify_study_runs,
        required_parsers=STUDY_REQUIRED_PARSERS if required_parsers is None else required_parsers,
    )
    authority, series = _load_authority_and_series(authority_code)
    hours, hour_by_id = _load_target_spine(authority, start_utc, end_utc)
    _, weather_run, weather_spec = _load_weather_proxy_definition_and_run(
        authority,
        start_utc,
        end_utc,
        enforce_full_year=enforce_full_year,
        proxy_version_prefix=proxy_version_prefix,
    )
    primary_stations = _primary_station_map(authority_code, weather_spec)
    station_pks = [st.pk for _, _, st in primary_stations]
    station_pk_to_icao = {st.pk: icao for icao, _, st in primary_stations}

    # Verify AuthorityWeatherHour rows 1-to-1 against latest reviewed primary-station WeatherSelectionDecisions.
    weather_rows = {}
    awh_qs = (
        AuthorityWeatherHour.objects.filter(
            run=weather_run,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .values_list("id", "authority_hour_id", "contributor_count", "temperature_numerator", "temperature_denominator", "exclusion_reason")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for awh_id, hr_id, contrib_cnt, t_num, t_den, ex_reason in awh_qs:
        _require(hr_id in hour_by_id and hr_id not in weather_rows, "Weather proxy join is invalid or duplicated.", "weather_graph_corrupt")
        weather_rows[hr_id] = {
            "id": awh_id,
            "contributor_count": contrib_cnt,
            "temperature_numerator": t_num,
            "temperature_denominator": t_den,
            "exclusion_reason": ex_reason,
        }
    _require(len(weather_rows) == len(hours), f"Weather proxy rows incomplete for {authority_code}.", "weather_graph_corrupt")

    weather_import_ids = set()
    latest_weather_decisions = {}
    w_count = 0
    w_max_id = 0
    w_qs = (
        WeatherSelectionDecision.objects.filter(
            station_id__in=station_pks,
            interval_start_utc__gte=start_utc,
            interval_start_utc__lt=end_utc,
        )
        .order_by("station_id", "interval_start_utc", "sequence")
        .values_list(
            "id", "station_id", "interval_start_utc", "sequence", "outcome", "candidate_id",
            "reviewed_evidence", "evidence_sha256", "review_report_sha256", "reviewer", "reason", "decided_at",
            "candidate__temperature_tenths_c", "candidate__source_record__import_run_id",
            "candidate__source_record__import_run__status",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for row in w_qs:
        (
            dec_id, st_id, iv_utc, seq, outcome, cand_id, rev_ev, ev_sha, rpt_sha,
            reviewer, reason, decided_at, temp_tenths, cand_import_id, cand_run_status,
        ) = row
        w_count += 1
        if dec_id > w_max_id:
            w_max_id = dec_id
        _require(
            seq > 0 and isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 120
            and isinstance(reason, str) and bool(reason.strip())
            and decided_at is not None and not is_naive(decided_at)
            and outcome in ("selected", "excluded", "unresolved")
            and valid_weather_evidence(rev_ev)
            and configuration_identity(rev_ev)[1] == ev_sha,
            "Malformed WeatherSelectionDecision encountered.",
            "weather_invalid_review",
        )
        if rpt_sha:
            _require(bool(SHA256_RE.fullmatch(rpt_sha)), "Invalid weather review_report_sha256.", "weather_invalid_review")
        utc_hr = iv_utc.astimezone(UTC)
        latest_weather_decisions[(st_id, utc_hr)] = (outcome, cand_id, temp_tenths, cand_run_status, cand_import_id)
        if cand_import_id is not None:
            weather_import_ids.add(cand_import_id)

    station_monthly_selected = {icao: Counter() for icao, _, _ in primary_stations}
    station_annual_selected = {icao: 0 for icao, _, _ in primary_stations}
    weather_hasher = hashlib.sha256(b"gridforecast-study-reliability-weather-v1\n")

    for hr_id, iv in hours:
        utc_hr = iv.astimezone(UTC)
        month_key = f"{utc_hr.year:04d}-{utc_hr.month:02d}"
        temps = []
        for icao, _, st in primary_stations:
            entry = latest_weather_decisions.get((st.pk, utc_hr))
            _require(entry is not None, f"Missing weather selection for {icao} at {_instant(utc_hr)}.", "weather_missing_review")
            outcome, cand_id, temp_tenths, cand_run_status, _ = entry
            _require(outcome in ("selected", "excluded"), f"Unresolved weather selection for {icao}.", "weather_unresolved_review")
            if outcome == "selected":
                _require(
                    cand_id is not None and type(temp_tenths) is int and cand_run_status == ImportRun.Status.SUCCEEDED,
                    f"Selected weather candidate invalid or import not succeeded for {icao}.",
                    "weather_invalid_review",
                )
                temps.append(temp_tenths)
                station_annual_selected[icao] += 1
                station_monthly_selected[icao][month_key] += 1
        expected_proxy = proxy_value(
            temps,
            primary_count=weather_spec["primary_count"],
            minimum_stations=weather_spec["minimum_stations"],
        )
        stored_proxy = weather_rows[hr_id]
        _require(
            (
                stored_proxy["contributor_count"],
                stored_proxy["temperature_numerator"],
                stored_proxy["temperature_denominator"],
                stored_proxy["exclusion_reason"],
            ) == (
                expected_proxy["contributor_count"],
                expected_proxy["temperature_numerator"],
                expected_proxy["temperature_denominator"],
                expected_proxy["exclusion_reason"],
            ),
            f"AuthorityWeatherHour disagrees with reviewed weather selections at {_instant(utc_hr)}.",
            "weather_stale_run",
        )
        _hash_canonical(weather_hasher, [
            _instant(utc_hr),
            stored_proxy["id"],
            stored_proxy["contributor_count"],
            stored_proxy["temperature_numerator"],
            stored_proxy["temperature_denominator"],
            stored_proxy["exclusion_reason"],
        ])

    # Load electricity D and DF candidates, validating raw_payload match immediately and discarding raw_payload.
    import_ids = set(weather_import_ids)
    candidates_by_key = defaultdict(list)
    cand_counts = {}
    cand_max_ids = {}
    for product, _, model, _ in STUDY_PRODUCTS:
        sid = series[product].pk
        cnt = 0
        max_id = 0
        qs = (
            model.objects.filter(
                series_id=sid,
                authority_hour__interval_start_utc__gte=start_utc,
                authority_hour__interval_start_utc__lt=end_utc,
            )
            .order_by("id")
            .values_list(
                "id", "authority_hour_id", "source_record_id", "source_value_field",
                "value_mw", "source_record__import_run_id", "source_record__raw_payload",
            )
            .iterator(chunk_size=STUDY_BATCH_SIZE)
        )
        for cand_id, hr_id, rec_id, field, value_mw, imp_id, raw_payload in qs:
            cnt += 1
            if cand_id > max_id:
                max_id = cand_id
            try:
                _require(
                    isinstance(raw_payload, dict)
                    and isinstance(field, str) and bool(field) and len(field) <= 128 and field == field.strip()
                    and field in raw_payload
                    and value_mw == parse_whole_mw(raw_payload[field]),
                    "Electricity candidate disagrees with its raw source.",
                    "invalid_evidence",
                )
            except MWValueError as error:
                raise AnalysisError("invalid_evidence", "Electricity candidate raw source is invalid.") from error
            _require(hr_id in hour_by_id, "Candidate linked outside target hour spine.", "invalid_evidence")
            import_ids.add(imp_id)
            candidates_by_key[(sid, hr_id)].append((cand_id, rec_id, imp_id, value_mw))
        cand_counts[product] = cnt
        cand_max_ids[product] = max_id

    issues_by_key = defaultdict(list)
    issue_code_counts = Counter()
    issue_count = 0
    issue_max_id = 0
    series_ids = [series["D"].pk, series["DF"].pk]
    iqs = (
        QualityIssue.objects.filter(
            series_id__in=series_ids,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("id")
        .values_list("id", "series_id", "authority_hour_id", "source_record_id", "code", "message", "created_at", "source_record__import_run_id")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    for q_id, sid, hr_id, rec_id, code, message, created_at, imp_id in iqs:
        issue_count += 1
        if q_id > issue_max_id:
            issue_max_id = q_id
        _require(
            code in QualityIssue.Code.values and isinstance(message, str) and bool(message.strip())
            and created_at is not None and not is_naive(created_at) and hr_id in hour_by_id,
            "Malformed electricity quality issue.",
            "invalid_evidence",
        )
        if imp_id is not None:
            import_ids.add(imp_id)
        issue_code_counts[code] += 1
        issues_by_key[(sid, hr_id)].append((q_id, rec_id, code))

    latest_decisions = {}
    decision_counts = Counter()
    decision_count_total = 0
    decision_max_id = 0
    dqs = (
        SelectionDecision.objects.filter(
            series_id__in=series_ids,
            authority_hour__interval_start_utc__gte=start_utc,
            authority_hour__interval_start_utc__lt=end_utc,
        )
        .order_by("series_id", "authority_hour_id", "sequence")
        .values_list(
            "id", "series_id", "authority_hour_id", "sequence", "outcome",
            "demand_candidate_id", "forecast_candidate_id",
            "reviewed_evidence", "reviewer", "reason", "decided_at",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    d_sid = series["D"].pk
    for dec_id, sid, hr_id, seq, outcome, d_cand_id, df_cand_id, rev_ev, reviewer, reason, decided_at in dqs:
        decision_count_total += 1
        if dec_id > decision_max_id:
            decision_max_id = dec_id
        is_d = sid == d_sid
        chosen_id, other_id = (d_cand_id, df_cand_id) if is_d else (df_cand_id, d_cand_id)
        _require(
            hr_id in hour_by_id
            and seq > 0
            and isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 120
            and isinstance(reason, str) and bool(reason.strip())
            and decided_at is not None and not is_naive(decided_at)
            and _valid_evidence_snapshot(rev_ev),
            "Malformed electricity review decision.",
            "invalid_evidence",
        )
        key = (sid, hr_id)
        cand_id_set = {c[0] for c in candidates_by_key[key]}
        if outcome == SelectionDecision.Outcome.SELECTED:
            _require(
                other_id is None and chosen_id in cand_id_set and chosen_id in rev_ev["candidate_ids"],
                "Electricity decision references a foreign or unreviewed candidate.",
                "invalid_evidence",
            )
        else:
            _require(
                outcome in ("excluded", "unresolved") and chosen_id is None and other_id is None,
                "Excluded or unresolved electricity decision cannot select a candidate.",
                "invalid_evidence",
            )
        decision_counts[key] += 1
        latest_decisions[key] = (dec_id, seq, outcome, chosen_id, rev_ev)

    imports_list, import_statuses = _provenance_summary(import_ids)

    electricity_hasher = hashlib.sha256(b"gridforecast-study-reliability-electricity-v1\n")
    hourly_hasher = hashlib.sha256(b"gridforecast-study-reliability-hourly-v2\n")

    hourly_specs = []
    paired_count = 0
    weather_matched_count = 0
    paired_sums = [0, 0, 0]  # error, abs_error, abs_actual
    wm_sums = [0, 0, 0]
    clean_paired_count = 0
    clean_wm_count = 0
    clean_paired_sums = [0, 0, 0]
    clean_wm_sums = [0, 0, 0]
    paired_flagged_count = 0
    monthly_flagged_counts = Counter()
    exclusion_counts = Counter()

    month_buckets = defaultdict(lambda: {"paired": [0, 0, 0, 0], "weather_matched": [0, 0, 0, 0]})
    season_buckets = defaultdict(lambda: {"paired": [0, 0, 0, 0], "weather_matched": [0, 0, 0, 0]})
    local_hour_buckets = defaultdict(lambda: {"paired": [0, 0, 0, 0], "weather_matched": [0, 0, 0, 0]})
    temp_regime_buckets = defaultdict(lambda: {"paired": [0, 0, 0, 0], "weather_matched": [0, 0, 0, 0]})

    d_monthly_present = Counter()
    df_monthly_present = Counter()
    month_expected_counts = Counter()
    d_annual_present = 0
    df_annual_present = 0
    weather_usable_count = 0

    resolved_hours = []
    for hr_id, iv in hours:
        utc_hr = iv.astimezone(UTC)
        cal = classify_hour_calendar(utc_hr, authority)
        month_key = cal["utc_month"]
        month_expected_counts[month_key] += 1

        family_out = {}
        reasons = []
        for product, _, _, _ in STUDY_PRODUCTS:
            sid = series[product].pk
            key = (sid, hr_id)
            cands = candidates_by_key[key]
            q_issues = issues_by_key[key]
            evidence = {"candidate_ids": [c[0] for c in cands], "quality_issue_ids": [q[0] for q in q_issues]}
            latest = latest_decisions.get(key)
            if latest is None:
                sel_reason = "no_decision"
                chosen = None
                dec_id = None
            else:
                dec_id, seq, outcome, chosen_id, rev_ev = latest
                if outcome != "selected":
                    sel_reason = outcome
                    chosen = None
                elif rev_ev != evidence:
                    sel_reason = "stale_evidence"
                    chosen = None
                else:
                    chosen = next((c for c in cands if c[0] == chosen_id), None)
                    _require(chosen is not None, "Selected candidate absent from live evidence.", "invalid_evidence")
                    sel_reason = "selected" if import_statuses[chosen[2]] == ImportRun.Status.SUCCEEDED else "import_not_succeeded"
                    if sel_reason != "selected":
                        chosen = None

            fam_reasons = [] if sel_reason == "selected" else [sel_reason]
            if chosen is not None:
                fam_reasons.extend(sorted({
                    "quality_" + q[2] for q in q_issues
                    if q[2] != "conflict" and q[1] in (None, chosen[1])
                }))
            eligible = chosen is not None and not fam_reasons
            family_out[product] = {
                "obs_id": chosen[0] if eligible else None,
                "dec_id": dec_id,
                "value_mw": chosen[3] if eligible else None,
            }
            reasons.extend(f"{product}:{r}" for r in fam_reasons)

            _hash_canonical(electricity_hasher, {
                "hour_id": hr_id,
                "product": product,
                "evidence": evidence,
                "decision_count": decision_counts[key],
                "latest_decision": [latest[0], latest[1], latest[2], latest[3]] if latest else None,
                "eligible_obs_id": chosen[0] if eligible else None,
                "reasons": fam_reasons,
            })

        resolved_hours.append((hr_id, utc_hr, cal, month_key, family_out, reasons))

    anomaly_report = detect_demand_anomalies([
        (utc_hr, family_out["D"]["value_mw"])
        for _, utc_hr, _, _, family_out, _ in resolved_hours
    ])
    anomaly_reasons_by_hr = anomaly_report["reasons_by_hour"]

    for hr_id, utc_hr, cal, month_key, family_out, reasons in resolved_hours:
        if family_out["D"]["obs_id"] is not None:
            d_annual_present += 1
            d_monthly_present[month_key] += 1
        if family_out["DF"]["obs_id"] is not None:
            df_annual_present += 1
            df_monthly_present[month_key] += 1

        paired = not reasons
        actual_mw = family_out["D"]["value_mw"]
        forecast_mw = family_out["DF"]["value_mw"]
        error_mw = (forecast_mw - actual_mw) if paired else None
        abs_error_mw = abs(error_mw) if paired else None

        demand_anom_reasons = anomaly_reasons_by_hr.get(utc_hr, [])
        demand_anom_flagged = bool(demand_anom_reasons)
        if demand_anom_flagged:
            monthly_flagged_counts[month_key] += 1
            if paired:
                paired_flagged_count += 1

        w_row = weather_rows[hr_id]
        t_num = w_row["temperature_numerator"]
        t_den = w_row["temperature_denominator"]
        if t_num is not None:
            weather_usable_count += 1
        weather_matched = paired and t_num is not None
        temp_regime = classify_temp_regime(t_num, t_den)

        if paired:
            paired_count += 1
            paired_sums[0] += error_mw
            paired_sums[1] += abs_error_mw
            paired_sums[2] += abs(actual_mw)
            if not demand_anom_flagged:
                clean_paired_count += 1
                clean_paired_sums[0] += error_mw
                clean_paired_sums[1] += abs_error_mw
                clean_paired_sums[2] += abs(actual_mw)
            for bucket in (
                month_buckets[month_key]["paired"],
                season_buckets[cal["season"]]["paired"],
                local_hour_buckets[str(cal["local_hour"])]["paired"],
                temp_regime_buckets[temp_regime]["paired"],
            ):
                bucket[0] += 1
                bucket[1] += error_mw
                bucket[2] += abs_error_mw
                bucket[3] += abs(actual_mw)
            if weather_matched:
                weather_matched_count += 1
                wm_sums[0] += error_mw
                wm_sums[1] += abs_error_mw
                wm_sums[2] += abs(actual_mw)
                if not demand_anom_flagged:
                    clean_wm_count += 1
                    clean_wm_sums[0] += error_mw
                    clean_wm_sums[1] += abs_error_mw
                    clean_wm_sums[2] += abs(actual_mw)
                for bucket in (
                    month_buckets[month_key]["weather_matched"],
                    season_buckets[cal["season"]]["weather_matched"],
                    local_hour_buckets[str(cal["local_hour"])]["weather_matched"],
                    temp_regime_buckets[temp_regime]["weather_matched"],
                ):
                    bucket[0] += 1
                    bucket[1] += error_mw
                    bucket[2] += abs_error_mw
                    bucket[3] += abs(actual_mw)
        else:
            for r in reasons:
                exclusion_counts[r] += 1

        spec = {
            "authority_hour_id": hr_id,
            "interval_start_utc": utc_hr,
            "utc_month": month_key,
            "local_date": cal["local_date"],
            "local_hour": cal["local_hour"],
            "local_fold": cal["local_fold"],
            "season": cal["season"],
            "demand_observation_id": family_out["D"]["obs_id"],
            "forecast_observation_id": family_out["DF"]["obs_id"],
            "demand_decision_id": family_out["D"]["dec_id"],
            "forecast_decision_id": family_out["DF"]["dec_id"],
            "actual_mw": actual_mw,
            "forecast_mw": forecast_mw,
            "error_mw": error_mw,
            "absolute_error_mw": abs_error_mw,
            "paired": paired,
            "exclusion_reasons": reasons,
            "demand_anomaly_flagged": demand_anom_flagged,
            "demand_anomaly_reasons": demand_anom_reasons,
            "authority_weather_hour_id": w_row["id"],
            "temperature_numerator": t_num,
            "temperature_denominator": t_den,
            "weather_contributor_count": w_row["contributor_count"],
            "weather_matched": weather_matched,
            "temp_regime": temp_regime,
        }
        hourly_specs.append(spec)
        _hash_canonical(hourly_hasher, {
            **spec,
            "interval_start_utc": _instant(utc_hr),
            "local_date": cal["local_date"].isoformat(),
        })

    # Evaluate ADR-0009 gates cleanly without binary floats.
    expected_total = len(hours)
    failed_gates = []

    def check_gate(category, target, gate_scope, observed, expected, threshold_pct, detail):
        gate = exact_gate(observed, expected, threshold_pct)
        if not gate["passed"]:
            failed_gates.append({
                "category": category,
                "authority": authority_code,
                "target": target,
                "scope": gate_scope,
                "observed": gate["observed"],
                "expected": gate["expected"],
                "coverage_percent": gate["coverage_percent"],
                "threshold_pct": threshold_pct,
                "detail": detail,
            })
        return gate

    core_d_annual = check_gate(
        "core_D", f"{authority_code} D", "annual", d_annual_present, expected_total,
        ADR0009_RELIABILITY_THRESHOLDS["demand_annual_pct"],
        f"{authority_code} D annual coverage below {ADR0009_RELIABILITY_THRESHOLDS['demand_annual_pct']}%",
    )
    core_df_annual = check_gate(
        "core_DF", f"{authority_code} DF", "annual", df_annual_present, expected_total,
        ADR0009_RELIABILITY_THRESHOLDS["forecast_annual_pct"],
        f"{authority_code} DF annual coverage below {ADR0009_RELIABILITY_THRESHOLDS['forecast_annual_pct']}%",
    )
    core_d_monthly = {
        m_key: check_gate(
            "core_D", f"{authority_code} D", m_key, d_monthly_present[m_key], month_expected_counts[m_key],
            ADR0009_RELIABILITY_THRESHOLDS["demand_monthly_pct"],
            f"{authority_code} D {m_key} coverage below {ADR0009_RELIABILITY_THRESHOLDS['demand_monthly_pct']}%",
        )
        for m_key in sorted(month_expected_counts)
    }
    core_df_monthly = {
        m_key: check_gate(
            "core_DF", f"{authority_code} DF", m_key, df_monthly_present[m_key], month_expected_counts[m_key],
            ADR0009_RELIABILITY_THRESHOLDS["forecast_monthly_pct"],
            f"{authority_code} DF {m_key} coverage below {ADR0009_RELIABILITY_THRESHOLDS['forecast_monthly_pct']}%",
        )
        for m_key in sorted(month_expected_counts)
    }
    weather_composite_annual = check_gate(
        "weather_composite", f"{authority_code} primary composite", "annual", weather_usable_count, expected_total,
        ADR0009_RELIABILITY_THRESHOLDS["weather_composite_annual_pct"],
        f"{authority_code} regional weather composite coverage below {ADR0009_RELIABILITY_THRESHOLDS['weather_composite_annual_pct']}%",
    )
    weather_primary_stations = {}
    for icao, ghcnh_id, _ in primary_stations:
        st_annual = check_gate(
            "weather_station_primary", f"{icao} ({ghcnh_id})", "annual", station_annual_selected[icao], expected_total,
            ADR0009_RELIABILITY_THRESHOLDS["weather_station_annual_pct"],
            f"Primary station {icao} annual coverage below {ADR0009_RELIABILITY_THRESHOLDS['weather_station_annual_pct']}%",
        )
        st_monthly = {
            m_key: check_gate(
                "weather_station_primary", f"{icao} ({ghcnh_id})", m_key,
                station_monthly_selected[icao][m_key], month_expected_counts[m_key],
                ADR0009_RELIABILITY_THRESHOLDS["weather_station_monthly_pct"],
                f"Primary station {icao} {m_key} coverage below {ADR0009_RELIABILITY_THRESHOLDS['weather_station_monthly_pct']}%",
            )
            for m_key in sorted(month_expected_counts)
        }
        weather_primary_stations[icao] = {"ghcnh_id": ghcnh_id, "annual": st_annual, "monthly": st_monthly}

    def materialize_breakdown(buckets):
        return {
            key: {
                sample_name: summarize_pairs_from_sums(*buckets[key][sample_name])
                for sample_name in ("paired", "weather_matched")
            }
            for key in sorted(buckets)
        }

    config = study_analysis_configuration(
        authority_code, target_start=start_utc, target_end=end_utc, enforce_full_year=enforce_full_year,
    )
    live_watermarks = {
        "demand_observations": {"count": cand_counts["D"], "max_id": cand_max_ids["D"]},
        "forecast_observations": {"count": cand_counts["DF"], "max_id": cand_max_ids["DF"]},
        "quality_issues": {"count": issue_count, "max_id": issue_max_id},
        "selection_decisions": {"count": decision_count_total, "max_id": decision_max_id},
        "weather_decisions": {"count": w_count, "max_id": w_max_id},
    }
    input_evidence = {
        "schema_version": STUDY_INPUT_SCHEMA,
        "scope": config["scope"],
        "authority": _authority(authority),
        "series": [_series(series[p]) for p, _, _, _ in STUDY_PRODUCTS],
        "weather": _weather_identity(weather_run),
        "imports": imports_list,
        "electricity_evidence_sha256": electricity_hasher.hexdigest(),
        "weather_hours_sha256": weather_hasher.hexdigest(),
        "live_watermarks": live_watermarks,
    }
    results = {
        "schema_version": STUDY_RESULT_SCHEMA,
        "hourly_rows_sha256": hourly_hasher.hexdigest(),
        "summary": {
            "expected_hours": expected_total,
            "paired_hours": paired_count,
            "excluded_pair_hours": expected_total - paired_count,
            "weather_matched_hours": weather_matched_count,
            "paired_hours_without_weather": paired_count - weather_matched_count,
            "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
            "reason_counts_are_non_additive": True,
            "quality_issue_counts": dict(sorted(issue_code_counts.items())),
        },
        "samples": {
            "paired": summarize_pairs_from_sums(paired_count, *paired_sums),
            "weather_matched": summarize_pairs_from_sums(weather_matched_count, *wm_sums),
        },
        "demand_anomalies": {
            "policy": anomaly_report["policy"],
            "min_stale_run_hours": anomaly_report["min_stale_run_hours"],
            "flagged_hours": anomaly_report["flagged_hours"],
            "paired_flagged_hours": paired_flagged_count,
            "stale_run_count": anomaly_report["stale_run_count"],
            "stale_run_hours": anomaly_report["stale_run_hours"],
            "max_stale_run_hours": anomaly_report["max_stale_run_hours"],
            "outlier_hours": anomaly_report["outlier_hours"],
            "tukey_fence": anomaly_report["tukey_fence"],
            "stale_runs": anomaly_report["stale_runs"],
            "outliers": anomaly_report["outliers"],
            "by_month_flagged": dict(sorted(monthly_flagged_counts.items())),
            "clean_samples": {
                "paired": summarize_pairs_from_sums(clean_paired_count, *clean_paired_sums),
                "weather_matched": summarize_pairs_from_sums(clean_wm_count, *clean_wm_sums),
            },
        },
        "breakdowns": {
            "by_month": materialize_breakdown(month_buckets),
            "by_season": materialize_breakdown(season_buckets),
            "by_local_hour": materialize_breakdown(local_hour_buckets),
            "by_temp_regime": materialize_breakdown(temp_regime_buckets),
        },
        "quality_gates": {
            "core_D_annual": core_d_annual,
            "core_DF_annual": core_df_annual,
            "core_D_monthly": core_d_monthly,
            "core_DF_monthly": core_df_monthly,
            "weather_composite_annual": weather_composite_annual,
            "weather_primary_stations": weather_primary_stations,
            "failed_gates": failed_gates,
            "all_gates_passed": len(failed_gates) == 0,
        },
        "caveats": list(STUDY_CAVEATS),
    }
    return {
        "authority": authority,
        "series": series,
        "weather_run": weather_run,
        "station_pks": station_pks,
        "configuration": config,
        "input_evidence": input_evidence,
        "results": results,
        "hourly_specs": hourly_specs,
    }


def _validate_exact_gate(gate):
    _keys(gate, ("observed", "expected", "missing", "coverage_percent", "threshold_pct", "passed"))
    _integer(gate["observed"], minimum=0)
    _integer(gate["expected"], minimum=0)
    _integer(gate["missing"], minimum=0)
    _integer(gate["threshold_pct"], minimum=0)
    _require(isinstance(gate["passed"], bool), "Gate passed flag must be boolean.")
    if gate["expected"] <= 0:
        _require(gate["coverage_percent"] is None and not gate["passed"], "Zero-expected gate shape disagrees.")
    else:
        _require(
            gate["missing"] == gate["expected"] - gate["observed"]
            and _same(gate["coverage_percent"], _fraction(100 * gate["observed"], gate["expected"]))
            and gate["passed"] == (gate["observed"] * 100 >= gate["threshold_pct"] * gate["expected"]),
            "Gate arithmetic disagrees.",
        )


def validate_study_analysis_evidence(run):
    """Validate compact digest-bound full-study AnalysisRun metadata and exact sums."""
    try:
        _require(run.authority.code in AUTHORITIES, "Unsupported study authority.")
        enforce_full = run.configuration.get("enforce_full_year", True)
        _require(isinstance(enforce_full, bool), "enforce_full_year must be boolean.")
        start_utc, end_utc = _check_target_window(run.start_utc, run.end_utc, enforce_full_year=enforce_full)
        expected_cfg = study_analysis_configuration(
            run.authority.code, target_start=start_utc, target_end=end_utc, enforce_full_year=enforce_full,
        )
        _require(run.algorithm_version == STUDY_ALGORITHM and _same(run.configuration, expected_cfg),
                 "Unsupported study analysis configuration.")

        inputs = run.input_evidence
        _keys(inputs, (
            "schema_version", "scope", "authority", "series", "weather", "imports",
            "electricity_evidence_sha256", "weather_hours_sha256", "live_watermarks",
        ))
        _require(inputs["schema_version"] == STUDY_INPUT_SCHEMA and _same(inputs["scope"], expected_cfg["scope"]),
                 "Unsupported study input schema/scope.")
        _require(_same(inputs["authority"], _authority(run.authority)), "Study authority metadata differs.")
        weather_run = run.weather_proxy_run
        weather_run.full_clean()
        _require(
            weather_run.definition.authority_id == run.authority_id
            and weather_run.definition.start_utc <= start_utc < end_utc <= weather_run.definition.end_utc
            and _same(inputs["weather"], _weather_identity(weather_run)),
            "Study weather run reference differs.",
        )
        _require(isinstance(inputs["series"], list) and len(inputs["series"]) == 2, "Require D/DF series metadata.")
        for stored, (product, family, _, _) in zip(inputs["series"], STUDY_PRODUCTS, strict=True):
            _integer(stored["id"], minimum=1)
            item = SeriesDefinition.objects.get(pk=stored["id"])
            _require(
                item.authority_id == run.authority_id and item.product == product and item.family == family
                and _same(stored, _series(item)),
                "Series reference differs.",
            )
        _require(isinstance(inputs["imports"], list), "Expected imports list.")
        seen_imp = set()
        for item in inputs["imports"]:
            _keys(item, ("id", "artifact_id", "parser_name", "parser_version", "configuration_sha256", "status"))
            _integer(item["id"], minimum=1)
            _integer(item["artifact_id"], minimum=1)
            _require(item["id"] not in seen_imp and item["status"] in ImportRun.Status.values, "Invalid import metadata.")
            _require(bool(SHA256_RE.fullmatch(item["configuration_sha256"])), "Invalid import config sha256.")
            seen_imp.add(item["id"])
        for digest_key in ("electricity_evidence_sha256", "weather_hours_sha256"):
            _require(isinstance(inputs[digest_key], str) and bool(SHA256_RE.fullmatch(inputs[digest_key])),
                     f"Invalid {digest_key}.")
        wm = inputs["live_watermarks"]
        _keys(wm, ("demand_observations", "forecast_observations", "quality_issues", "selection_decisions", "weather_decisions"))
        for entry in wm.values():
            _keys(entry, ("count", "max_id"))
            _integer(entry["count"], minimum=0)
            _integer(entry["max_id"], minimum=0)

        results = run.results
        _keys(results, (
            "schema_version", "hourly_rows_sha256", "summary", "samples",
            "demand_anomalies", "breakdowns", "quality_gates", "caveats",
        ))
        _require(results["schema_version"] == STUDY_RESULT_SCHEMA, "Unsupported study result schema.")
        _require(isinstance(results["hourly_rows_sha256"], str) and bool(SHA256_RE.fullmatch(results["hourly_rows_sha256"])),
                 "Invalid hourly_rows_sha256.")
        expected_hours = int((end_utc - start_utc).total_seconds() // 3600)
        summary = results["summary"]
        _keys(summary, (
            "expected_hours", "paired_hours", "excluded_pair_hours", "weather_matched_hours",
            "paired_hours_without_weather", "exclusion_reason_counts",
            "reason_counts_are_non_additive", "quality_issue_counts",
        ))
        for key in ("expected_hours", "paired_hours", "excluded_pair_hours", "weather_matched_hours", "paired_hours_without_weather"):
            _integer(summary[key], minimum=0)
        _require(
            summary["expected_hours"] == expected_hours
            and summary["paired_hours"] + summary["excluded_pair_hours"] == expected_hours
            and summary["weather_matched_hours"] + summary["paired_hours_without_weather"] == summary["paired_hours"]
            and summary["reason_counts_are_non_additive"] is True,
            "Study summary counts disagree.",
        )
        for counts_key in ("exclusion_reason_counts", "quality_issue_counts"):
            _require(isinstance(summary[counts_key], dict), f"{counts_key} must be a dict.")
            for k, v in summary[counts_key].items():
                _require(isinstance(k, str) and bool(k.strip()), "Counts key must be nonblank.")
                _integer(v, minimum=0)

        _keys(results["samples"], ("paired", "weather_matched"))
        _validate_sample(results["samples"]["paired"], summary["paired_hours"])
        _validate_sample(results["samples"]["weather_matched"], summary["weather_matched_hours"])

        da = results["demand_anomalies"]
        _keys(da, (
            "policy", "min_stale_run_hours", "flagged_hours", "paired_flagged_hours",
            "stale_run_count", "stale_run_hours", "max_stale_run_hours", "outlier_hours",
            "tukey_fence", "stale_runs", "outliers", "by_month_flagged", "clean_samples",
        ))
        _require(da["policy"] == DEMAND_QUALITY_POLICY, "Unsupported demand quality policy.")
        _integer(da["min_stale_run_hours"], minimum=2)
        for key in ("flagged_hours", "paired_flagged_hours", "stale_run_count", "stale_run_hours", "max_stale_run_hours", "outlier_hours"):
            _integer(da[key], minimum=0)
        _require(da["paired_flagged_hours"] <= da["flagged_hours"], "paired_flagged_hours exceeds flagged_hours.")
        _require(isinstance(da["stale_runs"], list) and len(da["stale_runs"]) == da["stale_run_count"], "stale_runs count disagrees.")
        _require(isinstance(da["outliers"], list) and len(da["outliers"]) == da["outlier_hours"], "outliers count disagrees.")
        _require(isinstance(da["by_month_flagged"], dict), "by_month_flagged must be a dict.")
        _keys(da["clean_samples"], ("paired", "weather_matched"))
        clean_paired_expected = summary["paired_hours"] - da["paired_flagged_hours"]
        _require(clean_paired_expected >= 0, "Negative clean paired hour count.")
        _validate_sample(da["clean_samples"]["paired"], clean_paired_expected)
        _validate_sample(da["clean_samples"]["weather_matched"], da["clean_samples"]["weather_matched"]["count"])
        _require(
            da["clean_samples"]["weather_matched"]["count"] <= summary["weather_matched_hours"],
            "Clean weather_matched count exceeds raw weather_matched count.",
        )

        breakdowns = results["breakdowns"]
        _keys(breakdowns, ("by_month", "by_season", "by_local_hour", "by_temp_regime"))
        for b_map in breakdowns.values():
            _require(isinstance(b_map, dict), "Breakdown mapping must be a dict.")
            p_count_sum = 0
            w_count_sum = 0
            for bucket in b_map.values():
                _keys(bucket, ("paired", "weather_matched"))
                _integer(bucket["paired"]["count"], minimum=0)
                _integer(bucket["weather_matched"]["count"], minimum=0)
                _validate_sample(bucket["paired"], bucket["paired"]["count"])
                _validate_sample(bucket["weather_matched"], bucket["weather_matched"]["count"])
                p_count_sum += bucket["paired"]["count"]
                w_count_sum += bucket["weather_matched"]["count"]
            _require(
                p_count_sum == summary["paired_hours"] and w_count_sum == summary["weather_matched_hours"],
                "Breakdown sample counts must sum to top-level totals.",
            )

        qg = results["quality_gates"]
        _keys(qg, (
            "core_D_annual", "core_DF_annual", "core_D_monthly", "core_DF_monthly",
            "weather_composite_annual", "weather_primary_stations", "failed_gates", "all_gates_passed",
        ))
        _validate_exact_gate(qg["core_D_annual"])
        _validate_exact_gate(qg["core_DF_annual"])
        _validate_exact_gate(qg["weather_composite_annual"])
        for m_dict in (qg["core_D_monthly"], qg["core_DF_monthly"]):
            _require(isinstance(m_dict, dict), "Monthly gate mapping must be a dict.")
            for g in m_dict.values():
                _validate_exact_gate(g)
        _require(isinstance(qg["weather_primary_stations"], dict), "Primary station gates must be a dict.")
        for st_info in qg["weather_primary_stations"].values():
            _keys(st_info, ("ghcnh_id", "annual", "monthly"))
            _validate_exact_gate(st_info["annual"])
            _require(isinstance(st_info["monthly"], dict), "Station monthly gates must be a dict.")
            for g in st_info["monthly"].values():
                _validate_exact_gate(g)
        _require(isinstance(qg["failed_gates"], list) and isinstance(qg["all_gates_passed"], bool)
                 and qg["all_gates_passed"] == (len(qg["failed_gates"]) == 0),
                 "Failed gates flag disagrees.")
        _require(
            isinstance(results["caveats"], list) and len(results["caveats"]) == len(STUDY_CAVEATS)
            and all(isinstance(c, str) and c.strip() for c in results["caveats"]),
            "Retain the analytical caveats.",
        )
    except (KeyError, TypeError, ValueError, ObjectDoesNotExist, ValidationError) as error:
        if isinstance(error, AnalysisError):
            raise
        raise AnalysisError("invalid_evidence", str(error)) from error


def _verify_persisted_hourly_rows(run, hourly_specs):
    """Verify every persisted AnalysisHour row against freshly derived hourly expectations."""
    expected_by_hour = {spec["authority_hour_id"]: spec for spec in hourly_specs}
    actual_rows = (
        AnalysisHour.objects.filter(run=run)
        .values_list(
            "authority_hour_id", "interval_start_utc", "utc_month", "local_date", "local_hour", "local_fold",
            "season", "demand_observation_id", "forecast_observation_id", "demand_decision_id",
            "forecast_decision_id", "actual_mw", "forecast_mw", "error_mw", "absolute_error_mw",
            "paired", "exclusion_reasons", "demand_anomaly_flagged", "demand_anomaly_reasons",
            "authority_weather_hour_id", "temperature_numerator",
            "temperature_denominator", "weather_contributor_count", "weather_matched", "temp_regime",
        )
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    )
    seen = set()
    hasher = hashlib.sha256(b"gridforecast-study-reliability-hourly-v2\n")
    ordered_actual = {}
    for row in actual_rows:
        hr_id = row[0]
        spec = expected_by_hour.get(hr_id)
        _require(spec is not None and hr_id not in seen, "Retained AnalysisHour rows missing, duplicated, or foreign.", "corrupt_run")
        seen.add(hr_id)
        expected_tuple = (
            spec["authority_hour_id"], spec["interval_start_utc"], spec["utc_month"], spec["local_date"],
            spec["local_hour"], spec["local_fold"], spec["season"], spec["demand_observation_id"],
            spec["forecast_observation_id"], spec["demand_decision_id"], spec["forecast_decision_id"],
            spec["actual_mw"], spec["forecast_mw"], spec["error_mw"], spec["absolute_error_mw"],
            spec["paired"], spec["exclusion_reasons"],
            spec["demand_anomaly_flagged"], spec["demand_anomaly_reasons"],
            spec["authority_weather_hour_id"],
            spec["temperature_numerator"], spec["temperature_denominator"], spec["weather_contributor_count"],
            spec["weather_matched"], spec["temp_regime"],
        )
        actual_tuple = (hr_id, row[1].astimezone(UTC), *row[2:])
        _require(actual_tuple == expected_tuple, "Retained AnalysisHour row disagrees with derived values.", "corrupt_run")
        ordered_actual[hr_id] = spec
    _require(len(seen) == len(hourly_specs), "Retained AnalysisHour count disagrees with target window.", "corrupt_run")
    for spec in hourly_specs:
        _hash_canonical(hasher, {
            **ordered_actual[spec["authority_hour_id"]],
            "interval_start_utc": _instant(spec["interval_start_utc"]),
            "local_date": spec["local_date"].isoformat(),
        })
    _require(hasher.hexdigest() == run.results["hourly_rows_sha256"], "Retained hourly_rows_sha256 mismatch.", "corrupt_run")


def _matching_study_run(authority, configuration, input_evidence):
    config_sha256 = configuration_identity(configuration)[1]
    input_sha256 = configuration_identity(input_evidence)[1]
    matched = None
    for retained in AnalysisRun.objects.filter(authority=authority, algorithm_version=STUDY_ALGORITHM).order_by("pk"):
        retained.full_clean()
        if retained.configuration_sha256 == config_sha256 and retained.input_sha256 == input_sha256:
            _require(_same(retained.input_evidence, input_evidence), "Retained study analysis input differs.", "corrupt_run")
            matched = retained
    return matched


def build_study_reliability(
    *,
    authorities=AUTHORITIES,
    target_start=TARGET_START,
    target_end=TARGET_END,
    enforce_full_year=True,
    verify_study_runs=True,
    proxy_version_prefix=None,
    required_parsers=None,
):
    """Prepare or reuse persisted full-study reliability runs across selected authorities."""
    _require(not connection.in_atomic_block, "Run study reliability preparation outside an enclosing transaction.", "outer_transaction")
    target_authorities = _resolve_authorities(authorities)
    start_utc, end_utc = _check_target_window(target_start, target_end, enforce_full_year=enforce_full_year)

    try:
        with transaction.atomic():
            runs_by_authority = {}
            outputs = {}
            initial_checks = {}
            for code in target_authorities:
                prepared = _gather_study_authority_inputs(
                    code,
                    start_utc,
                    end_utc,
                    enforce_full_year=enforce_full_year,
                    verify_study_runs=verify_study_runs,
                    proxy_version_prefix=proxy_version_prefix,
                    required_parsers=required_parsers,
                )
                authority = prepared["authority"]
                config = prepared["configuration"]
                inputs = prepared["input_evidence"]
                results = prepared["results"]
                run = _matching_study_run(authority, config, inputs)
                reused = run is not None
                if run is None:
                    run = AnalysisRun(
                        authority=authority,
                        weather_proxy_run=prepared["weather_run"],
                        start_utc=start_utc,
                        end_utc=end_utc,
                        algorithm_version=STUDY_ALGORITHM,
                        configuration=config,
                        configuration_sha256=configuration_identity(config)[1],
                        input_evidence=inputs,
                        input_sha256=configuration_identity(inputs)[1],
                        results=results,
                        result_sha256=configuration_identity(results)[1],
                        created_at=timezone.now(),
                    )
                    run.full_clean()
                    run.save()
                    hourly_objects = [AnalysisHour(run=run, **spec) for spec in prepared["hourly_specs"]]
                    for batch in batched(hourly_objects, STUDY_BATCH_SIZE):
                        AnalysisHour.objects.bulk_create(batch)
                _require(
                    _same(run.input_evidence, inputs) and _same(run.results, results),
                    "Retained study analysis run differs from independently prepared results; no repair performed.",
                    "corrupt_run",
                )
                _verify_persisted_hourly_rows(run, prepared["hourly_specs"])
                runs_by_authority[code] = run
                outputs[code] = {
                    "run_id": run.pk,
                    "configuration_sha256": run.configuration_sha256,
                    "input_sha256": run.input_sha256,
                    "result_sha256": run.result_sha256,
                    "reused": reused,
                    "summary": run.results["summary"],
                    "samples": run.results["samples"],
                    "failed_gates_count": len(run.results["quality_gates"]["failed_gates"]),
                }
                initial_checks[code] = (
                    prepared["series"],
                    prepared["station_pks"],
                    inputs["live_watermarks"],
                    prepared["weather_run"].pk,
                )

            # Re-verify live watermarks & latest WeatherProxyRun prior to commit.
            for code in target_authorities:
                series, station_pks, prev_wm, prev_weather_id = initial_checks[code]
                after_wm = _compute_live_watermarks(series, station_pks, start_utc, end_utc)
                _require(after_wm == prev_wm, "Study electricity or weather review evidence changed during build.", "changed_during_build")
                _, after_weather = _load_weather_proxy_definition_and_run(
                    runs_by_authority[code].authority,
                    start_utc,
                    end_utc,
                    enforce_full_year=enforce_full_year,
                    proxy_version_prefix=proxy_version_prefix,
                )[:2]
                _require(after_weather.pk == prev_weather_id, "WeatherProxyRun changed during build.", "changed_during_build")

            query_summary = query_study_reliability(runs_by_authority) if len(target_authorities) > 1 else None
            return {
                "authorities": list(target_authorities),
                "reused": all(item["reused"] for item in outputs.values()),
                "runs": outputs,
                "common_hours": query_summary["common_hours"] if query_summary is not None else None,
            }
    except (ValidationError, ObjectDoesNotExist, ValueError) as error:
        if isinstance(error, AnalysisError):
            raise
        raise AnalysisError("corrupt_run", str(error)) from error


def _fast_verify_authority_run(code, start_utc, end_utc, *, enforce_full_year, proxy_version_prefix=None):
    authority, series = _load_authority_and_series(code)
    config = study_analysis_configuration(
        code, target_start=start_utc, target_end=end_utc, enforce_full_year=enforce_full_year,
    )
    config_sha = configuration_identity(config)[1]
    retained_runs = list(
        AnalysisRun.objects.filter(
            authority=authority,
            algorithm_version=STUDY_ALGORITHM,
        ).order_by("-created_at", "-pk")
    )
    if not retained_runs:
        return None, "not_built"

    run = None
    for retained in retained_runs:
        try:
            retained.full_clean()
        except (ValidationError, AnalysisError):
            return None, "corrupt_run"
        if run is None and retained.configuration_sha256 == config_sha:
            run = retained
    if run is None:
        return None, "stale_run"

    # Verify latest WeatherProxyRun matches the run's weather_proxy_run_id and input identity.
    try:
        _, latest_weather, spec = _load_weather_proxy_definition_and_run(
            authority,
            start_utc,
            end_utc,
            enforce_full_year=enforce_full_year,
            proxy_version_prefix=proxy_version_prefix,
        )
    except AnalysisError as error:
        return None, error.code
    if latest_weather.pk != run.weather_proxy_run_id or not _same(run.input_evidence["weather"], _weather_identity(latest_weather)):
        return None, "stale_run"

    # Verify AuthorityWeatherHour SQL aggregates match AnalysisHour weather totals.
    expected_hours = run.results["summary"]["expected_hours"]
    awh_agg = AuthorityWeatherHour.objects.filter(
        run=latest_weather,
        authority_hour__interval_start_utc__gte=start_utc,
        authority_hour__interval_start_utc__lt=end_utc,
    ).aggregate(
        count=Count("id"),
        usable=Count("id", filter=Q(temperature_numerator__isnull=False)),
        sum_num=Coalesce(Sum("temperature_numerator"), 0),
        sum_den=Coalesce(Sum("temperature_denominator"), 0),
    )
    if awh_agg["count"] != expected_hours:
        return None, "weather_graph_corrupt"

    # Verify recorded ImportRun statuses have not changed.
    import_entries = run.input_evidence["imports"]
    if import_entries:
        expected_statuses = {item["id"]: item["status"] for item in import_entries}
        live_statuses = dict(ImportRun.objects.filter(pk__in=list(expected_statuses)).values_list("id", "status"))
        if set(live_statuses) != set(expected_statuses):
            return None, "corrupt_run"
        if live_statuses != expected_statuses:
            return None, "stale_run"

    # Verify immutable-table watermarks (count, max_id).
    station_pks = [st.pk for _, _, st in _primary_station_map(code, spec)]
    live_wm = _compute_live_watermarks(series, station_pks, start_utc, end_utc)
    if live_wm != run.input_evidence["live_watermarks"]:
        return None, "stale_run"

    # Verify AnalysisHour SQL aggregates match run.results["summary"], ["samples"], and ["demand_anomalies"].
    ah_agg = AnalysisHour.objects.filter(run=run).aggregate(
        count=Count("id"),
        paired_count=Count("id", filter=Q(paired=True)),
        wm_count=Count("id", filter=Q(weather_matched=True)),
        flagged_count=Count("id", filter=Q(demand_anomaly_flagged=True)),
        paired_flagged_count=Count("id", filter=Q(paired=True, demand_anomaly_flagged=True)),
        clean_paired_count=Count("id", filter=Q(paired=True, demand_anomaly_flagged=False)),
        clean_p_abs_err=Coalesce(Sum("absolute_error_mw", filter=Q(paired=True, demand_anomaly_flagged=False)), 0),
        p_err=Coalesce(Sum("error_mw", filter=Q(paired=True)), 0),
        p_abs_err=Coalesce(Sum("absolute_error_mw", filter=Q(paired=True)), 0),
        p_abs_act=Coalesce(Sum(Abs("actual_mw"), filter=Q(paired=True)), 0),
        w_err=Coalesce(Sum("error_mw", filter=Q(weather_matched=True)), 0),
        w_abs_err=Coalesce(Sum("absolute_error_mw", filter=Q(weather_matched=True)), 0),
        w_abs_act=Coalesce(Sum(Abs("actual_mw"), filter=Q(weather_matched=True)), 0),
        t_usable=Count("id", filter=Q(temperature_numerator__isnull=False)),
        t_sum_num=Coalesce(Sum("temperature_numerator"), 0),
        t_sum_den=Coalesce(Sum("temperature_denominator"), 0),
    )
    summary = run.results["summary"]
    p_sample = run.results["samples"]["paired"]
    w_sample = run.results["samples"]["weather_matched"]
    da = run.results["demand_anomalies"]
    clean_p_sample = da["clean_samples"]["paired"]
    if (
        ah_agg["count"] != summary["expected_hours"]
        or ah_agg["paired_count"] != summary["paired_hours"]
        or ah_agg["wm_count"] != summary["weather_matched_hours"]
        or ah_agg["flagged_count"] != da["flagged_hours"]
        or ah_agg["paired_flagged_count"] != da["paired_flagged_hours"]
        or ah_agg["clean_paired_count"] != clean_p_sample["count"]
        or ah_agg["clean_p_abs_err"] != clean_p_sample["absolute_error_sum_mw"]
        or ah_agg["p_err"] != p_sample["error_sum_mw"]
        or ah_agg["p_abs_err"] != p_sample["absolute_error_sum_mw"]
        or ah_agg["p_abs_act"] != p_sample["absolute_actual_sum_mw"]
        or ah_agg["w_err"] != w_sample["error_sum_mw"]
        or ah_agg["w_abs_err"] != w_sample["absolute_error_sum_mw"]
        or ah_agg["w_abs_act"] != w_sample["absolute_actual_sum_mw"]
        or ah_agg["t_usable"] != awh_agg["usable"]
        or ah_agg["t_sum_num"] != awh_agg["sum_num"]
        or ah_agg["t_sum_den"] != awh_agg["sum_den"]
    ):
        return None, "corrupt_run"
    return run, "current"


def current_study_reliability_runs(
    *,
    authorities=AUTHORITIES,
    target_start=TARGET_START,
    target_end=TARGET_END,
    enforce_full_year=True,
    verify_study_runs=True,
    verify_live_inputs=False,
    proxy_version_prefix=None,
    required_parsers=None,
):
    """Return {authority_code: (AnalysisRun | None, status_code)} with zero DB writes."""
    target_authorities = _resolve_authorities(authorities)
    start_utc, end_utc = _check_target_window(target_start, target_end, enforce_full_year=enforce_full_year)
    try:
        _verify_study_database(
            verify_study_runs=verify_study_runs,
            required_parsers=STUDY_REQUIRED_PARSERS if required_parsers is None else required_parsers,
        )
    except AnalysisError as error:
        return {code: (None, error.code) for code in target_authorities}

    statuses = {}
    for code in target_authorities:
        try:
            with transaction.atomic():
                if not verify_live_inputs:
                    statuses[code] = _fast_verify_authority_run(
                        code,
                        start_utc,
                        end_utc,
                        enforce_full_year=enforce_full_year,
                        proxy_version_prefix=proxy_version_prefix,
                    )
                    continue
                prepared = _gather_study_authority_inputs(
                    code,
                    start_utc,
                    end_utc,
                    enforce_full_year=enforce_full_year,
                    verify_study_runs=verify_study_runs,
                    proxy_version_prefix=proxy_version_prefix,
                    required_parsers=required_parsers,
                )
                run = _matching_study_run(prepared["authority"], prepared["configuration"], prepared["input_evidence"])
                if run is None:
                    has_any = AnalysisRun.objects.filter(authority=prepared["authority"], algorithm_version=STUDY_ALGORITHM).exists()
                    statuses[code] = (None, "stale_run" if has_any else "not_built")
                    continue
                _require(
                    _same(run.results, prepared["results"]),
                    "Retained study analysis results disagree.",
                    "corrupt_run",
                )
                _verify_persisted_hourly_rows(run, prepared["hourly_specs"])
                statuses[code] = (run, "current")
        except AnalysisError as error:
            statuses[code] = (None, error.code)
        except (ValidationError, ObjectDoesNotExist, ValueError):
            statuses[code] = (None, "corrupt_run")
    return statuses


def validate_filter_params(
    raw_params=None,
    *,
    allowed_months=None,
    date_min=STUDY_DATE_MIN,
    date_max=STUDY_DATE_MAX,
    allowed_authorities=AUTHORITIES,
):
    """Strictly validate analyst filter query inputs against allow-lists (no silent coercion)."""
    params = raw_params or {}
    errors = {}
    is_default_2025 = allowed_months is None and date_min == STUDY_DATE_MIN and date_max == STUDY_DATE_MAX
    auth_allow = tuple(allowed_authorities)

    def clean_str(key):
        val = params.get(key, "")
        return "" if val is None else str(val).strip()

    raw_authority = clean_str("authority")
    if raw_authority in ("", "all"):
        authority = "all"
    elif raw_authority in auth_allow:
        authority = raw_authority
    else:
        authority = "all"
        if auth_allow == AUTHORITIES:
            errors["authority"] = "Choose All authorities, SWPP, MISO, or ERCO."
        else:
            errors["authority"] = f"Choose All authorities or one of: {', '.join(auth_allow)}."

    month = clean_str("month")
    if month:
        if is_default_2025:
            if not MONTH_RE.fullmatch(month):
                errors["month"] = "Use a 2025 month formatted as YYYY-MM (2025-01 through 2025-12)."
                month = ""
        else:
            valid_month_set = set(allowed_months) if allowed_months is not None else None
            if not ANY_MONTH_RE.fullmatch(month) or (valid_month_set is not None and month not in valid_month_set):
                bounds = (
                    f"{allowed_months[0]} through {allowed_months[-1]}"
                    if allowed_months
                    else "active window months"
                )
                errors["month"] = f"Use a month formatted as YYYY-MM within {bounds}."
                month = ""

    date_from = clean_str("date_from")
    parsed_from = None
    if date_from:
        if not DATE_RE.fullmatch(date_from):
            errors["date_from"] = "Use YYYY-MM-DD for start date."
        else:
            try:
                parsed_from = date.fromisoformat(date_from)
            except ValueError:
                errors["date_from"] = "Invalid calendar start date."
            else:
                if not date_min <= parsed_from <= date_max:
                    if is_default_2025:
                        errors["date_from"] = "Start date must fall within 2025-01-01 through 2025-12-31."
                    else:
                        errors["date_from"] = f"Start date must fall within {date_min.isoformat()} through {date_max.isoformat()}."
                    parsed_from = None

    date_to = clean_str("date_to")
    parsed_to = None
    if date_to:
        if not DATE_RE.fullmatch(date_to):
            errors["date_to"] = "Use YYYY-MM-DD for end date."
        else:
            try:
                parsed_to = date.fromisoformat(date_to)
            except ValueError:
                errors["date_to"] = "Invalid calendar end date."
            else:
                if not date_min <= parsed_to <= date_max:
                    if is_default_2025:
                        errors["date_to"] = "End date must fall within 2025-01-01 through 2025-12-31."
                    else:
                        errors["date_to"] = f"End date must fall within {date_min.isoformat()} through {date_max.isoformat()}."
                    parsed_to = None

    if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
        errors["date_to"] = "End date cannot precede start date."

    season = clean_str("season")
    if season and season not in ANALYSIS_SEASONS:
        errors["season"] = "Choose winter, spring, summer, or fall."
        season = ""

    raw_local_hour = clean_str("local_hour")
    local_hour = None
    if raw_local_hour:
        if not LOCAL_HOUR_RE.fullmatch(raw_local_hour) or not 0 <= int(raw_local_hour) <= 23:
            errors["local_hour"] = "Local hour must be an integer from 0 to 23."
        else:
            local_hour = int(raw_local_hour)

    temp_regime = clean_str("temp_regime")
    if temp_regime and temp_regime not in TEMP_REGIMES:
        errors["temp_regime"] = "Choose freezing, cool, mild, warm, hot, or missing."
        temp_regime = ""

    sample_mode = clean_str("sample_mode") or "available"
    if sample_mode not in SAMPLE_MODES:
        errors["sample_mode"] = "Sample mode must be 'available' or 'common'."
        sample_mode = "available"

    demand_quality = clean_str("demand_quality") or DEFAULT_DEMAND_QUALITY
    if demand_quality not in DEMAND_QUALITY_MODES:
        errors["demand_quality"] = "Demand quality filter must be 'clean', 'all', or 'flagged'."
        demand_quality = DEFAULT_DEMAND_QUALITY

    return {
        "authority": authority,
        "month": month,
        "date_from": parsed_from.isoformat() if parsed_from is not None else "",
        "date_to": parsed_to.isoformat() if parsed_to is not None else "",
        "season": season,
        "local_hour": local_hour,
        "temp_regime": temp_regime,
        "sample_mode": sample_mode,
        "demand_quality": demand_quality,
    }, errors


def _row_matches_demand_quality(row, demand_quality):
    if demand_quality == "clean":
        return not row["demand_anomaly_flagged"]
    if demand_quality == "flagged":
        return bool(row["demand_anomaly_flagged"])
    return True


def _summarize_row_group(rows, *, demand_quality=DEFAULT_DEMAND_QUALITY):
    expected = len(rows)
    paired_rows = [r for r in rows if r["paired"] and _row_matches_demand_quality(r, demand_quality)]
    wm_rows = [r for r in paired_rows if r["weather_matched"]]
    p_err = sum(r["error_mw"] for r in paired_rows)
    p_abs = sum(r["absolute_error_mw"] for r in paired_rows)
    p_act = sum(abs(r["actual_mw"]) for r in paired_rows)
    w_err = sum(r["error_mw"] for r in wm_rows)
    w_abs = sum(r["absolute_error_mw"] for r in wm_rows)
    w_act = sum(abs(r["actual_mw"]) for r in wm_rows)
    return {
        "expected_hours": expected,
        "paired_hours": len(paired_rows),
        "excluded_pair_hours": expected - len(paired_rows),
        "weather_matched_hours": len(wm_rows),
        "paired_hours_without_weather": len(paired_rows) - len(wm_rows),
        "paired": summarize_pairs_from_sums(len(paired_rows), p_err, p_abs, p_act),
        "weather_matched": summarize_pairs_from_sums(len(wm_rows), w_err, w_abs, w_act),
    }


def _build_breakdowns(rows_by_auth, authorities, allowed_paired_instants=None, *, demand_quality=DEFAULT_DEMAND_QUALITY):
    by_month = defaultdict(lambda: defaultdict(list))
    by_season = defaultdict(lambda: defaultdict(list))
    by_local_hour = defaultdict(lambda: defaultdict(list))
    by_temp_regime = defaultdict(lambda: defaultdict(list))

    for code in authorities:
        for row in rows_by_auth[code]:
            if allowed_paired_instants is not None:
                if (
                    not row["paired"]
                    or not _row_matches_demand_quality(row, demand_quality)
                    or row["interval_start_utc"] not in allowed_paired_instants
                ):
                    continue
            by_month[row["utc_month"]][code].append(row)
            by_season[row["season"]][code].append(row)
            by_local_hour[row["local_hour"]][code].append(row)
            by_temp_regime[row["temp_regime"]][code].append(row)

    def summarize_dimension(grouped, ordered_keys):
        out = {}
        for key in ordered_keys:
            if key not in grouped:
                continue
            out[str(key)] = {
                code: _summarize_row_group(grouped[key].get(code, []), demand_quality=demand_quality)
                for code in authorities
            }
        return out

    return {
        "by_month": summarize_dimension(by_month, sorted(by_month)),
        "by_season": summarize_dimension(by_season, [s for s in ANALYSIS_SEASONS if s in by_season]),
        "by_local_hour": summarize_dimension(by_local_hour, sorted(by_local_hour)),
        "by_temp_regime": summarize_dimension(by_temp_regime, [t for t in TEMP_REGIMES if t in by_temp_regime]),
    }


def query_study_reliability(runs_by_authority, filters=None, *, top_errors_limit=25):
    """Query persisted AnalysisHour rows with SQL filtering and exact available vs. common-hour separation."""
    _require(isinstance(runs_by_authority, dict) and runs_by_authority, "Supply verified AnalysisRun mapping.", "not_built")
    clean_filters = dict(filters) if filters is not None else validate_filter_params()[0]
    demand_quality = clean_filters.get("demand_quality", DEFAULT_DEMAND_QUALITY)
    if demand_quality not in DEMAND_QUALITY_MODES:
        demand_quality = DEFAULT_DEMAND_QUALITY
    clean_filters["demand_quality"] = demand_quality
    common_authorities = tuple(code for code in AUTHORITIES if code in runs_by_authority)
    _require(bool(common_authorities), "Supply at least one verified AnalysisRun.", "not_built")
    compared_authorities = (
        common_authorities if clean_filters["authority"] == "all"
        else tuple(c for c in (clean_filters["authority"],) if c in runs_by_authority)
    )
    _require(bool(compared_authorities), f"Selected authority {clean_filters['authority']} is unavailable.", "invalid_authority")

    run_id_to_auth = {runs_by_authority[code].pk: code for code in common_authorities}
    qs = AnalysisHour.objects.filter(run_id__in=list(run_id_to_auth))
    if clean_filters["month"]:
        qs = qs.filter(utc_month=clean_filters["month"])
    if clean_filters["date_from"]:
        start_d = datetime.combine(date.fromisoformat(clean_filters["date_from"]), datetime.min.time(), tzinfo=UTC)
        qs = qs.filter(interval_start_utc__gte=start_d)
    if clean_filters["date_to"]:
        end_d = datetime.combine(date.fromisoformat(clean_filters["date_to"]), datetime.min.time(), tzinfo=UTC) + timedelta(days=1)
        qs = qs.filter(interval_start_utc__lt=end_d)
    if clean_filters["season"]:
        qs = qs.filter(season=clean_filters["season"])
    if clean_filters["local_hour"] is not None:
        qs = qs.filter(local_hour=clean_filters["local_hour"])
    if clean_filters["temp_regime"]:
        qs = qs.filter(temp_regime=clean_filters["temp_regime"])

    rows_by_auth = {code: [] for code in common_authorities}
    for row in qs.values(
        "run_id", "authority_hour_id", "interval_start_utc", "utc_month", "local_date",
        "local_hour", "local_fold", "season", "actual_mw", "forecast_mw", "error_mw",
        "absolute_error_mw", "paired", "demand_anomaly_flagged", "demand_anomaly_reasons",
        "temperature_numerator", "temperature_denominator",
        "weather_contributor_count", "weather_matched", "temp_regime",
    ).iterator(chunk_size=STUDY_BATCH_SIZE):
        code = run_id_to_auth[row["run_id"]]
        row["authority"] = code
        row["interval_start_utc"] = row["interval_start_utc"].astimezone(UTC)
        rows_by_auth[code].append(row)

    exclusion_counts_by_auth = {code: Counter() for code in common_authorities}
    for run_id, reasons in qs.filter(paired=False).values_list("run_id", "exclusion_reasons").iterator(chunk_size=STUDY_BATCH_SIZE):
        code = run_id_to_auth[run_id]
        for reason in reasons:
            exclusion_counts_by_auth[code][reason] += 1

    available_by_authority = {}
    paired_sets = {}
    wm_sets = {}
    anomalies_by_auth = {}
    for code in common_authorities:
        summary = _summarize_row_group(rows_by_auth[code], demand_quality=demand_quality)
        flagged_rows = [r for r in rows_by_auth[code] if r["demand_anomaly_flagged"]]
        flagged_paired_rows = [r for r in flagged_rows if r["paired"]]
        stale_hrs = sum(1 for r in flagged_rows if "demand_stale_run" in r["demand_anomaly_reasons"])
        outlier_hrs = sum(1 for r in flagged_rows if "demand_outlier" in r["demand_anomaly_reasons"])
        anom_summary = {
            "flagged_hours": len(flagged_rows),
            "flagged_paired_hours": len(flagged_paired_rows),
            "stale_run_hours": stale_hrs,
            "outlier_hours": outlier_hrs,
            "excluded_by_mode": len(flagged_paired_rows) if demand_quality == "clean" else 0,
        }
        anomalies_by_auth[code] = anom_summary
        summary["exclusion_reason_counts"] = dict(sorted(exclusion_counts_by_auth[code].items()))
        summary["reason_counts_are_non_additive"] = True
        summary["demand_anomalies"] = anom_summary
        available_by_authority[code] = summary
        paired_sets[code] = {
            r["interval_start_utc"]
            for r in rows_by_auth[code]
            if r["paired"] and _row_matches_demand_quality(r, demand_quality)
        }
        wm_sets[code] = {
            r["interval_start_utc"]
            for r in rows_by_auth[code]
            if r["weather_matched"] and _row_matches_demand_quality(r, demand_quality)
        }

    common_paired_instants = set.intersection(*(paired_sets[c] for c in common_authorities))
    common_wm_instants = set.intersection(*(wm_sets[c] for c in common_authorities))

    common_by_authority = {}
    for code in compared_authorities:
        common_p_rows = [
            r for r in rows_by_auth[code]
            if r["paired"] and _row_matches_demand_quality(r, demand_quality)
            and r["interval_start_utc"] in common_paired_instants
        ]
        common_w_rows = [
            r for r in rows_by_auth[code]
            if r["weather_matched"] and _row_matches_demand_quality(r, demand_quality)
            and r["interval_start_utc"] in common_wm_instants
        ]
        avail = available_by_authority[code]
        common_by_authority[code] = {
            "paired_hours": len(common_p_rows),
            "weather_matched_hours": len(common_w_rows),
            "dropped_paired_hours": avail["paired_hours"] - len(common_p_rows),
            "dropped_weather_matched_hours": avail["weather_matched_hours"] - len(common_w_rows),
            "paired": summarize_pairs_from_sums(
                len(common_p_rows),
                sum(r["error_mw"] for r in common_p_rows),
                sum(r["absolute_error_mw"] for r in common_p_rows),
                sum(abs(r["actual_mw"]) for r in common_p_rows),
            ),
            "weather_matched": summarize_pairs_from_sums(
                len(common_w_rows),
                sum(r["error_mw"] for r in common_w_rows),
                sum(r["absolute_error_mw"] for r in common_w_rows),
                sum(abs(r["actual_mw"]) for r in common_w_rows),
            ),
        }

    common_hours = {
        "matched_authorities": list(common_authorities),
        "common_paired_hours": len(common_paired_instants),
        "common_weather_matched_hours": len(common_wm_instants),
        "local_filter_active": clean_filters["local_hour"] is not None or bool(clean_filters["temp_regime"]),
        "clock_offset_disclosure": (
            "Cross-authority common hours intersect exact UTC interval starts across SWPP/ERCO (America/Chicago) "
            "and MISO (fixed UTC-05:00); winter CST vs. EST local_hour filters can narrow or empty simultaneous UTC matches."
        ),
        "by_authority": common_by_authority,
    }

    use_common = clean_filters["sample_mode"] == "common"
    available_filtered = {code: available_by_authority[code] for code in compared_authorities}
    breakdowns_available = _build_breakdowns(
        rows_by_auth, compared_authorities, allowed_paired_instants=None, demand_quality=demand_quality,
    )
    breakdowns_common = _build_breakdowns(
        rows_by_auth, compared_authorities, allowed_paired_instants=common_paired_instants, demand_quality=demand_quality,
    )

    candidate_top = []
    for code in compared_authorities:
        for row in rows_by_auth[code]:
            if not row["paired"] or not _row_matches_demand_quality(row, demand_quality):
                continue
            if use_common and row["interval_start_utc"] not in common_paired_instants:
                continue
            candidate_top.append(row)

    top_rows = heapq.nsmallest(
        top_errors_limit,
        candidate_top,
        key=lambda r: (-r["absolute_error_mw"], r["interval_start_utc"], r["authority"]),
    )
    top_errors = [
        {
            "authority": r["authority"],
            "authority_hour_id": r["authority_hour_id"],
            "interval_start_utc": _instant(r["interval_start_utc"]),
            "utc_month": r["utc_month"],
            "local_date": r["local_date"].isoformat(),
            "local_hour": r["local_hour"],
            "local_fold": r["local_fold"],
            "season": r["season"],
            "actual_mw": r["actual_mw"],
            "forecast_mw": r["forecast_mw"],
            "error_mw": r["error_mw"],
            "absolute_error_mw": r["absolute_error_mw"],
            "demand_anomaly_flagged": bool(r["demand_anomaly_flagged"]),
            "demand_anomaly_reasons": list(r["demand_anomaly_reasons"]),
            "temperature_numerator": r["temperature_numerator"],
            "temperature_denominator": r["temperature_denominator"],
            "weather_contributor_count": r["weather_contributor_count"],
            "weather_matched": r["weather_matched"],
            "temp_regime": r["temp_regime"],
        }
        for r in top_rows
    ]

    all_failed_gates = []
    gates_by_authority = {}
    for code in compared_authorities:
        qg = runs_by_authority[code].results["quality_gates"]
        gates_by_authority[code] = qg
        all_failed_gates.extend(qg["failed_gates"])

    compared_anomalies = {code: anomalies_by_auth[code] for code in compared_authorities}
    return {
        "filters": clean_filters,
        "compared_authorities": list(compared_authorities),
        "available_by_authority": available_filtered,
        "common_hours": common_hours,
        "breakdowns": {
            "available": breakdowns_available,
            "common": breakdowns_common,
        },
        "active_breakdowns": breakdowns_common if use_common else breakdowns_available,
        "top_errors": top_errors,
        "demand_anomalies": {
            "mode": demand_quality,
            "total_flagged_hours": sum(v["flagged_hours"] for v in compared_anomalies.values()),
            "total_flagged_paired_hours": sum(v["flagged_paired_hours"] for v in compared_anomalies.values()),
            "total_stale_run_hours": sum(v["stale_run_hours"] for v in compared_anomalies.values()),
            "total_outlier_hours": sum(v["outlier_hours"] for v in compared_anomalies.values()),
            "by_authority": compared_anomalies,
        },
        "quality_gates": {
            "by_authority": gates_by_authority,
            "failed_gates": all_failed_gates,
            "all_gates_passed": len(all_failed_gates) == 0,
        },
        "caveats": list(STUDY_CAVEATS),
    }
