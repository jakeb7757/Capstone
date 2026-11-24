"""Atomic reviewed-weather derivation and strict current-run lookup (ADR-0036, ADR-0056)."""

from collections import Counter, defaultdict
from datetime import UTC, timedelta
import hashlib
from itertools import batched
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast import weather_selection as review
from gridforecast.ingestion import noaa_study
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import CONTRACTS, END, SCOPE, START, STATIONS
from gridforecast.ingestion.noaa_study import STUDY_CONTRACTS, STUDY_DIRECTORY, read_noaa_study
from gridforecast.models import (
    Authority, AuthorityHour, AuthorityWeatherHour, SourceArtifact, StationHour, WeatherContributor,
    WeatherObservation, WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun,
    WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.provenance import sha256_validator


VERSION = "swpp-primary-weather-v1"
ALGORITHM = "reviewed-equal-primary-mean-v1"
STUDY_ALGORITHM = "reviewed-equal-primary-mean-v1"
STUDY_BATCH_SIZE = 5000
STUDY_PROXY_AUTHORITIES = ("SWPP", "MISO", "ERCO")
STUDY_PROXY_SPECS = {
    "SWPP": {
        "version": "study-2025-swpp-primary-weather-v1",
        "primaries": ("KOKC", "KICT", "KOMA"),
        "backup": "KAMA",
        "primary_count": 3,
        "minimum_stations": 2,
    },
    "MISO": {
        "version": "study-2025-miso-primary-weather-v1",
        "primaries": ("KMSP", "KDTW", "KMSY"),
        "backup": "KIND",
        "primary_count": 3,
        "minimum_stations": 2,
    },
    "ERCO": {
        "version": "study-2025-erco-primary-weather-v1",
        "primaries": ("KDFW", "KIAH", "KSAT", "KMAF"),
        "backup": "KAUS",
        "primary_count": 4,
        "minimum_stations": 3,
    },
}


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


def proxy_value(temperatures_tenths, *, primary_count=3, minimum_stations=2):
    """Exact Celsius from already reviewed points; missing is never numeric zero."""
    n = len(temperatures_tenths)
    _require(
        type(primary_count) is int and 1 <= primary_count <= 4
        and type(minimum_stations) is int and 1 <= minimum_stations <= primary_count
        and n <= primary_count and all(type(v) is int and -900 <= v <= 600 for v in temperatures_tenths),
        "invalid_temperature",
        "Use reviewed exact-tenths temperatures within the approved station count and physical range.",
    )
    usable = n >= minimum_stations
    return {
        "contributor_count": n,
        "temperature_numerator": sum(temperatures_tenths) if usable else None,
        "temperature_denominator": 10 * n if usable else None,
        "exclusion_reason": "" if usable else "insufficient_primaries",
    }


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


def _resolve_study_authorities(authorities):
    if authorities is None:
        return STUDY_PROXY_AUTHORITIES
    if isinstance(authorities, str):
        authorities = STUDY_PROXY_AUTHORITIES if authorities == "all" else (authorities,)
    resolved = tuple(authorities)
    unknown = [a for a in resolved if a not in STUDY_PROXY_SPECS]
    _require(bool(resolved) and not unknown, "invalid_authority",
             f"Unsupported proxy authorities: {', '.join(unknown) or 'none'}.")
    return tuple(a for a in STUDY_PROXY_AUTHORITIES if a in set(resolved))


def _study_homr_metadata(directory, *, verify_source_rows):
    if verify_source_rows:
        package, sources = read_noaa_study(directory)
        return package["manifest_sha256"], {s.station.icao: s.homr_entry for s in sources}
    package_summary, stations_meta, _ = review._verify_study_package_metadata(directory)
    return package_summary["manifest_sha256"], stations_meta


def _prepare_study_authorities(authorities, directory, base_dir, *, verify_source_rows):
    target_authorities = _resolve_study_authorities(authorities)
    station_by_icao = {st.icao: st for st in noaa_study.STATIONS_13}
    primary_stations = tuple(
        station_by_icao[icao] for auth in target_authorities for icao in STUDY_PROXY_SPECS[auth]["primaries"]
    )
    try:
        report, slots, meta = review._evaluate_study_weather(
            directory=directory, base_dir=base_dir, verify_source_rows=verify_source_rows,
            stations=primary_stations, include_slot_evidence=True, retain_reviewed_evidence=False,
        )
    except review.WeatherSelectionError as error:
        raise WeatherProxyError("source_evidence_unverifiable", str(error)) from error
    _require(report["counts"]["blocked"] == 0, "blocked_evidence",
             "Study weather evidence has conflicts, unsuccessful imports, or incomplete data.")

    warmup_start, target_start, target_end = review.WARMUP_START, review.TARGET_START, review.TARGET_END
    expected_hours = meta["expected_hours"]
    expected_hour_set = {hr.astimezone(UTC) for hr in expected_hours}
    manifest_sha = report["noaa_manifest_sha256"]
    homr_meta = meta["stations_meta"]

    primary_pks = [meta["stations"][st.ghcnh_id].pk for st in primary_stations]
    decision_counts = Counter()
    latest_decisions = {}
    decision_rows = (
        WeatherSelectionDecision.objects.filter(
            station_id__in=primary_pks,
            interval_start_utc__gte=warmup_start,
            interval_start_utc__lt=target_end,
        )
        .order_by("station_id", "interval_start_utc", "sequence")
        .values_list(
            "id", "station_id", "interval_start_utc", "sequence", "outcome", "candidate_id",
            "reviewed_evidence", "evidence_sha256", "review_report_sha256", "reviewer", "reason", "decided_at",
        )
    )
    for row in decision_rows.iterator(chunk_size=STUDY_BATCH_SIZE):
        pk, st_id, iv, seq, outcome, cand_id, rev_ev, ev_sha, rpt_sha, reviewer, reason, decided_at = row
        key = (st_id, iv.astimezone(UTC))
        decision_counts[key] += 1
        latest_decisions[key] = {
            "id": pk,
            "station_id": st_id,
            "interval_start_utc": key[1],
            "sequence": seq,
            "outcome": outcome,
            "candidate_id": cand_id,
            "reviewed_evidence": rev_ev,
            "evidence_sha256": ev_sha,
            "review_report_sha256": rpt_sha,
            "reviewer": reviewer,
            "reason": reason,
            "decided_at": decided_at,
        }

    prepared_by_authority = {}
    for auth_code in target_authorities:
        spec = STUDY_PROXY_SPECS[auth_code]
        try:
            authority = Authority.objects.get(code=auth_code)
            authority.full_clean()
        except (Authority.DoesNotExist, ValidationError) as error:
            raise WeatherProxyError("incomplete_spine", f"Missing or invalid Authority row for {auth_code}.") from error

        hour_rows = list(
            AuthorityHour.objects.filter(
                authority=authority, interval_start_utc__gte=warmup_start, interval_start_utc__lt=target_end,
            )
            .order_by("interval_start_utc")
            .values_list("id", "interval_start_utc")
        )
        hours_by_utc = {iv.astimezone(UTC): pk for pk, iv in hour_rows}
        _require(
            set(hours_by_utc) == expected_hour_set and len(hours_by_utc) == len(expected_hours),
            "incomplete_spine",
            f"Require existing complete {len(expected_hours)}-hour {auth_code} spine; no hours are synthesized.",
        )

        auth_slots = []
        station_streams = {}
        auth_evidence_hasher = hashlib.sha256(b"gridforecast-authority-weather-proxy-slots-v1\n")
        review._study_canonical_update(auth_evidence_hasher, {
            "authority": auth_code,
            "version": spec["version"],
            "noaa_manifest_sha256": manifest_sha,
            "primaries": list(spec["primaries"]),
            "backup": spec["backup"],
            "primary_count": spec["primary_count"],
            "minimum_stations": spec["minimum_stations"],
            "warmup": [warmup_start.isoformat(), target_start.isoformat()],
            "target": [target_start.isoformat(), target_end.isoformat()],
        })

        for ordinal, icao in enumerate(spec["primaries"], 1):
            st_spec = station_by_icao[icao]
            st_pk = meta["stations"][st_spec.ghcnh_id].pk
            stream = hashlib.sha256(b"gridforecast-station-review-stream-v1\n")
            total_events = 0
            selected_hours = 0
            excluded_hours = 0
            for instant in expected_hours:
                utc_hr = instant.astimezone(UTC)
                key = (st_pk, utc_hr)
                slot = slots[key]
                decision = latest_decisions.get(key)
                _require(decision is not None, "missing_review",
                         f"Every expected {auth_code} station hour requires explicit review ({icao} {slot['instant_iso']}).")
                _require(decision["outcome"] in ("selected", "excluded"), "unresolved_review",
                         f"Unresolved weather review cannot supply a proxy ({icao} {slot['instant_iso']}).")
                try:
                    rev_sha = configuration_identity(decision["reviewed_evidence"])[1]
                except (ValueError, TypeError):
                    rev_sha = None
                _require(
                    decision["evidence_sha256"] == slot["evidence_sha256"] and rev_sha == slot["evidence_sha256"],
                    "stale_review",
                    f"Weather evidence changed after review ({icao} {slot['instant_iso']}).",
                )
                _require(
                    decision["outcome"] == slot["proposed_outcome"]
                    and decision["candidate_id"] == slot["proposed_candidate_id"],
                    "invalid_review",
                    f"Review outcome or candidate disagrees with approved QC/ranking ({icao} {slot['instant_iso']}).",
                )
                _require(
                    decision["sequence"] > 0
                    and isinstance(decision["reviewer"], str) and bool(decision["reviewer"].strip())
                    and len(decision["reviewer"]) <= 120
                    and isinstance(decision["reason"], str) and bool(decision["reason"].strip())
                    and decision["decided_at"] is not None and not is_naive(decision["decided_at"]),
                    "invalid_review",
                    "Invalid weather review metadata.",
                )
                if decision["review_report_sha256"]:
                    sha256_validator(decision["review_report_sha256"])

                reasons = []
                if decision["outcome"] == "excluded":
                    c_meta = slot["candidates_meta"]
                    reasons = (
                        ["no_reports"] if not c_meta else
                        ["no_quality_eligible_reports"] + sorted({r for c in c_meta for r in c["reasons"]})
                    )
                    excluded_hours += 1
                else:
                    selected_hours += 1

                dec_count = decision_counts[key]
                total_events += dec_count
                cand_locator = next(
                    (c["locator"] for c in slot["candidates_meta"] if c["id"] == decision["candidate_id"]),
                    None,
                )
                review._study_canonical_update(
                    stream,
                    [
                        slot["instant_iso"], dec_count, decision["id"], decision["sequence"],
                        decision["outcome"], decision["candidate_id"], decision["evidence_sha256"],
                        decision["review_report_sha256"], decision["reviewer"], decision["reason"],
                        decision["decided_at"].astimezone(UTC).isoformat(),
                    ],
                )
                review._study_canonical_update(
                    auth_evidence_hasher,
                    [icao, slot["instant_iso"], slot["disposition"], cand_locator, slot["evidence_sha256"]],
                )
                auth_slots.append({
                    "station_id": st_pk,
                    "icao": icao,
                    "authority_hour_id": hours_by_utc[utc_hr],
                    "utc_hr": utc_hr,
                    "instant_iso": slot["instant_iso"],
                    "period": slot["period"],
                    "review_decision_id": decision["id"],
                    "candidate_id": decision["candidate_id"],
                    "outcome": decision["outcome"],
                    "exclusion_reasons": reasons,
                    "temperature_tenths_c": slot["temperature_tenths_c"],
                })

            station_streams[icao] = {
                "icao": icao,
                "ghcnh_id": st_spec.ghcnh_id,
                "ordinal": ordinal,
                "decision_slots": len(expected_hours),
                "total_decision_events": total_events,
                "selected_hours": selected_hours,
                "excluded_hours": excluded_hours,
                "station_decision_stream_sha256": stream.hexdigest(),
            }

        memberships = []
        for ordinal, icao in enumerate(spec["primaries"], 1):
            st_spec = station_by_icao[icao]
            h_entry = homr_meta[icao]
            memberships.append({
                "icao": icao,
                "ghcnh_id": st_spec.ghcnh_id,
                "ordinal": ordinal,
                "fixed_weight_units": 1,
                "mapping_evidence": {
                    "icao": icao,
                    "ghcnh_id": st_spec.ghcnh_id,
                    "ncdc_station_id": st_spec.homr_ncdc_station_id,
                    "role": st_spec.role,
                    "original": h_entry["original"],
                    "stored": h_entry["stored"],
                    "acquisition_sha256": st_spec.homr_retrieval_sha256,
                    "noaa_manifest_sha256": manifest_sha,
                },
            })

        scope = {
            "authorities": [auth_code],
            "authority": auth_code,
            "start_utc": review._instant(warmup_start),
            "end_exclusive_utc": review._instant(target_end),
            "target_start_utc": review._instant(target_start),
        }
        config = {
            "schema_version": "gridforecast-weather-proxy-definition-v1",
            "version": spec["version"],
            "scope": scope,
            "primary_count": spec["primary_count"],
            "minimum_stations": spec["minimum_stations"],
            "backup_station_excluded": spec["backup"],
            "memberships": memberships,
            "source_contracts": STUDY_CONTRACTS,
            "quality_ranking_version": review.POLICY,
            "review_schema": review.EVIDENCE_SCHEMA,
            "algorithm_version": STUDY_ALGORITHM,
        }
        prepared_by_authority[auth_code] = {
            "authority_id": authority.pk,
            "authority_code": auth_code,
            "spec": spec,
            "warmup_start": warmup_start,
            "target_start": target_start,
            "target_end": target_end,
            "expected_hours": expected_hours,
            "hours_by_utc": hours_by_utc,
            "slots": auth_slots,
            "configuration": config,
            "manifest_sha256": manifest_sha,
            "authority_weather_evidence_sha256": auth_evidence_hasher.hexdigest(),
            "station_streams": station_streams,
            "source_report": report,
        }
    return prepared_by_authority


def _study_definition(prepared, *, create):
    spec = prepared["spec"]
    config = prepared["configuration"]
    fields = {
        "authority_id": prepared["authority_id"],
        "version": spec["version"],
        "start_utc": prepared["warmup_start"],
        "end_utc": prepared["target_end"],
        "primary_count": spec["primary_count"],
        "minimum_stations": spec["minimum_stations"],
        "configuration": config,
        "configuration_sha256": configuration_identity(config)[1],
    }
    for retained in WeatherProxyDefinition.objects.filter(
        authority_id=fields["authority_id"],
        version=fields["version"],
        start_utc=fields["start_utc"],
        end_utc=fields["end_utc"],
    ):
        retained.full_clean()
    definition = WeatherProxyDefinition.objects.filter(configuration_sha256=fields["configuration_sha256"]).first()
    new = definition is None
    if new:
        _require(create, "not_built", f"No study weather proxy definition prepared for {prepared['authority_code']}.")
        definition = _save(WeatherProxyDefinition(**fields))
    else:
        definition.full_clean()
        _require(_fields_match(definition, fields), "mapping_corrupt",
                 f"Retained proxy definition differs for {prepared['authority_code']}; no repair performed.")

    expected = []
    for item in config["memberships"]:
        station = WeatherStation.objects.get(ghcnh_id=item["ghcnh_id"])
        artifact = SourceArtifact.objects.get(sha256=item["mapping_evidence"]["original"]["sha256"])
        expected.append({
            "definition_id": definition.pk,
            "station_id": station.pk,
            "homr_artifact_id": artifact.pk,
            "icao": item["icao"],
            "ordinal": item["ordinal"],
            "fixed_weight_units": 1,
            "mapping_evidence": item["mapping_evidence"],
        })
    if new:
        members = [_save(WeatherProxyMembership(**item)) for item in expected]
    else:
        members = list(WeatherProxyMembership.objects.filter(definition=definition).order_by("ordinal"))
        _require(len(members) == spec["primary_count"], "mapping_corrupt",
                 f"Retained primary membership is incomplete or has extras ({prepared['authority_code']}).")
        for member, item in zip(members, expected, strict=True):
            member.full_clean()
            _require(_fields_match(member, item), "mapping_corrupt",
                     f"Retained primary mapping differs ({prepared['authority_code']}); no automatic repair.")
    return definition, members


def _study_inputs(prepared, definition, members):
    spec = prepared["spec"]
    report = prepared["source_report"]
    station_summaries = {
        icao: {
            **prepared["station_streams"][icao],
            "report_counts": report["by_station"][icao],
        }
        for icao in spec["primaries"]
    }
    return {
        "schema_version": "gridforecast-study-weather-proxy-input-v1",
        "scope": prepared["configuration"]["scope"],
        "algorithm_version": STUDY_ALGORITHM,
        "definition_id": definition.pk,
        "definition_sha256": definition.configuration_sha256,
        "membership_ids": [m.pk for m in members],
        "authority_id": prepared["authority_id"],
        "noaa_manifest_sha256": prepared["manifest_sha256"],
        "backup_station_excluded": spec["backup"],
        "authority_weather_evidence_sha256": prepared["authority_weather_evidence_sha256"],
        "station_reviews": station_summaries,
    }


def _study_projection(prepared):
    spec = prepared["spec"]
    prim_n, min_n = spec["primary_count"], spec["minimum_stations"]
    by_hour = defaultdict(list)
    for slot in prepared["slots"]:
        by_hour[slot["authority_hour_id"]].append(slot)

    results = {}
    dist_all = Counter()
    by_period = {
        period: {
            "expected_authority_hours": 0, "usable_authority_hours": 0, "missing_authority_hours": 0,
            "renormalized_hours": 0, "insufficient_primaries_hours": 0,
        }
        for period in ("warmup", "target")
    }
    hour_instant_iso = {}
    for utc_hr in prepared["expected_hours"]:
        hr_id = prepared["hours_by_utc"][utc_hr.astimezone(UTC)]
        hour_instant_iso[hr_id] = review._instant(utc_hr)
        period = "warmup" if utc_hr.astimezone(UTC) < prepared["target_start"] else "target"
        selected = [s for s in by_hour[hr_id] if s["outcome"] == "selected"]
        val = proxy_value([s["temperature_tenths_c"] for s in selected], primary_count=prim_n, minimum_stations=min_n)
        results[hr_id] = val
        c = val["contributor_count"]
        dist_all[str(c)] += 1
        by_period[period]["expected_authority_hours"] += 1
        if val["temperature_numerator"] is not None:
            by_period[period]["usable_authority_hours"] += 1
            if c < prim_n:
                by_period[period]["renormalized_hours"] += 1
        else:
            by_period[period]["missing_authority_hours"] += 1
            by_period[period]["insufficient_primaries_hours"] += 1

    station_gap_counts = {icao: 0 for icao in spec["primaries"]}
    for s in prepared["slots"]:
        if s["outcome"] == "excluded":
            station_gap_counts[s["icao"]] += 1

    proxy_gap_hours = [hour_instant_iso[hr_id] for hr_id, v in results.items() if v["temperature_numerator"] is None]
    report = prepared["source_report"]
    raw_reports = sum(report["by_station"][icao]["selected"] for icao in spec["primaries"])
    summary = {
        "authority": prepared["authority_code"],
        "version": spec["version"],
        "primary_count": prim_n,
        "minimum_stations": min_n,
        "backup_station_excluded": spec["backup"],
        "expected_station_hours": len(prepared["slots"]),
        "selected_station_hours": sum(s["outcome"] == "selected" for s in prepared["slots"]),
        "excluded_station_hours": sum(s["outcome"] == "excluded" for s in prepared["slots"]),
        "expected_authority_hours": len(results),
        "usable_authority_hours": sum(v["temperature_numerator"] is not None for v in results.values()),
        "missing_authority_hours": len(proxy_gap_hours),
        "renormalized_hours": sum(by_period[p]["renormalized_hours"] for p in ("warmup", "target")),
        "available_contributors": sum(v["contributor_count"] for v in results.values()),
        "contributor_count_distribution": dict(sorted(dist_all.items())),
        "by_period": by_period,
        "station_gap_counts": station_gap_counts,
        "proxy_gap_hours": proxy_gap_hours[:25],
        "proxy_gap_hour_count": len(proxy_gap_hours),
        "selected_primary_station_hours_sum": raw_reports,
        "annual_monthly_gates_evaluated": False,
    }
    return results, summary


def _write_study_graph(run, prepared, results):
    slots = prepared["slots"]
    use_returning = connection.features.can_return_rows_from_bulk_insert
    slot_pks = {}
    for batch in batched(slots, STUDY_BATCH_SIZE):
        created_slots = StationHour.objects.bulk_create([
            StationHour(
                run=run,
                station_id=slot["station_id"],
                authority_hour_id=slot["authority_hour_id"],
                review_decision_id=slot["review_decision_id"],
                candidate_id=slot["candidate_id"],
                outcome=slot["outcome"],
                exclusion_reasons=slot["exclusion_reasons"],
            )
            for slot in batch
        ])
        if use_returning:
            for obj in created_slots:
                if obj.pk is None:
                    use_returning = False
                    break
                slot_pks[(obj.station_id, obj.authority_hour_id)] = obj.pk
    if not use_returning or len(slot_pks) != len(slots):
        slot_pks = {
            (st_id, hr_id): pk
            for pk, st_id, hr_id in StationHour.objects.filter(run=run).values_list("pk", "station_id", "authority_hour_id").iterator(chunk_size=STUDY_BATCH_SIZE)
        }

    awh_items = list(results.items())
    use_awh_returning = connection.features.can_return_rows_from_bulk_insert
    awh_pks = {}
    for batch in batched(awh_items, STUDY_BATCH_SIZE):
        created_awh = AuthorityWeatherHour.objects.bulk_create([
            AuthorityWeatherHour(
                run=run,
                authority_hour_id=hour_id,
                **val,
            )
            for hour_id, val in batch
        ])
        if use_awh_returning:
            for obj in created_awh:
                if obj.pk is None:
                    use_awh_returning = False
                    break
                awh_pks[obj.authority_hour_id] = obj.pk
    if not use_awh_returning or len(awh_pks) != len(awh_items):
        awh_pks = {
            hr_id: pk
            for pk, hr_id in AuthorityWeatherHour.objects.filter(run=run).values_list("pk", "authority_hour_id").iterator(chunk_size=STUDY_BATCH_SIZE)
        }

    contributors = []
    for slot in slots:
        if slot["outcome"] == "selected":
            hr_id = slot["authority_hour_id"]
            val = results[hr_id]
            valid = val["temperature_numerator"] is not None
            contributors.append(
                WeatherContributor(
                    authority_weather_hour_id=awh_pks[hr_id],
                    station_hour_id=slot_pks[slot["station_id"], hr_id],
                    effective_weight_numerator=1 if valid else None,
                    effective_weight_denominator=val["contributor_count"] if valid else None,
                )
            )
    for batch in batched(contributors, STUDY_BATCH_SIZE):
        WeatherContributor.objects.bulk_create(batch)


def _verify_study_graph(run, prepared, inputs, results, summary):
    _require(
        _fields_match(run, {
            "input_evidence": inputs,
            "input_sha256": configuration_identity(inputs)[1],
            "algorithm_version": STUDY_ALGORITHM,
            "summary": summary,
        }),
        "graph_corrupt",
        f"Retained study proxy run evidence or summary differs ({prepared['authority_code']}).",
    )
    expected_slots = {(s["station_id"], s["authority_hour_id"]): s for s in prepared["slots"]}
    actual_slot_ids = {}
    slot_count = 0
    for pk, st_id, hr_id, dec_id, cand_id, outcome, reasons in (
        StationHour.objects.filter(run=run)
        .values_list("pk", "station_id", "authority_hour_id", "review_decision_id", "candidate_id", "outcome", "exclusion_reasons")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    ):
        slot_count += 1
        key = (st_id, hr_id)
        slot = expected_slots.get(key)
        _require(slot is not None and key not in actual_slot_ids, "graph_corrupt",
                 "Retained study station slots are missing, duplicated, or foreign.")
        _require(
            dec_id == slot["review_decision_id"]
            and cand_id == slot["candidate_id"]
            and outcome == slot["outcome"]
            and reasons == slot["exclusion_reasons"],
            "graph_corrupt",
            "Retained study station slot disagrees with reviewed selection.",
        )
        actual_slot_ids[key] = pk
    _require(slot_count == len(expected_slots), "graph_corrupt", "Retained study station slot count differs.")

    actual_awh_ids = {}
    awh_count = 0
    for pk, hr_id, cnt, num, den, ex_reason in (
        AuthorityWeatherHour.objects.filter(run=run)
        .values_list("pk", "authority_hour_id", "contributor_count", "temperature_numerator", "temperature_denominator", "exclusion_reason")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    ):
        awh_count += 1
        val = results.get(hr_id)
        _require(val is not None and hr_id not in actual_awh_ids, "graph_corrupt",
                 "Retained study authority weather slots are missing, duplicated, or foreign.")
        _require(
            cnt == val["contributor_count"]
            and num == val["temperature_numerator"]
            and den == val["temperature_denominator"]
            and ex_reason == val["exclusion_reason"],
            "graph_corrupt",
            "Retained study authority proxy arithmetic differs.",
        )
        actual_awh_ids[hr_id] = pk
    _require(awh_count == len(results), "graph_corrupt", "Retained study authority weather hour count differs.")

    _require(
        not WeatherContributor.objects.filter(station_hour__run=run).exclude(authority_weather_hour__run=run).exists(),
        "graph_corrupt",
        "Foreign-run contributor points into study proxy graph.",
    )
    wanted = {
        (actual_awh_ids[s["authority_hour_id"]], actual_slot_ids[s["station_id"], s["authority_hour_id"]]): results[s["authority_hour_id"]]
        for s in prepared["slots"] if s["outcome"] == "selected"
    }
    contrib_seen = set()
    contrib_count = 0
    for awh_id, sh_id, w_num, w_den in (
        WeatherContributor.objects.filter(authority_weather_hour__run=run)
        .values_list("authority_weather_hour_id", "station_hour_id", "effective_weight_numerator", "effective_weight_denominator")
        .iterator(chunk_size=STUDY_BATCH_SIZE)
    ):
        contrib_count += 1
        key = (awh_id, sh_id)
        val = wanted.get(key)
        _require(val is not None and key not in contrib_seen, "graph_corrupt",
                 "Retained study contributor membership differs.")
        contrib_seen.add(key)
        valid = val["temperature_numerator"] is not None
        expected_w = (1, val["contributor_count"]) if valid else (None, None)
        _require((w_num, w_den) == expected_w, "graph_corrupt", "Retained study contributor weights differ.")
    _require(contrib_count == len(wanted), "graph_corrupt", "Retained study contributor count differs.")


def build_study_weather_proxies(*, authorities=STUDY_PROXY_AUTHORITIES, directory=None, base_dir=None):
    """Build or verify exact reuse of 3-authority study weather proxy graphs from reviewed station selections."""
    _require(not connection.in_atomic_block, "outer_transaction",
             "Run study weather proxy preparation outside an enclosing transaction.")
    base = Path(base_dir or settings.BASE_DIR).resolve()
    pkg_dir = Path(directory) if directory is not None else base / STUDY_DIRECTORY
    target_authorities = _resolve_study_authorities(authorities)
    try:
        with transaction.atomic():
            prepared_map = _prepare_study_authorities(
                target_authorities, pkg_dir, base, verify_source_rows=True,
            )
            outputs = {}
            built = {}
            for auth_code in target_authorities:
                prepared = prepared_map[auth_code]
                definition, members = _study_definition(prepared, create=True)
                inputs = _study_inputs(prepared, definition, members)
                results, summary = _study_projection(prepared)
                run = _matching_run(definition, inputs)
                reused = run is not None
                if not reused:
                    run = _save(WeatherProxyRun(
                        definition=definition,
                        input_evidence=inputs,
                        input_sha256=configuration_identity(inputs)[1],
                        algorithm_version=STUDY_ALGORITHM,
                        created_at=timezone.now(),
                        summary=summary,
                    ))
                    _write_study_graph(run, prepared, results)
                _verify_study_graph(run, prepared, inputs, results, summary)
                built[auth_code] = (inputs, prepared["configuration"])
                outputs[auth_code] = {
                    "run_id": run.pk,
                    "definition_id": definition.pk,
                    "input_sha256": run.input_sha256,
                    "reused": reused,
                    "summary": summary,
                }
            del prepared_map
            final_map = _prepare_study_authorities(
                target_authorities, pkg_dir, base, verify_source_rows=False,
            )
            for auth_code in target_authorities:
                final_prep = final_map[auth_code]
                final_def, final_members = _study_definition(final_prep, create=False)
                prev_inputs, prev_cfg = built[auth_code]
                _require(
                    _same(final_prep["configuration"], prev_cfg)
                    and _same(_study_inputs(final_prep, final_def, final_members), prev_inputs),
                    "changed_during_build",
                    "Study weather source or review evidence changed during derivation; transaction rolled back.",
                )
        return {
            "authorities": list(target_authorities),
            "reused": all(item["reused"] for item in outputs.values()),
            "runs": outputs,
        }
    except (ValidationError, ValueError) as error:
        if isinstance(error, WeatherProxyError):
            raise
        raise WeatherProxyError("invalid_derived_evidence", str(error)) from error


def current_study_weather_proxy_runs(
    *, authorities=STUDY_PROXY_AUTHORITIES, directory=None, base_dir=None, verify_source_rows=False,
):
    """Verify and return {authority: (run_or_none, status_code)} for study weather proxies with zero writes."""
    target_authorities = _resolve_study_authorities(authorities)
    base = Path(base_dir or settings.BASE_DIR).resolve()
    pkg_dir = Path(directory) if directory is not None else base / STUDY_DIRECTORY
    try:
        with transaction.atomic():
            prepared_map = _prepare_study_authorities(
                target_authorities, pkg_dir, base, verify_source_rows=verify_source_rows,
            )
            statuses = {}
            for auth_code in target_authorities:
                prepared = prepared_map[auth_code]
                try:
                    definition, members = _study_definition(prepared, create=False)
                except WeatherProxyError as error:
                    statuses[auth_code] = (None, error.code)
                    continue
                inputs = _study_inputs(prepared, definition, members)
                run = _matching_run(definition, inputs)
                if run is None:
                    reason = "stale_run" if WeatherProxyRun.objects.filter(definition=definition).exists() else "not_built"
                    statuses[auth_code] = (None, reason)
                    continue
                results, summary = _study_projection(prepared)
                _verify_study_graph(run, prepared, inputs, results, summary)
                statuses[auth_code] = (run, "current")
            return statuses
    except WeatherProxyError as error:
        return {auth_code: (None, error.code) for auth_code in target_authorities}
    except (ValidationError, ValueError):
        return {auth_code: (None, "invalid_derived_evidence") for auth_code in target_authorities}
