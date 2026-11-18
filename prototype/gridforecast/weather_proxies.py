"""Atomic reviewed-weather derivation and strict current-run lookup (ADR-0036)."""

from collections import defaultdict
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from gridforecast import weather_selection as review
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import CONTRACTS, END, SCOPE, START, STATIONS
from gridforecast.models import (
    AuthorityHour, AuthorityWeatherHour, SourceArtifact, StationHour, WeatherContributor,
    WeatherObservation, WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun,
    WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.provenance import sha256_validator


VERSION = "swpp-primary-weather-v1"
ALGORITHM = "reviewed-equal-primary-mean-v1"


class WeatherProxyError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, code, message):
    if not condition:
        raise WeatherProxyError(code, message)


def _same(left, right):
    return configuration_identity({"value": left})[0] == configuration_identity({"value": right})[0]


def _save(instance):
    instance.full_clean()
    instance.save()
    return instance


def _fields_match(instance, fields):
    for name, expected in fields.items():
        actual = getattr(instance, name)
        if name in ("start_utc", "end_utc"):
            if actual != expected:
                return False
        elif not _same(actual, expected):
            return False
    return True


def proxy_value(temperatures_tenths):
    """Exact Celsius from already reviewed points; missing is never numeric zero."""
    n = len(temperatures_tenths)
    _require(n <= 3 and all(type(v) is int and -900 <= v <= 600 for v in temperatures_tenths),
             "invalid_temperature", "Use at most three reviewed exact-tenths temperatures within the approved range.")
    return {"contributor_count": n, "temperature_numerator": sum(temperatures_tenths) if n >= 2 else None,
            "temperature_denominator": 10 * n if n >= 2 else None,
            "exclusion_reason": "" if n >= 2 else "insufficient_primaries"}


def _prepare(directory, *, verify_source_rows=True):
    """Use A's complete read-only source/review snapshot; never grant approval."""
    try:
        report = review._snapshot(directory, verify_source_rows=verify_source_rows)
    except review.WeatherSelectionError as error:
        raise WeatherProxyError("source_evidence_unverifiable", str(error)) from error
    _require(report["summary"]["blocked_slots"] == 0, "blocked_evidence", "Weather evidence has conflicts, unsuccessful imports or missing spine.")
    entries = report["entries"]
    events = {}
    if verify_source_rows:
        events = WeatherSelectionDecision.objects.in_bulk([e["latest_decision"]["id"] for e in entries if e["latest_decision"]])
    slots = []
    for entry in entries:
        evidence, decision = entry["evidence"], entry["latest_decision"]
        _require(decision is not None, "missing_review", "Every expected station hour needs explicit review, including exclusions.")
        _require(decision["outcome"] in ("selected", "excluded"), "unresolved_review", "Unresolved weather review cannot supply a proxy.")
        live_json, live_digest = configuration_identity(evidence)
        _require(decision["evidence_sha256"] == live_digest
                 and configuration_identity(decision["reviewed_evidence"])[0] == live_json,
                 "stale_review", "Weather evidence changed after review; inspect a fresh report.")
        _require(decision["outcome"] == evidence["proposed_outcome"]
                 and decision["candidate_id"] == evidence["proposed_candidate_id"],
                 "invalid_review", "Review outcome/pointer disagrees with the approved quality/ranking policy.")
        _require(decision["sequence"] > 0 and decision["reviewer"].strip()
                 and len(decision["reviewer"]) <= 120 and decision["reason"].strip(),
                 "invalid_review", "Invalid review metadata.")
        if decision["review_report_sha256"]:
            sha256_validator(decision["review_report_sha256"])
        chosen = next((c for c in evidence["candidates"] if c["id"] == decision["candidate_id"]), None)
        reasons = []
        if decision["outcome"] == "excluded":
            reasons = ["no_reports"] if not evidence["candidates"] else ["no_quality_eligible_reports"] + sorted({
                r for c in evidence["candidates"] for r in c["diagnostics"]["reasons"]})
        slots.append({"station_id": evidence["station_id"], "authority_hour_id": evidence["context"]["authority_hour_id"],
            "review_decision_id": decision["id"], "candidate_id": decision["candidate_id"], "outcome": decision["outcome"],
            "exclusion_reasons": reasons, "temperature_tenths_c": chosen["temperature_tenths_c"] if chosen else None,
            "icao": entry["icao"], "instant": evidence["interval_start_utc"]})
    hours = {h.pk: h for h in AuthorityHour.objects.filter(authority_id=report["authority_id"],
                                                         interval_start_utc__gte=START, interval_start_utc__lt=END).order_by("interval_start_utc")}
    expected = {START + timedelta(hours=i) for i in range(168)}
    _require({h.interval_start_utc for h in hours.values()} == expected and len(hours) == 168,
             "incomplete_spine", "Require the existing complete 168-hour SWPP spine; no hours are synthesized.")
    memberships = []
    for ordinal, (icao, ghcnh) in enumerate(STATIONS.items(), 1):
        context = next(e["evidence"]["context"] for e in entries if e["icao"] == icao)
        memberships.append({"icao": icao, "ghcnh_id": ghcnh, "ordinal": ordinal, "fixed_weight_units": 1,
            "mapping_evidence": {**context["mapping"], "icao": icao, "ghcnh_id": ghcnh,
                                 "record_manifest_sha256": context["manifest_sha256"]}})
    config = {"schema_version": "gridforecast-weather-proxy-definition-v1", "version": VERSION,
        "scope": SCOPE, "primary_count": 3, "minimum_stations": 2, "memberships": memberships,
        "source_contracts": CONTRACTS, "quality_ranking_version": review.POLICY,
        "review_schema": review.SCHEMA, "algorithm_version": ALGORITHM}
    return {"report": report, "slots": slots, "events": events, "hours": hours, "configuration": config}


