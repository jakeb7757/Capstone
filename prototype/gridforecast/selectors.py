"""Read prepared reliability results and their evidence for Django (ADRs 0016/0037/0057)."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP, localcontext
import json
import re
from urllib.parse import urlencode

from django.db import transaction
from django.urls import reverse

from gridforecast import modeling, reliability, study_reliability
from gridforecast.availability import CLOSER_LAG_FEATURE_NAMES, FEATURE_NAMES
from gridforecast.charts import ALLOWED_CHARTS
from gridforecast.ingestion.eia_csv import SCOPE
from gridforecast.ingestion.eia_study import AUTHORITIES
from gridforecast.models import (
    AnalysisHour, DemandObservation, PublishedForecastObservation, QualityIssue,
    SelectionDecision, SeriesDefinition, SourceArtifact, SourceRecord, SourceRetrieval,
    StationHour, WeatherContributor, WeatherProxyMembership,
)
from gridforecast.models.analysis import ANALYSIS_SEASONS, TEMP_REGIMES


def display_fraction(value):
    """Round an exact saved fraction for display only; None is never zero."""
    if value is None:
        return None
    numerator, denominator = value["numerator"], value["denominator"]
    with localcontext() as context:
        context.prec = max(28, len(str(abs(numerator))) + len(str(denominator)) + 8)
        rounded = (Decimal(numerator) / Decimal(denominator)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(abs(rounded) if rounded == 0 else rounded, ".2f")


def _metric(label, fraction, reason, units):
    return {"label": label, "value": display_fraction(fraction), "exact": fraction,
            "reason": reason, "units": units}


def _unavailable(reason):
    if reason == "not_built":
        message = "Reliability analysis has not been prepared."
        action = "After verifying the documented import, review and weather prerequisites, run analyze_reliability_slice separately."
    elif reason == "stale_run":
        message = "The saved analysis does not match the current reviewed inputs."
        action = "Inspect the changed inputs and complete any required review before explicitly preparing a new analysis."
    elif reason == "corrupt_run":
        message = "The saved analysis or its retained evidence could not be verified."
        action = "Inspect the retained evidence before attempting preparation; this page does not repair or replace it."
    else:
        message = "A required source, reviewed selection or weather prerequisite is unavailable or unverifiable."
        action = "Follow the bounded preparation instructions in prototype/README.md and inspect the reported reason."
    return {"available": False, "scope": dict(SCOPE), "reason": reason,
            "message": message, "action": action}


@transaction.atomic
def reliability_page():
    """Return template data from one verified current run, without preparation.

    The existing read service verifies current evidence. Related provenance is
    loaded in batches within the same transaction; contributors never join onto
    the hourly result rows, so they cannot multiply the analytical sample.
    """
    run, reason = reliability.current_reliability_run()
    if run is None:
        return _unavailable(reason)

    samples = []
    for key, label in (("paired", "Paired electricity sample"),
                       ("weather_matched", "Weather-matched sample")):
        sample = run.results["samples"][key]
        samples.append({"key": key, "label": label, "count": sample["count"], "metrics": [
            _metric("MAE", sample["mae_mw"], sample["metric_reason"], "MW"),
            _metric("Signed bias", sample["bias_mw"], sample["metric_reason"], "MW"),
            _metric("WAPE", sample["wape_percent"], sample["wape_reason"], "%"),
        ]})

    contributors = defaultdict(list)
    weather_records = set()
    for contributor in WeatherContributor.objects.filter(
            authority_weather_hour__run_id=run.weather_proxy_run_id).select_related(
                "station_hour__candidate", "station_hour__station").order_by(
                    "authority_weather_hour_id", "station_hour__station_id"):
        slot = contributor.station_hour
        candidate = slot.candidate
        weather_records.add(candidate.source_record_id)
        contributors[contributor.authority_weather_hour_id].append({
            "station": slot.station.ghcnh_id, "candidate_id": candidate.pk,
            "station_hour_id": slot.pk, "decision_id": slot.review_decision_id,
            "source_record_id": candidate.source_record_id,
            "observed_at": candidate.observed_at_utc,
            "temperature_tenths_c": candidate.temperature_tenths_c,
            "weight_numerator": contributor.effective_weight_numerator,
            "weight_denominator": contributor.effective_weight_denominator,
        })

    rows, record_ids = [], set(weather_records)
    entries = {e["authority_hour_id"]: e for e in run.input_evidence["entries"]}
    for result in run.results["rows"]:
        traces = []
        for product, label in (("D", "Actual demand"), ("DF", "Archived forecast")):
            family = entries[result["authority_hour_id"]][product]
            selected = next((c for c in family["candidates"]
                             if c["id"] == family["selected_candidate_id"]), None)
            if selected is not None:
                record_ids.add(selected["source_record_id"])
            traces.append({"label": label, "candidate": selected,
                           "decision": family["latest_decision"],
                           "selection_reason": family["selection_reason"],
                           "exclusion_reasons": family["exclusion_reasons"]})
        weather = result["weather"]
        fraction = None if weather["temperature_numerator"] is None else {
            "numerator": weather["temperature_numerator"], "denominator": weather["temperature_denominator"]}
        rows.append({**result, "temperature_display": display_fraction(fraction),
                     "temperature_exact": fraction, "electricity": traces,
                     "contributors": contributors[weather["id"]]})

    records = list(SourceRecord.objects.filter(pk__in=record_ids).select_related(
        "import_run").order_by("pk"))
    imports = {r.import_run_id: r.import_run for r in records}
    parent_hashes = {i.configuration.get("parent_sha256") for i in imports.values()} - {None}
    artifact_ids = {i.artifact_id for i in imports.values()}
    # Parent acquisition events describe the original files; extracts may have
    # no retrieval of their own because they were constructed locally.
    parents = list(SourceArtifact.objects.filter(sha256__in=parent_hashes).order_by("pk"))
    artifact_ids.update(a.pk for a in parents)
    artifacts = list(SourceArtifact.objects.filter(pk__in=artifact_ids).order_by("pk"))
    acquisitions = defaultdict(list)
    for event in SourceRetrieval.objects.filter(artifact_id__in=artifact_ids).order_by("retrieved_at", "pk"):
        acquisitions[event.artifact_id].append(event)

    sources = []
    for record in records:
        raw = record.raw_payload
        # Only the source fields needed for this trace, never a raw-manifest dump.
        if "UTC Time at End of Hour" in raw:
            fields = [(key, raw.get(key)) for key in (
                "Balancing Authority", "UTC Time at End of Hour", "Local Time at End of Hour",
                "Demand (MW)", "Demand Forecast (MW)")]
        else:
            fields = [(key, raw.get(key)) for key in (
                "STATION", "Year", "Month", "Day", "Hour", "Minute", "temperature",
                "temperature_Quality_Code", "temperature_Report_Type")]
        sources.append({"id": record.pk, "import_id": record.import_run_id,
                        "locator": record.locator,
                        "original_locator": json.dumps(record.original_locator, sort_keys=True),
                        "fields": fields})

    return {"available": True, "scope": dict(SCOPE), "run": run, "samples": samples,
            "summary": run.results["summary"], "rows": rows, "caveats": run.results["caveats"],
            "sources": sources, "imports": [imports[pk] for pk in sorted(imports)],
            "artifacts": [{"artifact": a, "retrievals": acquisitions[a.pk]} for a in artifacts]}


ALLOWED_FILTER_KEYS = frozenset({
    "authority", "month", "date_from", "date_to", "season", "local_hour", "temp_regime", "sample_mode",
})
ALLOWED_TRACE_LOOKUP_KEYS = frozenset({"authority", "utc_hour"})
TRACE_UTC_RE = re.compile(r"\A(\d{4})-(\d{2})-(\d{2})T(\d{2}):00:00Z\Z")

AUTHORITY_LABELS = {
    "SWPP": "SWPP / Southwest Power Pool",
    "MISO": "MISO / Midcontinent ISO",
    "ERCO": "ERCO / Electric Reliability Council of Texas",
}
AUTHORITY_CLOCK_LABELS = {
    "SWPP": "America/Chicago (CDT/CST)",
    "MISO": "Fixed UTC-05:00 (EST)",
    "ERCO": "America/Chicago (CDT/CST)",
}
SEASON_LABELS = {
    "winter": "Winter (Jan, Feb, Dec 2025)",
    "spring": "Spring (Mar–May 2025)",
    "summer": "Summer (Jun–Aug 2025)",
    "fall": "Fall (Sep–Nov 2025)",
}
TEMP_REGIME_LABELS = {
    "freezing": "Freezing (<0 °C)",
    "cool": "Cool (0 to <10 °C)",
    "mild": "Mild (10 to <18 °C)",
    "warm": "Warm (18 to <28 °C)",
    "hot": "Hot (>=28 °C)",
    "missing": "Missing proxy (retained)",
}
CHART_SPECS = (
    (
        "monthly_error",
        "Monthly reliability (MAE & signed bias)",
        "Monthly MAE and signed bias chart across compared authorities",
    ),
    (
        "diurnal_profile",
        "Diurnal operating-hour profile (00–23)",
        "Local operating-hour MAE and signed bias chart",
    ),
    (
        "temp_regime",
        "Observed airport temperature-proxy regime profile",
        "Temperature-regime MAE and signed bias chart",
    ),
)
FILTER_OPTIONS = {
    "authorities": [("all", "All authorities (SWPP, MISO, ERCO)")] + [
        (code, AUTHORITY_LABELS[code]) for code in AUTHORITIES
    ],
    "months": [("", "All 2025 months")] + [(m, m) for m in study_reliability.VALID_MONTHS],
    "seasons": [("", "All seasons")] + [(s, SEASON_LABELS[s]) for s in ANALYSIS_SEASONS],
    "local_hours": [("", "All local hours (00–23)")] + [(str(h), f"{h:02d}:00") for h in range(24)],
    "temp_regimes": [("", "All observed proxy regimes")] + [
        (r, TEMP_REGIME_LABELS[r]) for r in TEMP_REGIMES
    ],
    "sample_modes": [
        ("available", "Per-authority available eligible hours"),
        ("common", "Cross-authority UTC common hours only"),
    ],
}


def validate_http_filter_params(raw_params=None):
    """Validate GET query keys and allow-listed filter values with zero silent coercion."""
    params = raw_params if raw_params is not None else {}
    errors = {}
    single_values = {}
    form_values = {}

    raw_keys = list(params.keys())
    unknown = sorted(set(raw_keys) - ALLOWED_FILTER_KEYS)
    if unknown:
        errors["query"] = f"Unsupported query parameter(s): {', '.join(unknown)}."

    has_getlist = hasattr(params, "getlist")
    for key in ALLOWED_FILTER_KEYS:
        if has_getlist and key in params:
            vals = params.getlist(key)
            if len(vals) > 1:
                errors[key] = f"Supply at most one value for '{key}'."
                form_values[key] = str(vals[0]).strip()
                single_values[key] = ""
                continue
        raw_val = params.get(key, "")
        text = "" if raw_val is None else str(raw_val).strip()
        form_values[key] = text
        single_values[key] = text

    clean_filters, value_errors = study_reliability.validate_filter_params(single_values)
    for key, msg in value_errors.items():
        errors.setdefault(key, msg)

    if not errors:
        form_values["authority"] = clean_filters["authority"]
        form_values["month"] = clean_filters["month"]
        form_values["date_from"] = clean_filters["date_from"]
        form_values["date_to"] = clean_filters["date_to"]
        form_values["season"] = clean_filters["season"]
        form_values["local_hour"] = "" if clean_filters["local_hour"] is None else str(clean_filters["local_hour"])
        form_values["temp_regime"] = clean_filters["temp_regime"]
        form_values["sample_mode"] = clean_filters["sample_mode"]

    return clean_filters, errors, form_values


def _study_unavailable(statuses):
    reason = "not_built"
    authority_statuses = []
    for code in AUTHORITIES:
        if code not in statuses:
            continue
        run_obj, code_status = statuses[code]
        if code_status != "current" and reason == "not_built":
            reason = code_status
        authority_statuses.append({
            "authority": code,
            "status": code_status,
            "run_id": run_obj.pk if run_obj is not None else None,
        })
    if reason == "not_built":
        message = "Full-study three-authority reliability analysis has not been prepared."
        action = "Prepare study imports/reviews/proxies and run analyze_study_reliability --settings=config.study_settings."
    elif reason == "stale_run":
        message = "Saved full-study reliability analysis does not match current reviewed inputs."
        action = "Inspect changed inputs/reviews before running analyze_study_reliability --settings=config.study_settings."
    elif reason == "corrupt_run":
        message = "Saved full-study analysis runs or hourly rows failed integrity verification."
        action = "Inspect retained AnalysisRun and AnalysisHour evidence; HTTP delivery never repairs corrupt runs."
    elif reason == "development_database":
        message = "Development slice database detected instead of the full-study database."
        action = "Launch Django with --settings=config.study_settings against db.study.sqlite3."
    else:
        message = "A required full-study source, review, or weather proxy prerequisite is unavailable or unverifiable."
        action = "Verify study prerequisites and run analyze_study_reliability --settings=config.study_settings."

    return {
        "available": False,
        "valid_filters": True,
        "reason": reason,
        "authority_statuses": authority_statuses,
        "message": message,
        "action": action,
        "caveats": list(study_reliability.STUDY_CAVEATS),
    }


def _format_sample_metrics(sample_dict):
    return [
        _metric("MAE", sample_dict["mae_mw"], sample_dict["metric_reason"], "MW"),
        _metric("Signed bias", sample_dict["bias_mw"], sample_dict["metric_reason"], "MW"),
        _metric("WAPE", sample_dict["wape_percent"], sample_dict["wape_reason"], "%"),
    ]


def _format_breakdown_table(breakdown_map, authorities, *, label_map=None):
    rows = []
    for key, auth_map in breakdown_map.items():
        display_key = label_map.get(key, key) if label_map else key
        cells = []
        for code in authorities:
            group = auth_map.get(code, {})
            paired = group.get("paired", {})
            wm = group.get("weather_matched", {})
            cells.append({
                "authority": code,
                "count": paired.get("count", 0),
                "mae": display_fraction(paired.get("mae_mw")),
                "mae_exact": paired.get("mae_mw"),
                "bias": display_fraction(paired.get("bias_mw")),
                "bias_exact": paired.get("bias_mw"),
                "wape": display_fraction(paired.get("wape_percent")),
                "wape_exact": paired.get("wape_percent"),
                "wape_reason": paired.get("wape_reason", ""),
                "metric_reason": paired.get("metric_reason", ""),
                "wm_count": wm.get("count", 0),
                "wm_mae": display_fraction(wm.get("mae_mw")),
            })
        rows.append({"key": key, "label": display_key, "cells": cells})
    return rows


def _chart_query_string(clean_filters):
    pairs = []
    if clean_filters["authority"] != "all":
        pairs.append(("authority", clean_filters["authority"]))
    for key in ("month", "date_from", "date_to", "season", "temp_regime"):
        if clean_filters[key]:
            pairs.append((key, clean_filters[key]))
    if clean_filters["local_hour"] is not None:
        pairs.append(("local_hour", str(clean_filters["local_hour"])))
    if clean_filters["sample_mode"] != "available":
        pairs.append(("sample_mode", clean_filters["sample_mode"]))
    return urlencode(pairs)


def study_dashboard_page(raw_params=None):
    """Return read-only context for the 2025 three-authority reliability dashboard."""
    clean_filters, errors, form_values = validate_http_filter_params(raw_params)
    if errors:
        return {
            "status": 400,
            "available": True,
            "valid_filters": False,
            "filters": clean_filters,
            "form_values": form_values,
            "filter_errors": errors,
            "filter_error_list": list(errors.items()),
            "filter_options": FILTER_OPTIONS,
            "caveats": list(study_reliability.STUDY_CAVEATS),
        }

    with transaction.atomic():
        statuses = study_reliability.current_study_reliability_runs(verify_live_inputs=False)
        if any(statuses[code][0] is None for code in AUTHORITIES):
            return {"status": 503, **_study_unavailable(statuses)}
        runs_by_authority = {code: statuses[code][0] for code in AUTHORITIES}
        payload = study_reliability.query_study_reliability(
            runs_by_authority, filters=clean_filters, top_errors_limit=25,
        )

    compared = payload["compared_authorities"]
    authority_cards = []
    runs = []
    for code in compared:
        run_obj = runs_by_authority[code]
        runs.append({"authority": code, "run": run_obj})
        avail = payload["available_by_authority"][code]
        common = payload["common_hours"]["by_authority"][code]
        authority_cards.append({
            "authority": code,
            "label": AUTHORITY_LABELS[code],
            "operating_clock": AUTHORITY_CLOCK_LABELS[code],
            "available": {
                "expected_hours": avail["expected_hours"],
                "paired_hours": avail["paired_hours"],
                "excluded_pair_hours": avail["excluded_pair_hours"],
                "weather_matched_hours": avail["weather_matched_hours"],
                "paired_hours_without_weather": avail["paired_hours_without_weather"],
                "paired_metrics": _format_sample_metrics(avail["paired"]),
                "weather_matched_metrics": _format_sample_metrics(avail["weather_matched"]),
                "exclusion_reason_counts": sorted(avail["exclusion_reason_counts"].items()),
            },
            "common": {
                "paired_hours": common["paired_hours"],
                "weather_matched_hours": common["weather_matched_hours"],
                "dropped_paired_hours": common["dropped_paired_hours"],
                "dropped_weather_matched_hours": common["dropped_weather_matched_hours"],
                "paired_metrics": _format_sample_metrics(common["paired"]),
                "weather_matched_metrics": _format_sample_metrics(common["weather_matched"]),
            },
        })

    query_suffix = _chart_query_string(clean_filters)
    charts = []
    for slug, title, alt in CHART_SPECS:
        base_url = reverse("reliability-chart", kwargs={"chart_name": slug})
        url = f"{base_url}?{query_suffix}" if query_suffix else base_url
        charts.append({"slug": slug, "title": title, "alt": alt, "url": url})

    active = payload["active_breakdowns"]
    hour_labels = {str(h): f"{h:02d}:00" for h in range(24)}
    breakdowns = {
        "by_season": _format_breakdown_table(active["by_season"], compared, label_map=SEASON_LABELS),
        "by_temp_regime": _format_breakdown_table(active["by_temp_regime"], compared, label_map=TEMP_REGIME_LABELS),
        "by_month": _format_breakdown_table(active["by_month"], compared),
        "by_local_hour": _format_breakdown_table(active["by_local_hour"], compared, label_map=hour_labels),
    }

    top_errors = []
    for row in payload["top_errors"]:
        fraction = None if row["temperature_numerator"] is None else {
            "numerator": row["temperature_numerator"],
            "denominator": row["temperature_denominator"],
        }
        top_errors.append({
            **row,
            "temperature_display": display_fraction(fraction),
            "temperature_exact": fraction,
            "temp_regime_label": TEMP_REGIME_LABELS.get(row["temp_regime"], row["temp_regime"]),
            "trace_url": reverse(
                "hour-trace-detail",
                kwargs={"authority": row["authority"], "utc_hour": row["interval_start_utc"]},
            ),
        })

    failed_gates = []
    for gate in payload["quality_gates"]["failed_gates"]:
        failed_gates.append({
            **gate,
            "coverage_display": display_fraction(gate["coverage_percent"]),
        })

    return {
        "status": 200,
        "available": True,
        "valid_filters": True,
        "filters": clean_filters,
        "form_values": form_values,
        "filter_errors": {},
        "filter_error_list": [],
        "filter_options": FILTER_OPTIONS,
        "compared_authorities": compared,
        "sample_mode_label": (
            "Cross-authority UTC common hours"
            if clean_filters["sample_mode"] == "common"
            else "Per-authority available hours"
        ),
        "authority_cards": authority_cards,
        "common_hours": payload["common_hours"],
        "charts": charts,
        "breakdowns": breakdowns,
        "top_errors": top_errors,
        "failed_gates": failed_gates,
        "all_gates_passed": payload["quality_gates"]["all_gates_passed"],
        "full_audit_failed_count": 16,
        "caveats": payload["caveats"],
        "runs": runs,
    }


def study_chart_data(chart_name, raw_params=None):
    """Validate chart slug and filters, then query verified study breakdown payload."""
    if chart_name not in ALLOWED_CHARTS:
        return {"status": 404, "message": f"Unknown reliability chart: {chart_name}"}

    clean_filters, errors, _ = validate_http_filter_params(raw_params)
    if errors:
        error_text = "; ".join(f"{k}: {v}" for k, v in errors.items())
        return {"status": 400, "message": f"Invalid chart filter parameters ({error_text})."}

    with transaction.atomic():
        statuses = study_reliability.current_study_reliability_runs(verify_live_inputs=False)
        if any(statuses[code][0] is None for code in AUTHORITIES):
            unavail = _study_unavailable(statuses)
            return {"status": 503, "message": f"{unavail['message']} ({unavail['reason']})"}
        runs_by_authority = {code: statuses[code][0] for code in AUTHORITIES}
        payload = study_reliability.query_study_reliability(
            runs_by_authority, filters=clean_filters, top_errors_limit=0,
        )

    return {"status": 200, "payload": payload}


def parse_trace_utc_hour(raw_value):
    """Strictly parse canonical YYYY-MM-DDTHH:00:00Z whole-UTC-hour timestamps."""
    text = "" if raw_value is None else str(raw_value).strip()
    match = TRACE_UTC_RE.fullmatch(text)
    if not match:
        return None, "", "UTC hour must be formatted as YYYY-MM-DDTHH:00:00Z on an exact UTC hour."
    year, month, day, hour = (int(part) for part in match.groups())
    try:
        dt = datetime(year, month, day, hour, tzinfo=UTC)
    except ValueError:
        return None, "", "Invalid calendar date or hour in UTC timestamp."
    return dt, dt.isoformat().replace("+00:00", "Z"), ""


def _format_raw_field(value):
    if value is None:
        return "None (null)"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value)


def _trace_lookup_defaults(authority="", utc_hour=""):
    return {
        "authority": authority,
        "utc_hour": utc_hour,
        "authorities": [(code, AUTHORITY_LABELS[code]) for code in AUTHORITIES],
    }


def hour_trace_lookup_page(raw_params=None):
    """Handle /trace/ lookup form or dispatch valid authority+utc_hour requests."""
    params = raw_params if raw_params is not None else {}
    errors = {}
    has_getlist = hasattr(params, "getlist")

    unknown = sorted(set(params.keys()) - ALLOWED_TRACE_LOOKUP_KEYS)
    if unknown:
        errors["query"] = f"Unsupported trace parameter(s): {', '.join(unknown)}."

    def read_single(key):
        if has_getlist and key in params and len(params.getlist(key)) > 1:
            errors[key] = f"Supply at most one value for '{key}'."
            return str(params.getlist(key)[0]).strip()
        raw = params.get(key, "")
        return "" if raw is None else str(raw).strip()

    raw_authority = read_single("authority")
    raw_utc_hour = read_single("utc_hour")

    if errors:
        return {
            "status": 400,
            "available": True,
            "mode": "invalid",
            "errors": list(errors.items()),
            "lookup": _trace_lookup_defaults(raw_authority, raw_utc_hour),
            "caveats": list(study_reliability.STUDY_CAVEATS),
        }

    if not raw_authority and not raw_utc_hour:
        with transaction.atomic():
            statuses = study_reliability.current_study_reliability_runs(verify_live_inputs=False)
            if any(statuses[code][0] is None for code in AUTHORITIES):
                unavail = _study_unavailable(statuses)
                return {
                    "status": 503,
                    **unavail,
                    "mode": "unavailable",
                    "lookup": _trace_lookup_defaults(),
                }
            runs = {code: statuses[code][0] for code in AUTHORITIES}
            sample = study_reliability.query_study_reliability(runs, top_errors_limit=5)
        examples = [
            {
                **row,
                "trace_url": reverse(
                    "hour-trace-detail",
                    kwargs={"authority": row["authority"], "utc_hour": row["interval_start_utc"]},
                ),
            }
            for row in sample["top_errors"]
        ]
        return {
            "status": 200,
            "available": True,
            "mode": "lookup",
            "lookup": _trace_lookup_defaults(),
            "examples": examples,
            "caveats": list(study_reliability.STUDY_CAVEATS),
        }

    if not raw_authority:
        errors["authority"] = "Choose SWPP, MISO, or ERCO."
    if not raw_utc_hour:
        errors["utc_hour"] = "Enter a UTC hour formatted as YYYY-MM-DDTHH:00:00Z."
    if errors:
        return {
            "status": 400,
            "available": True,
            "mode": "invalid",
            "errors": list(errors.items()),
            "lookup": _trace_lookup_defaults(raw_authority, raw_utc_hour),
            "caveats": list(study_reliability.STUDY_CAVEATS),
        }

    return hour_trace_page(raw_authority, raw_utc_hour)


def hour_trace_page(authority_code, utc_hour_str):
    """Return read-only record-to-source lineage context for one authority and UTC hour."""
    code = "" if authority_code is None else str(authority_code).strip()
    raw_utc = "" if utc_hour_str is None else str(utc_hour_str).strip()
    errors = []

    if code not in AUTHORITIES:
        errors.append(("authority", f"Unsupported authority '{code}'. Choose SWPP, MISO, or ERCO."))
    target_utc, normalized_utc, utc_error = parse_trace_utc_hour(raw_utc)
    if utc_error:
        errors.append(("utc_hour", utc_error))
    if errors:
        return {
            "status": 400,
            "available": True,
            "mode": "invalid",
            "errors": errors,
            "lookup": _trace_lookup_defaults(code, raw_utc),
            "caveats": list(study_reliability.STUDY_CAVEATS),
        }

    with transaction.atomic():
        statuses = study_reliability.current_study_reliability_runs(
            authorities=code, verify_live_inputs=False,
        )
        run, reason = statuses[code]
        if run is None:
            unavail = _study_unavailable(statuses)
            return {
                "status": 503,
                **unavail,
                "mode": "unavailable",
                "lookup": _trace_lookup_defaults(code, normalized_utc),
            }

        ah = (
            AnalysisHour.objects.filter(run=run, interval_start_utc=target_utc)
            .select_related(
                "run__authority",
                "run__weather_proxy_run__definition",
                "authority_hour",
                "demand_observation",
                "forecast_observation",
                "demand_decision",
                "forecast_decision",
                "authority_weather_hour",
            )
            .first()
        )
        if ah is None:
            return {
                "status": 404,
                "available": True,
                "mode": "not_found",
                "message": (
                    f"No prepared study reliability row exists for {code} at {normalized_utc} "
                    f"within [{run.start_utc.astimezone(UTC).isoformat().replace('+00:00', 'Z')}, "
                    f"{run.end_utc.astimezone(UTC).isoformat().replace('+00:00', 'Z')})."
                ),
                "lookup": _trace_lookup_defaults(code, normalized_utc),
                "caveats": list(study_reliability.STUDY_CAVEATS),
            }

        series_by_product = {
            s.product: s
            for s in SeriesDefinition.objects.filter(
                authority_id=run.authority_id, product__in=("D", "DF"),
            )
        }
        record_ids = set()
        artifact_ids = set()

        electricity_traces = []
        for product, label, cand_model, sel_cand_id, sel_dec_id in (
            ("D", "Actual demand (D)", DemandObservation, ah.demand_observation_id, ah.demand_decision_id),
            ("DF", "Archived published forecast (DF)", PublishedForecastObservation, ah.forecast_observation_id, ah.forecast_decision_id),
        ):
            series_obj = series_by_product.get(product)
            candidates = []
            decisions = []
            issues = []
            if series_obj is not None:
                for cand in cand_model.objects.filter(
                    series=series_obj, authority_hour=ah.authority_hour,
                ).order_by("pk"):
                    record_ids.add(cand.source_record_id)
                    candidates.append({
                        "id": cand.pk,
                        "value_mw": cand.value_mw,
                        "source_value_field": cand.source_value_field,
                        "source_record_id": cand.source_record_id,
                        "is_selected": cand.pk == sel_cand_id,
                    })
                for dec in SelectionDecision.objects.filter(
                    series=series_obj, authority_hour=ah.authority_hour,
                ).order_by("sequence"):
                    decisions.append({
                        "id": dec.pk,
                        "sequence": dec.sequence,
                        "outcome": dec.outcome,
                        "chosen_candidate_id": (
                            dec.demand_candidate_id if product == "D" else dec.forecast_candidate_id
                        ),
                        "is_active": dec.pk == sel_dec_id,
                        "reviewer": dec.reviewer,
                        "reason": dec.reason,
                        "decided_at": dec.decided_at,
                        "reviewed_evidence": json.dumps(dec.reviewed_evidence, sort_keys=True),
                    })
                for iss in QualityIssue.objects.filter(
                    series=series_obj, authority_hour=ah.authority_hour,
                ).order_by("pk"):
                    if iss.source_record_id is not None:
                        record_ids.add(iss.source_record_id)
                    issues.append({
                        "id": iss.pk,
                        "code": iss.code,
                        "message": iss.message,
                        "source_record_id": iss.source_record_id,
                        "created_at": iss.created_at,
                    })

            product_exclusions = [
                r for r in ah.exclusion_reasons if r.startswith(f"{product}:")
            ]
            electricity_traces.append({
                "product": product,
                "label": label,
                "selected_candidate_id": sel_cand_id,
                "selected_decision_id": sel_dec_id,
                "product_exclusions": product_exclusions,
                "candidates": candidates,
                "decisions": decisions,
                "issues": issues,
            })

        awh = ah.authority_weather_hour
        proxy_def = run.weather_proxy_run.definition
        memberships = list(
            WeatherProxyMembership.objects.filter(definition=proxy_def)
            .select_related("station", "homr_artifact")
            .order_by("ordinal")
        )
        slots_by_station = {
            slot.station_id: slot
            for slot in StationHour.objects.filter(
                run_id=run.weather_proxy_run_id,
                authority_hour_id=ah.authority_hour_id,
            ).select_related("station", "candidate", "review_decision")
        }
        contrib_by_slot = {
            wc.station_hour_id: wc
            for wc in WeatherContributor.objects.filter(authority_weather_hour=awh)
        }

        station_slots = []
        for member in memberships:
            artifact_ids.add(member.homr_artifact_id)
            slot = slots_by_station.get(member.station_id)
            contrib = contrib_by_slot.get(slot.pk) if slot is not None else None
            cand = slot.candidate if slot is not None else None
            dec = slot.review_decision if slot is not None else None
            if cand is not None:
                record_ids.add(cand.source_record_id)
            reviewed_cand_count = (
                len(dec.reviewed_evidence.get("candidates", []))
                if dec is not None and isinstance(dec.reviewed_evidence, dict)
                else 0
            )
            station_slots.append({
                "ordinal": member.ordinal,
                "icao": member.icao,
                "ghcnh_id": member.station.ghcnh_id,
                "homr_artifact_id": member.homr_artifact_id,
                "slot": slot,
                "candidate": cand,
                "decision": dec,
                "reviewed_candidate_count": reviewed_cand_count,
                "contributor": contrib,
            })

        records = list(
            SourceRecord.objects.filter(pk__in=record_ids)
            .select_related("import_run__artifact")
            .order_by("pk")
        )
        imports_map = {r.import_run_id: r.import_run for r in records}
        parent_hashes = set()
        for imp in imports_map.values():
            artifact_ids.add(imp.artifact_id)
            if isinstance(imp.configuration, dict):
                for hash_key in ("parent_sha256", "homr_sha256", "homr_stored_sha256", "locator_sha256"):
                    digest = imp.configuration.get(hash_key)
                    if isinstance(digest, str) and len(digest) == 64:
                        parent_hashes.add(digest)

        if parent_hashes:
            for parent_art in SourceArtifact.objects.filter(sha256__in=parent_hashes).order_by("pk"):
                artifact_ids.add(parent_art.pk)

        artifacts = list(SourceArtifact.objects.filter(pk__in=artifact_ids).order_by("pk"))
        retrievals_by_artifact = defaultdict(list)
        for event in SourceRetrieval.objects.filter(artifact_id__in=artifact_ids).order_by("retrieved_at", "pk"):
            retrievals_by_artifact[event.artifact_id].append(event)

        sources = []
        for rec in records:
            payload_items = (
                sorted((str(k), _format_raw_field(v)) for k, v in rec.raw_payload.items())
                if isinstance(rec.raw_payload, dict)
                else [("raw_payload", _format_raw_field(rec.raw_payload))]
            )
            sources.append({
                "id": rec.pk,
                "import_id": rec.import_run_id,
                "locator": rec.locator,
                "original_locator": json.dumps(rec.original_locator, sort_keys=True),
                "fields": payload_items,
            })

    temp_fraction = (
        None
        if ah.temperature_numerator is None
        else {"numerator": ah.temperature_numerator, "denominator": ah.temperature_denominator}
    )

    return {
        "status": 200,
        "available": True,
        "mode": "detail",
        "authority": code,
        "authority_label": AUTHORITY_LABELS[code],
        "operating_clock": AUTHORITY_CLOCK_LABELS[code],
        "utc_hour": normalized_utc,
        "permalink": reverse("hour-trace-detail", kwargs={"authority": code, "utc_hour": normalized_utc}),
        "lookup": _trace_lookup_defaults(code, normalized_utc),
        "run": run,
        "hour": ah,
        "season_label": SEASON_LABELS.get(ah.season, ah.season),
        "temp_regime_label": TEMP_REGIME_LABELS.get(ah.temp_regime, ah.temp_regime),
        "temperature_display": display_fraction(temp_fraction),
        "temperature_exact": temp_fraction,
        "weather_hour": awh,
        "proxy_definition": proxy_def,
        "electricity_traces": electricity_traces,
        "station_slots": station_slots,
        "sources": sources,
        "imports": [imports_map[pk] for pk in sorted(imports_map)],
        "artifacts": [{"artifact": art, "retrievals": retrievals_by_artifact[art.pk]} for art in artifacts],
        "caveats": list(study_reliability.STUDY_CAVEATS),
    }


def _fmt_decimal_str(value_str, *, places=2):
    if value_str is None:
        return None
    quant = Decimal(10) ** (-places)
    rounded = Decimal(value_str).quantize(quant, rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = Decimal(0).quantize(quant)
    return format(rounded, f",.{places}f")


def _study_models_unavailable(statuses):
    reason = "not_built"
    authority_statuses = []
    for code in AUTHORITIES:
        if code not in statuses:
            continue
        run_obj, code_status = statuses[code]
        if code_status != "verified" and reason == "not_built":
            reason = code_status
        authority_statuses.append({
            "authority": code,
            "status": code_status,
            "run_id": run_obj.pk if run_obj is not None else None,
        })
    if reason == "not_built":
        message = "Phase 4 modeling runs have not been prepared."
        action = "Prepare full-study EIA/NOAA data and run run_study_modeling --settings=config.study_settings."
    elif reason == "stale_run":
        message = "Saved Phase 4 modeling runs do not match current reviewed inputs."
        action = "Inspect changed inputs/reviews before re-running run_study_modeling --settings=config.study_settings."
    elif reason == "corrupt_run":
        message = "Saved ModelRun, AvailabilityCheck, or Prediction rows failed verification."
        action = "Inspect retained modeling tables; HTTP views never repair corrupt runs."
    elif reason == "development_database":
        message = "Development slice database detected instead of the full-study database."
        action = "Launch Django with --settings=config.study_settings against db.study.sqlite3."
    else:
        message = "A required Phase 4 modeling prerequisite is unavailable or unverifiable."
        action = "Verify study inputs and run run_study_modeling --settings=config.study_settings."

    return {
        "status": 503,
        "available": False,
        "reason": reason,
        "authority_statuses": authority_statuses,
        "message": message,
        "action": action,
        "experiment_label": modeling.EXPERIMENT_DISPLAY_LABEL,
        "caveats": list(modeling.MODELING_CAVEATS),
    }


@transaction.atomic
def study_models_page():
    """Read-only selector for persisted Phase 4 six-comparator evaluation (/models/)."""
    statuses = modeling.current_study_modeling_runs(verify_live_inputs=False)
    if any(run is None for run, _ in statuses.values()):
        return _study_models_unavailable(statuses)

    runs_by_auth = {code: statuses[code][0] for code in AUTHORITIES}
    headline_rows = []
    seven_way_rows = []
    funnel_rows = []
    failed_gates = []
    provenance_runs = []

    for code in AUTHORITIES:
        run = runs_by_auth[code]
        res = run.results
        models_coef = run.coefficients["models"]
        ridge_cv = run.preprocessing["ridge_cv"]
        quant_cv = run.preprocessing["quantile_cv"]
        provenance_runs.append({
            "authority": code,
            "authority_label": AUTHORITY_LABELS[code],
            "run_id": run.pk,
            "algorithm_version": run.algorithm_version,
            "experiment_label": run.experiment_label,
            "fit_cutoff_utc": run.fit_cutoff_utc,
            "configuration_sha256": run.configuration_sha256,
            "input_sha256": run.input_sha256,
            "result_sha256": run.result_sha256,
            "availability_check_count": res["availability_check_count"],
            "prediction_row_count": res["prediction_row_count"],
            "training_fit_count": res["training_fit"]["ols_lagged"]["count"],
            "training_ols_mae": _fmt_decimal_str(res["training_fit"]["ols_lagged"]["mae_mw"]),
            "training_ridge_mae": _fmt_decimal_str(res["training_fit"]["ridge_lagged"]["mae_mw"]),
            "training_huber_mae": _fmt_decimal_str(res["training_fit"]["huber_lagged"]["mae_mw"]),
            "training_quantile_mae": _fmt_decimal_str(res["training_fit"]["quantile_delta_lagged"]["mae_mw"]),
            "training_gbr_mae": _fmt_decimal_str(res["training_fit"]["hist_gbr_delta_lagged"]["mae_mw"]),
            "training_naive_mae": _fmt_decimal_str(res["training_fit"]["seasonal_naive_168h"]["mae_mw"]),
            "ridge_alpha": models_coef["ridge_lagged"]["selected_alpha"],
            "ridge_cv_mode": ridge_cv["mode"],
            "huber_epsilon": models_coef["huber_lagged"]["epsilon"],
            "huber_alpha": models_coef["huber_lagged"]["alpha"],
            "huber_sigma": _fmt_decimal_str(models_coef["huber_lagged"]["scale_sigma"]),
            "huber_n_iter": models_coef["huber_lagged"]["n_iter"],
            "quantile_alpha": models_coef["quantile_delta_lagged"]["selected_alpha"],
            "quantile_cv_mode": quant_cv["mode"],
            "gbr_n_iter": models_coef["hist_gbr_delta_lagged"]["n_iter"],
            "gbr_min_leaf": models_coef["hist_gbr_delta_lagged"]["min_samples_leaf"],
        })

        for part in ("validation", "holdout"):
            pdata = res["partitions"][part]
            hc = pdata["hourly_common_sample"]
            ols = hc["ols_lagged"]
            ridge = hc["ridge_lagged"]
            huber = hc["huber_lagged"]
            quant = hc["quantile_delta_lagged"]
            gbr = hc["hist_gbr_delta_lagged"]
            naive = hc["seasonal_naive_168h"]
            vs = pdata["vs_seasonal_naive"]
            best = pdata.get("best_comparator")
            any_beats = any(
                vs[comp]["beats_seasonal_naive_hourly_mae"] is True
                for comp in modeling.PARAMETRIC_COMPARATORS
            )
            if best is None:
                outcome = "Tie / Unavailable"
            elif best == "seasonal_naive_168h":
                outcome = "Seasonal-naive (168h) lowest MAE"
            else:
                outcome = f"{modeling.COMPARATOR_DISPLAY_NAMES.get(best, best)} lowest MAE"

            pk = pdata["complete_local_day_peaks"]
            pk_c = pk["comparators"]
            headline_rows.append({
                "authority": code,
                "authority_label": AUTHORITY_LABELS[code],
                "partition": part.title(),
                "common_count": ols["count"],
                "ols_mae": _fmt_decimal_str(ols["mae_mw"]),
                "ols_bias": _fmt_decimal_str(ols["bias_mw"]),
                "ols_wape": _fmt_decimal_str(ols["wape_percent"]),
                "ols_minus_naive_mae": _fmt_decimal_str(vs["ols_lagged"]["minus_naive_mae_mw"]),
                "ridge_mae": _fmt_decimal_str(ridge["mae_mw"]),
                "ridge_bias": _fmt_decimal_str(ridge["bias_mw"]),
                "ridge_wape": _fmt_decimal_str(ridge["wape_percent"]),
                "ridge_minus_naive_mae": _fmt_decimal_str(vs["ridge_lagged"]["minus_naive_mae_mw"]),
                "huber_mae": _fmt_decimal_str(huber["mae_mw"]),
                "huber_bias": _fmt_decimal_str(huber["bias_mw"]),
                "huber_wape": _fmt_decimal_str(huber["wape_percent"]),
                "huber_minus_naive_mae": _fmt_decimal_str(vs["huber_lagged"]["minus_naive_mae_mw"]),
                "quantile_mae": _fmt_decimal_str(quant["mae_mw"]),
                "quantile_bias": _fmt_decimal_str(quant["bias_mw"]),
                "quantile_wape": _fmt_decimal_str(quant["wape_percent"]),
                "quantile_minus_naive_mae": _fmt_decimal_str(vs["quantile_delta_lagged"]["minus_naive_mae_mw"]),
                "gbr_mae": _fmt_decimal_str(gbr["mae_mw"]),
                "gbr_bias": _fmt_decimal_str(gbr["bias_mw"]),
                "gbr_wape": _fmt_decimal_str(gbr["wape_percent"]),
                "gbr_minus_naive_mae": _fmt_decimal_str(vs["hist_gbr_delta_lagged"]["minus_naive_mae_mw"]),
                "naive_mae": _fmt_decimal_str(naive["mae_mw"]),
                "naive_bias": _fmt_decimal_str(naive["bias_mw"]),
                "naive_wape": _fmt_decimal_str(naive["wape_percent"]),
                "best_comparator": best,
                "any_parametric_beats_naive": any_beats,
                "outcome": outcome,
                "peak_expected_days": pk["expected_local_days"],
                "peak_eligible_days": pk["eligible_days"],
                "peak_excluded_days": pk["excluded_days"],
                "ols_peak_mag_mae": _fmt_decimal_str(pk_c["ols_lagged"]["mean_peak_magnitude_error_mw"]),
                "ridge_peak_mag_mae": _fmt_decimal_str(pk_c["ridge_lagged"]["mean_peak_magnitude_error_mw"]),
                "huber_peak_mag_mae": _fmt_decimal_str(pk_c["huber_lagged"]["mean_peak_magnitude_error_mw"]),
                "quantile_peak_mag_mae": _fmt_decimal_str(pk_c["quantile_delta_lagged"]["mean_peak_magnitude_error_mw"]),
                "gbr_peak_mag_mae": _fmt_decimal_str(pk_c["hist_gbr_delta_lagged"]["mean_peak_magnitude_error_mw"]),
                "naive_peak_mag_mae": _fmt_decimal_str(pk_c["seasonal_naive_168h"]["mean_peak_magnitude_error_mw"]),
                "ols_at_peak_err": _fmt_decimal_str(pk_c["ols_lagged"]["mean_error_at_actual_peak_mw"]),
                "ridge_at_peak_err": _fmt_decimal_str(pk_c["ridge_lagged"]["mean_error_at_actual_peak_mw"]),
                "huber_at_peak_err": _fmt_decimal_str(pk_c["huber_lagged"]["mean_error_at_actual_peak_mw"]),
                "quantile_at_peak_err": _fmt_decimal_str(pk_c["quantile_delta_lagged"]["mean_error_at_actual_peak_mw"]),
                "gbr_at_peak_err": _fmt_decimal_str(pk_c["hist_gbr_delta_lagged"]["mean_error_at_actual_peak_mw"]),
                "naive_at_peak_err": _fmt_decimal_str(pk_c["seasonal_naive_168h"]["mean_error_at_actual_peak_mw"]),
                "ols_timing_err": _fmt_decimal_str(pk_c["ols_lagged"]["mean_peak_timing_error_hours"]),
                "ridge_timing_err": _fmt_decimal_str(pk_c["ridge_lagged"]["mean_peak_timing_error_hours"]),
                "huber_timing_err": _fmt_decimal_str(pk_c["huber_lagged"]["mean_peak_timing_error_hours"]),
                "quantile_timing_err": _fmt_decimal_str(pk_c["quantile_delta_lagged"]["mean_peak_timing_error_hours"]),
                "gbr_timing_err": _fmt_decimal_str(pk_c["hist_gbr_delta_lagged"]["mean_peak_timing_error_hours"]),
                "naive_timing_err": _fmt_decimal_str(pk_c["seasonal_naive_168h"]["mean_peak_timing_error_hours"]),
            })

            iw = pdata["archived_df_intersection"]
            h7 = iw["hourly"]
            seven_way_rows.append({
                "authority": code,
                "partition": part.title(),
                "count": h7["ols_lagged"]["count"],
                "dropped_missing_df": iw["dropped_common_hours_missing_df"],
                "ols_mae": _fmt_decimal_str(h7["ols_lagged"]["mae_mw"]),
                "ridge_mae": _fmt_decimal_str(h7["ridge_lagged"]["mae_mw"]),
                "huber_mae": _fmt_decimal_str(h7["huber_lagged"]["mae_mw"]),
                "quantile_mae": _fmt_decimal_str(h7["quantile_delta_lagged"]["mae_mw"]),
                "gbr_mae": _fmt_decimal_str(h7["hist_gbr_delta_lagged"]["mae_mw"]),
                "naive_mae": _fmt_decimal_str(h7["seasonal_naive_168h"]["mae_mw"]),
                "df_mae": _fmt_decimal_str(h7["archived_df"]["mae_mw"]),
                "ols_wape": _fmt_decimal_str(h7["ols_lagged"]["wape_percent"]),
                "ridge_wape": _fmt_decimal_str(h7["ridge_lagged"]["wape_percent"]),
                "huber_wape": _fmt_decimal_str(h7["huber_lagged"]["wape_percent"]),
                "quantile_wape": _fmt_decimal_str(h7["quantile_delta_lagged"]["wape_percent"]),
                "gbr_wape": _fmt_decimal_str(h7["hist_gbr_delta_lagged"]["wape_percent"]),
                "naive_wape": _fmt_decimal_str(h7["seasonal_naive_168h"]["wape_percent"]),
                "df_wape": _fmt_decimal_str(h7["archived_df"]["wape_percent"]),
            })

        loss_by_part = res["sample_loss_summary"]["by_partition"]
        for part in ("train", "validation", "holdout"):
            row = loss_by_part[part]
            funnel_rows.append({
                "authority": code,
                "partition": part.title(),
                "expected": row["expected"],
                "structural_eligible": row["structural_eligible"],
                "common_eligible": row["common_eligible"],
                "excluded": row["expected"] - row["common_eligible"],
                "reasons": [
                    {"code": k, "count": v} for k, v in sorted(row["reasons"].items())
                ],
            })

        for m in res["adr0009_conditional_monthly_gates"]["months"]:
            if not m["passed"]:
                failed_gates.append({
                    "authority": code,
                    "month": m["month"],
                    "common_eligible": m["common_eligible"],
                    "expected": m["expected"],
                    "coverage_percent": _fmt_decimal_str(m["coverage_percent"]),
                    "threshold_pct": m["threshold_pct"],
                })

    months_order = [
        m["month"]
        for m in runs_by_auth[AUTHORITIES[0]].results["adr0009_conditional_monthly_gates"]["months"]
    ]
    by_auth_month = {
        code: {
            m["month"]: m
            for m in runs_by_auth[code].results["adr0009_conditional_monthly_gates"]["months"]
        }
        for code in AUTHORITIES
    }
    monthly_gate_rows = []
    for mkey in months_order:
        monthly_gate_rows.append({
            "month": mkey,
            "cells": [
                {
                    "authority": code,
                    "common_eligible": by_auth_month[code][mkey]["common_eligible"],
                    "expected": by_auth_month[code][mkey]["expected"],
                    "coverage_percent": _fmt_decimal_str(by_auth_month[code][mkey]["coverage_percent"]),
                    "passed": by_auth_month[code][mkey]["passed"],
                }
                for code in AUTHORITIES
            ],
        })

    parameter_rows = [
        {
            "name": "(Intercept)",
            "values": [
                runs_by_auth[c].coefficients["models"][comp]["original_unit_intercept"]
                for c in AUTHORITIES
                for comp in modeling.LINEAR_PARAMETER_COMPARATORS
            ],
        }
    ]
    for feat in modeling.ALL_PARAMETER_FEATURES:
        parameter_rows.append({
            "name": feat,
            "values": [
                runs_by_auth[c].coefficients["models"][comp]["original_unit_coefficients"].get(
                    feat, "— (omitted)"
                )
                for c in AUTHORITIES
                for comp in modeling.LINEAR_PARAMETER_COMPARATORS
            ],
        })

    gbr_importance_rows = []
    for feat in CLOSER_LAG_FEATURE_NAMES:
        vals = []
        for code in AUTHORITIES:
            gbr_meta = runs_by_auth[code].coefficients["models"]["hist_gbr_delta_lagged"]
            vals.append(_fmt_decimal_str(gbr_meta["permutation_importance_mean_mae_mw"].get(feat)))
            vals.append(_fmt_decimal_str(gbr_meta["permutation_importance_std_mae_mw"].get(feat)))
        gbr_importance_rows.append({"name": feat, "values": vals})

    return {
        "status": 200,
        "available": True,
        "experiment_label": modeling.EXPERIMENT_DISPLAY_LABEL,
        "headline_rows": headline_rows,
        "seven_way_rows": seven_way_rows,
        "funnel_rows": funnel_rows,
        "monthly_gate_rows": monthly_gate_rows,
        "failed_gates": failed_gates,
        "parameter_rows": parameter_rows,
        "gbr_importance_rows": gbr_importance_rows,
        "provenance_runs": provenance_runs,
        "caveats": list(modeling.MODELING_CAVEATS),
    }
