"""Read prepared reliability results and their evidence for Django (ADRs 0016/0037)."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
import json

from django.db import transaction

from gridforecast import reliability
from gridforecast.ingestion.eia_csv import SCOPE
from gridforecast.models import SourceArtifact, SourceRecord, SourceRetrieval, WeatherContributor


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