def _definition(prepared, *, create):
    config = prepared["configuration"]
    fields = {"authority_id": prepared["report"]["authority_id"], "version": VERSION,
              "start_utc": START, "end_utc": END, "primary_count": 3, "minimum_stations": 2,
              "configuration": config, "configuration_sha256": configuration_identity(config)[1]}
    # A corrupted identity must stop, not look like permission to recreate it.
    for retained in WeatherProxyDefinition.objects.filter(authority_id=fields["authority_id"], version=VERSION,
                                                          start_utc=START, end_utc=END):
        retained.full_clean()
    definition = WeatherProxyDefinition.objects.filter(configuration_sha256=fields["configuration_sha256"]).first()
    new = definition is None
    if new:
        _require(create, "not_built", "No proxy definition has been prepared for these inputs.")
        definition = _save(WeatherProxyDefinition(**fields))
    else:
        definition.full_clean()
        _require(_fields_match(definition, fields), "mapping_corrupt", "Retained definition differs; no repair performed.")
    expected = []
    for item in config["memberships"]:
        station = WeatherStation.objects.get(ghcnh_id=item["ghcnh_id"])
        artifact = SourceArtifact.objects.get(sha256=item["mapping_evidence"]["original"]["sha256"])
        expected.append({"definition_id": definition.pk, "station_id": station.pk, "homr_artifact_id": artifact.pk,
            "icao": item["icao"], "ordinal": item["ordinal"], "fixed_weight_units": 1, "mapping_evidence": item["mapping_evidence"]})
    if new:
        members = [_save(WeatherProxyMembership(**item)) for item in expected]
    else:
        members = list(WeatherProxyMembership.objects.filter(definition=definition).order_by("ordinal"))
        _require(len(members) == 3, "mapping_corrupt", "Retained primary membership is incomplete or has extras.")
        for member, item in zip(members, expected):
            member.full_clean()
            _require(_fields_match(member, item), "mapping_corrupt", "Retained mapping differs; no automatic repair.")
    return definition, members


def _inputs(prepared, definition, members):
    return {"schema_version": "gridforecast-weather-proxy-input-v1", "scope": SCOPE,
        "algorithm_version": ALGORITHM, "definition_id": definition.pk,
        "definition_sha256": definition.configuration_sha256, "membership_ids": [m.pk for m in members],
        "authority_id": prepared["report"]["authority_id"], "source_summary": prepared["report"]["summary"],
        "review_entries": [{"decision_count": e["decision_count"], "latest_decision": e["latest_decision"]}
                           for e in prepared["report"]["entries"]]}


def _projection(prepared):
    by_hour = defaultdict(list)
    for slot in prepared["slots"]:
        by_hour[slot["authority_hour_id"]].append(slot)
    results = {}
    for pk in prepared["hours"]:
        selected = [s for s in by_hour[pk] if s["outcome"] == "selected"]
        results[pk] = proxy_value([s["temperature_tenths_c"] for s in selected])
    summary = {"expected_station_hours": 504, "selected_station_hours": sum(s["outcome"] == "selected" for s in prepared["slots"]),
        "excluded_station_hours": sum(s["outcome"] == "excluded" for s in prepared["slots"]),
        "expected_authority_hours": 168, "usable_authority_hours": sum(r["temperature_numerator"] is not None for r in results.values()),
        "missing_authority_hours": sum(r["temperature_numerator"] is None for r in results.values()),
        "renormalized_hours": sum(r["contributor_count"] == 2 for r in results.values()),
        "available_contributors": sum(r["contributor_count"] for r in results.values()),
        "raw_report_count": prepared["report"]["summary"]["candidate_count"],
        "usable_report_count": prepared["report"]["summary"]["usable_report_count"],
        "rejection_reasons": prepared["report"]["summary"]["rejection_reasons"],
        "annual_monthly_gates_not_evaluated": True,
        "station_gap_hours": {icao: [s["instant"] for s in prepared["slots"] if s["icao"] == icao and s["outcome"] == "excluded"] for icao in STATIONS},
        "proxy_gap_hours": [review._instant(prepared["hours"][pk].interval_start_utc) for pk, value in results.items() if value["temperature_numerator"] is None]}
    return results, summary


def _slot_fields(slot, run):
    return {"run_id": run.pk, **{key: slot[key] for key in (
        "station_id", "authority_hour_id", "review_decision_id", "candidate_id", "outcome", "exclusion_reasons")}}


def _write_graph(run, prepared, results):
    stations = WeatherStation.objects.in_bulk([s["station_id"] for s in prepared["slots"]])
    candidates = WeatherObservation.objects.in_bulk([s["candidate_id"] for s in prepared["slots"] if s["candidate_id"] is not None])
    station_rows = {}
    for slot in prepared["slots"]:
        row = StationHour(run=run, station=stations[slot["station_id"]], authority_hour=prepared["hours"][slot["authority_hour_id"]],
            review_decision=prepared["events"][slot["review_decision_id"]], candidate=candidates.get(slot["candidate_id"]),
            outcome=slot["outcome"], exclusion_reasons=slot["exclusion_reasons"])
        station_rows[(slot["station_id"], slot["authority_hour_id"])] = _save(row)
    for hour_id, value in results.items():
        result = _save(AuthorityWeatherHour(run=run, authority_hour=prepared["hours"][hour_id], **value))
        for slot in prepared["slots"]:
            if slot["authority_hour_id"] == hour_id and slot["outcome"] == "selected":
                valid = value["temperature_numerator"] is not None
                _save(WeatherContributor(authority_weather_hour=result, station_hour=station_rows[(slot["station_id"], hour_id)],
                    effective_weight_numerator=1 if valid else None,
                    effective_weight_denominator=value["contributor_count"] if valid else None))


def _verify_graph(run, prepared, inputs, results, summary):
    """Compare the entire graph with independently rederived fields, never repair."""
    _require(_fields_match(run, {"input_evidence": inputs, "input_sha256": configuration_identity(inputs)[1],
             "algorithm_version": ALGORITHM, "summary": summary}), "graph_corrupt", "Retained run evidence/summary differs.")
    # Exact comparisons to independently checked source/review rows cover the
    # pointer and value constraints without one model validation per graph row.
    slots = list(StationHour.objects.filter(run=run))
    actual = {(s.station_id, s.authority_hour_id): s for s in slots}
    expected = {(s["station_id"], s["authority_hour_id"]): s for s in prepared["slots"]}
    _require(len(slots) == 504 and set(actual) == set(expected), "graph_corrupt", "Retained station slots are missing, duplicated or foreign.")
    for key, slot in expected.items():
        row = actual[key]
        _require(_fields_match(row, _slot_fields(slot, run)), "graph_corrupt", "Retained station selection differs.")
    hourly = list(AuthorityWeatherHour.objects.filter(run=run))
    by_hour = {h.authority_hour_id: h for h in hourly}
    _require(len(hourly) == 168 and set(by_hour) == set(results), "graph_corrupt", "Retained authority slots are missing or foreign.")
    for pk, value in results.items():
        row = by_hour[pk]
        _require(_fields_match(row, {"run_id": run.pk, "authority_hour_id": pk, **value}), "graph_corrupt", "Retained proxy arithmetic differs.")
    contributions = list(WeatherContributor.objects.filter(authority_weather_hour__run=run))
    # A foreign result pointing into this run's slots is also corrupt evidence.
    _require(not WeatherContributor.objects.filter(station_hour__run=run).exclude(authority_weather_hour__run=run).exists(),
             "graph_corrupt", "Foreign-run contributor points into this graph.")
    wanted = {(by_hour[s["authority_hour_id"]].pk, actual[(s["station_id"], s["authority_hour_id"])].pk):
              results[s["authority_hour_id"]] for s in prepared["slots"] if s["outcome"] == "selected"}
    _require(len(contributions) == len(wanted) and {(c.authority_weather_hour_id, c.station_hour_id) for c in contributions} == set(wanted),
             "graph_corrupt", "Retained contributor membership differs.")
    for contribution in contributions:
        value = wanted[(contribution.authority_weather_hour_id, contribution.station_hour_id)]
        valid = value["temperature_numerator"] is not None
        _require(_fields_match(contribution, {"effective_weight_numerator": 1 if valid else None,
            "effective_weight_denominator": value["contributor_count"] if valid else None}), "graph_corrupt", "Retained contributor weights differ.")


def _matching_run(definition, inputs):
    for retained in WeatherProxyRun.objects.filter(definition=definition):
        retained.full_clean()  # A corrupted digest is not a new-run opportunity.
    return WeatherProxyRun.objects.filter(definition=definition, input_sha256=configuration_identity(inputs)[1]).first()


def build_weather_proxies(*, directory=None):
    _require(not connection.in_atomic_block, "outer_transaction", "Run proxy preparation outside an enclosing transaction.")
    try:
        with transaction.atomic():
            prepared = _prepare(directory)
            definition, members = _definition(prepared, create=True)
            inputs = _inputs(prepared, definition, members)
            results, summary = _projection(prepared)
            run = _matching_run(definition, inputs)
            reused = run is not None
            if not reused:
                run = _save(WeatherProxyRun(definition=definition, input_evidence=inputs,
                    input_sha256=configuration_identity(inputs)[1], algorithm_version=ALGORITHM,
                    created_at=timezone.now(), summary=summary))
                _write_graph(run, prepared, results)
            _verify_graph(run, prepared, inputs, results, summary)
            final = _prepare(directory)
            final_definition, final_members = _definition(final, create=False)
            _require(_same(final["configuration"], prepared["configuration"])
                     and _same(_inputs(final, final_definition, final_members), inputs),
                     "changed_during_build", "Source/review evidence changed during derivation; transaction rolled back.")
        return {"run_id": run.pk, "definition_id": definition.pk, "input_sha256": run.input_sha256,
                "reused": reused, "summary": summary}
    except (ValidationError, ValueError) as error:
        if isinstance(error, WeatherProxyError):
            raise
        raise WeatherProxyError("invalid_derived_evidence", str(error)) from error


def current_weather_proxy_run(*, directory=None, verify_source_rows=False):
    """Return one verified (run, reason), with no writes or historical fallback."""
    try:
        with transaction.atomic():
            prepared = _prepare(directory, verify_source_rows=verify_source_rows)
            definition, members = _definition(prepared, create=False)
            inputs = _inputs(prepared, definition, members)
            run = _matching_run(definition, inputs)
            if run is None:
                return None, "stale_run" if WeatherProxyRun.objects.filter(definition=definition).exists() else "not_built"
            results, summary = _projection(prepared)
            _verify_graph(run, prepared, inputs, results, summary)
            return run, "current"
    except WeatherProxyError as error:
        return None, error.code
    except (ValidationError, ValueError):
        return None, "invalid_derived_evidence"
