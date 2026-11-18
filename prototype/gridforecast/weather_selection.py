"""Explicit bounded weather review; importing or exporting grants no approval.

ADR-0035. Local serialized writes, not a concurrent review or SQL integrity API.
"""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import hashlib
from pathlib import Path
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_import import PARSER_NAME, PARSER_VERSION, _load_or_verify
from gridforecast.ingestion.noaa_psv import (
    CONTRACTS, DEFAULT_DIRECTORY, END, LOCATOR, SCOPE, START, STATIONS,
    NOAAInputError, json_bytes, parse_json, point, read_package,
)
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    Authority, AuthorityHour, ImportRun, SourceArtifact, SourceRecord,
    SourceRetrieval, WeatherObservation, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.weather_review import EVIDENCE_SCHEMA, valid_weather_evidence


SCHEMA = "gridforecast-weather-review-v1"
POLICY = "adr0008-weather-qc-ranking-v1"


class WeatherSelectionError(ValueError):
    """Inspection failure; never an instruction to repair retained evidence."""


def _require(condition, message):
    if not condition:
        raise WeatherSelectionError(message)


def _instant(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _same(left, right):
    # Canonical typed comparison rejects true in place of 1, including nested JSON.
    try:
        return configuration_identity(left)[0] == configuration_identity(right)[0]
    except (ValueError, TypeError) as error:
        raise WeatherSelectionError("Malformed typed review evidence.") from error


def quality_diagnostics(raw):
    """All applicable rejection reasons; preserve source tokens without aliases."""
    value, numeric = parse_temperature_tenths(raw["temperature"])
    reasons = [] if numeric == "valid" else ["numeric_" + numeric]
    if value is not None and not -900 <= value <= 600:
        reasons.append("physical_range")
    if raw["temperature_Report_Type"] not in ("FM15", "FM16"):
        reasons.append("report_type")
    if raw["temperature_Quality_Code"] not in ("", "1", "5"):
        reasons.append("quality_code")
    if raw["temperature_Measurement_Code"] in ("1", "5", "6", "7", "8", "E"):
        reasons.append("measurement_code")
    return {"numeric": numeric, "reasons": reasons, "unflagged_qc": raw["temperature_Quality_Code"] == ""}


def ranked_proposal(candidates):
    """Resolve no raw conflicts; rank usable evidence only after conflict checks."""
    groups = defaultdict(list)
    for candidate in candidates:
        groups[tuple(candidate[k] for k in ("observed_at_utc", "report_type", "source_code", "source_station_id"))].append(candidate)
    conflicts = [list(key) for key, values in sorted(groups.items()) if len({
        tuple(c["raw_temperature_fields"][k] for k in ("temperature", "measurement_code", "quality_code"))
        for c in values
    }) > 1]
    blockers = []
    if conflicts:
        blockers.append("conflicting_raw_identity")
    if any(c["import"]["status"] != "succeeded" for c in candidates):
        blockers.append("import_not_succeeded")
    usable = [c for c in candidates if not c["diagnostics"]["reasons"]]
    if blockers:
        return conflicts, blockers, "unresolved", None
    if not usable:
        return conflicts, blockers, "excluded", None
    chosen = max(usable, key=lambda c: (
        c["observed_at_utc"], c["report_type"] == "FM16", c["source_code"], c["parent_record"],
        c["import"]["configuration"]["parent_sha256"], c["import"]["configuration_sha256"],
        c["locator"], c["id"],
    ))
    return conflicts, blockers, "selected", chosen["id"]


def _candidate_evidence(candidate, headers, artifact_hashes):
    record, run = candidate.source_record, candidate.source_record.import_run
    config = run.configuration
    _require(run.parser_name == PARSER_NAME and run.parser_version == PARSER_VERSION
             and set(config) == {"scope", "icao", "station", "record_manifest_sha256", "parent_sha256", "mapping_sha256", "contracts"}
             and _same(config["scope"], SCOPE) and _same(config["contracts"], CONTRACTS)
             and isinstance(config["icao"], str)
             and STATIONS.get(config["icao"]) == candidate.station.ghcnh_id == config["station"],
             "Unsupported weather provenance profile; inspect all retained alternatives.")
    for key in ("record_manifest_sha256", "parent_sha256", "mapping_sha256"):
        _require(isinstance(config[key], str) and re.fullmatch(r"[0-9a-f]{64}", config[key]), "Malformed source digest.")
    _require({config["parent_sha256"], config["mapping_sha256"]} <= artifact_hashes,
             "Parent or mapping evidence is absent.")
    raw, locator = record.raw_payload, record.original_locator
    _require(isinstance(raw, dict) and set(raw) == headers and all(isinstance(v, str) for v in raw.values())
             and point(raw, candidate.station.ghcnh_id, record.locator) == candidate.observed_at_utc
             and candidate.temperature_tenths_c == parse_temperature_tenths(raw["temperature"])[0]
             and candidate.report_type == raw["temperature_Report_Type"] and len(candidate.report_type) <= 64
             and candidate.source_code == raw["temperature_Source_Code"] and len(candidate.source_code) <= 64
             and candidate.source_station_id == raw["temperature_Source_Station_ID"] and len(candidate.source_station_id) <= 128,
             "Raw weather header/time evidence differs from the supported profile.")
    _require(isinstance(locator, dict)
             and set(locator) == {"parent_sha256", "parent_record", "physical_start", "physical_end", "extract_record", "raw_sha256"}
             and locator["parent_sha256"] == config["parent_sha256"]
             and isinstance(locator["raw_sha256"], str)
             and re.fullmatch(r"[0-9a-f]{64}", locator["raw_sha256"]), "Malformed original source locator.")
    numbers = {}
    for name in ("parent_record", "physical_start", "physical_end", "extract_record"):
        token = locator[name]
        _require(isinstance(token, str) and re.fullmatch(r"[0-9]{1,18}", token), "Malformed parent-record ordinal.")
        numbers[name] = int(token)
    _require(numbers["parent_record"] >= 2 and numbers["physical_start"] >= 2
             and numbers["physical_end"] >= numbers["physical_start"] and numbers["extract_record"] >= 2
             and record.locator == f"{LOCATOR}:{candidate.station.ghcnh_id}:2025:parent-record:{numbers['parent_record']}",
             "Parent/extract locator disagrees; never rank by fabricated row order.")
    return {
        "id": candidate.pk, "source_record_id": record.pk, "station_id": candidate.station_id,
        "observed_at_utc": _instant(candidate.observed_at_utc), "report_type": candidate.report_type,
        "source_code": candidate.source_code, "source_station_id": candidate.source_station_id,
        "temperature_tenths_c": candidate.temperature_tenths_c,
        "raw_temperature_fields": {"temperature": raw["temperature"], "measurement_code": raw["temperature_Measurement_Code"],
                                   "quality_code": raw["temperature_Quality_Code"]},
        "diagnostics": quality_diagnostics(raw), "locator": record.locator, "parent_record": numbers["parent_record"],
        "original_locator": locator, "payload_sha256": configuration_identity(raw)[1],
        "locator_sha256": configuration_identity(locator)[1],
        "import": {"id": run.pk, "artifact_id": run.artifact_id, "artifact_sha256": run.artifact.sha256,
                   "artifact_byte_size": run.artifact.byte_size, "parser_name": run.parser_name,
                   "parser_version": run.parser_version, "configuration": config,
                   "configuration_sha256": run.configuration_sha256, "status": run.status},
    }


def _decision(value):
    if value is None:
        return None
    return {"id": value.pk, "sequence": value.sequence, "outcome": value.outcome,
            "candidate_id": value.candidate_id, "reviewed_evidence": value.reviewed_evidence,
            "evidence_sha256": value.evidence_sha256, "review_report_sha256": value.review_report_sha256,
            "reviewer": value.reviewer, "reason": value.reason, "decided_at": _instant(value.decided_at)}


def _package_provenance(package):
    """Verify already-retained artifacts/acquisitions; never call their writers."""
    manifest = package.manifest
    for identity in (manifest["parent"], manifest["extract"]["stored"],
                     manifest["mapping"]["original"], manifest["mapping"]["stored"]):
        _require(SourceArtifact.objects.filter(**identity).exists(), "Package artifact is missing or its size differs.")
    acquisitions = []
    for kind, identity in (("parent", manifest["parent"]), ("mapping", manifest["mapping"]["original"])):
        metadata = package.retrieval[kind]
        event = SourceRetrieval.objects.filter(artifact__sha256=identity["sha256"], source_url=metadata["source_url"],
            retrieved_at=datetime.fromisoformat(metadata["completed_at_utc"])).first()
        _require(event is not None and event.product == metadata["product"]
                 and event.timestamp_convention == "UTC observation points; acquisition times do not establish historical publication times"
                 and _same(event.evidence, {"acquisition": metadata}), "Saved acquisition evidence differs or is missing.")
        event.full_clean()
        acquisitions.append({"id": event.pk, "evidence_sha256": configuration_identity(event.evidence)[1]})
    return acquisitions


def _verify_package_records(package, run, records):
    """Bind every required import record to the byte-verified source manifest."""
    expected = {
        f"{LOCATOR}:{package.station}:2025:parent-record:{row['parent_record']}":
        {"parent_sha256": package.manifest["parent"]["sha256"], **{k: str(v) for k, v in row.items()}}
        for row in package.manifest["records"]
    }
    _require(len(records) == run.record_count == len(package.manifest["records"]) == len(expected)
             and {record.locator: record.original_locator for record in records} == expected,
             "Retained package record membership or locators differ.")


def _snapshot(directory=None, *, verify_source_rows=True):
    """Verify source-to-database evidence without invoking any writing importer."""
    try:
        packages = read_package(directory or settings.BASE_DIR / DEFAULT_DIRECTORY, parse_rows=verify_source_rows)
        authority = Authority.objects.get(code="SWPP")
        authority.full_clean()
        hours = {h.interval_start_utc: h.pk for h in AuthorityHour.objects.filter(
            authority=authority, interval_start_utc__gte=START, interval_start_utc__lt=END)}
        expected = [START + timedelta(hours=i) for i in range(168)]
        _require(not set(hours) - set(expected), "Unexpected non-hour spine evidence.")
        stations = {s.ghcnh_id: s for s in WeatherStation.objects.filter(ghcnh_id__in=STATIONS.values())}
        _require(set(stations) == set(STATIONS.values()), "Import all three weather stations before review.")
        contexts = {}
        required_runs = {}
        for package in packages:
            station = stations[package.station]
            station.full_clean()
            config = {"scope": SCOPE, "icao": package.icao, "station": package.station,
                      "record_manifest_sha256": package.manifest_sha256,
                      "parent_sha256": package.manifest["parent"]["sha256"],
                      "mapping_sha256": package.manifest["mapping"]["original"]["sha256"], "contracts": CONTRACTS}
            run = ImportRun.objects.get(artifact__sha256=package.manifest["extract"]["stored"]["sha256"],
                parser_name=PARSER_NAME, parser_version=PARSER_VERSION, configuration_sha256=configuration_identity(config)[1])
            _require(_same(run.configuration, config), "Retained package import configuration differs.")
            run.full_clean()
            if verify_source_rows:
                _load_or_verify(package, run, create=False)
            required_runs[run.pk] = (package, run)
            contexts[station.pk] = {"policy": POLICY, "icao": package.icao, "ghcnh_id": package.station,
                "manifest_sha256": package.manifest_sha256, "parent": package.manifest["parent"],
                "mapping": package.manifest["mapping"], "acquisitions": _package_provenance(package),
                "required_run_id": run.pk, "required_run_status": run.status}
        # Include scoped imports even if interruption left no candidates. Otherwise
        # a candidate-only query could hide unprocessed or orphaned source evidence.
        scoped_runs = []
        for run in ImportRun.objects.filter(parser_name=PARSER_NAME).select_related("artifact").order_by("pk"):
            config = run.configuration
            if (isinstance(config, dict) and isinstance(config.get("station"), str) and config["station"] in stations
                    and isinstance(config.get("scope"), dict) and _same(config["scope"], SCOPE)):
                run.full_clean()
                run.artifact.full_clean()
                station = stations[config["station"]]
                _require(run.parser_version == PARSER_VERSION and isinstance(config.get("icao"), str)
                         and STATIONS.get(config["icao"]) == config["station"]
                         and isinstance(config.get("contracts"), dict) and _same(config["contracts"], CONTRACTS),
                         "Unsupported scoped weather import profile.")
                contexts[station.pk].setdefault("scoped_imports", []).append({
                    "id": run.pk, "status": run.status, "configuration_sha256": run.configuration_sha256,
                    "artifact_sha256": run.artifact.sha256, "record_count": run.record_count,
                    "summary_sha256": configuration_identity(run.validation_summary)[1],
                })
                scoped_runs.append(run)
        grouped, package_records = defaultdict(list), defaultdict(list)
        candidates = list(WeatherObservation.objects.filter(station__in=stations.values(),
            observed_at_utc__gte=START, observed_at_utc__lt=END).select_related("station", "source_record__import_run__artifact").order_by("pk"))
        for candidate in candidates:
            record = candidate.source_record
            if record.import_run_id in required_runs:
                package, _ = required_runs[record.import_run_id]
                _require(candidate.station.ghcnh_id == package.station, "Package candidate belongs to a different station.")
                package_records[record.import_run_id].append(record)
        if verify_source_rows:
            headers = next((set(row["payload"]) for package in packages for row in package.rows), set())
        else:
            for package, run in required_runs.values():
                _verify_package_records(package, run, package_records[run.pk])
            # The complete payload fingerprints below must agree with the
            # decisions frozen by the prepared proxy run before it is returned.
            headers = next((set(r.raw_payload) for records in package_records.values() for r in records
                            if isinstance(r.raw_payload, dict)), set())
        checked_runs = {run.pk for run in scoped_runs}
        for candidate in candidates:
            run = candidate.source_record.import_run
            if run.pk not in checked_runs:
                run.full_clean()
                run.artifact.full_clean()
                checked_runs.add(run.pk)
        artifact_hashes = set(SourceArtifact.objects.values_list("sha256", flat=True))
        for candidate in candidates:
            grouped[(candidate.station_id, candidate.observed_at_utc.replace(minute=0, second=0, microsecond=0))].append(
                _candidate_evidence(candidate, headers, artifact_hashes))
        # All source rows of relevant imports must have corresponding candidates;
        # restricting the query to candidate IDs would hide lost/orphaned evidence.
        run_ids = {c.source_record.import_run_id for c in candidates} | {r.pk for r in scoped_runs}
        records = list(SourceRecord.objects.filter(import_run_id__in=run_ids).values_list("pk", "import_run_id"))
        _require({r[0] for r in records} == {c.source_record_id for c in candidates}, "Source/candidate membership differs in the bounded imports.")
        counts = Counter(r[1] for r in records)
        _require(all(r.status != "succeeded" or r.record_count == counts[r.pk] for r in scoped_runs),
                 "Succeeded import record count differs from retained membership.")
        history = defaultdict(list)
        for event in WeatherSelectionDecision.objects.filter(station__in=stations.values(),
                interval_start_utc__gte=START, interval_start_utc__lt=END).order_by("sequence"):
            history[(event.station_id, event.interval_start_utc)].append(event)
        entries = []
        for icao, ghcnh in STATIONS.items():
            station = stations[ghcnh]
            for instant in expected:
                key = (station.pk, instant)
                retained = grouped[key]
                conflicts, blockers, outcome, chosen = ranked_proposal(retained)
                if instant not in hours:
                    blockers.append("missing_authority_hour")
                if contexts[station.pk]["required_run_status"] != "succeeded":
                    blockers.append("required_import_not_succeeded")
                if any(r["status"] != "succeeded" for r in contexts[station.pk].get("scoped_imports", [])):
                    blockers.append("scoped_import_not_succeeded")
                evidence = {"schema_version": EVIDENCE_SCHEMA, "station_id": station.pk, "interval_start_utc": _instant(instant),
                    "context": {**contexts[station.pk], "authority_hour_id": hours.get(instant)}, "candidates": retained,
                    "conflicting_keys": conflicts, "blockers": blockers, "proposed_outcome": outcome, "proposed_candidate_id": chosen}
                events = history[key]
                entries.append({"icao": icao, "evidence": evidence, "decision_count": len(events),
                                "latest_decision": _decision(events[-1] if events else None)})
        diagnostics = [c["diagnostics"] for group in grouped.values() for c in group]
        reasons = Counter(reason for item in diagnostics for reason in item["reasons"])
        summary = {"expected_station_hours": 504, "expected_authority_hours": 168, "candidate_count": len(candidates),
            "usable_report_count": sum(not item["reasons"] for item in diagnostics),
            "proposed_selected": sum(e["evidence"]["proposed_outcome"] == "selected" for e in entries),
            "proposed_excluded": sum(e["evidence"]["proposed_outcome"] == "excluded" for e in entries),
            "blocked_slots": sum(bool(e["evidence"]["blockers"]) for e in entries),
            "conflicting_keys": sum(len(e["evidence"]["conflicting_keys"]) for e in entries),
            "missing_report_slots": sum(not e["evidence"]["candidates"] for e in entries),
            "rejection_reasons": dict(sorted(reasons.items())), "annual_monthly_gates": "not_evaluated"}
        return {"schema_version": SCHEMA, "scope": SCOPE, "authority_id": authority.pk, "entries": entries, "summary": summary}
    except (KeyError, TypeError, ValueError, ValidationError, Authority.DoesNotExist, ImportRun.DoesNotExist) as error:
        raise WeatherSelectionError("Source/database evidence cannot be verified: " + str(error)) from error


def evidence_snapshot(*, station, interval_start_utc, directory=None):
    _require(isinstance(interval_start_utc, datetime) and not is_naive(interval_start_utc), "Supply an aware UTC hour.")
    utc = interval_start_utc.astimezone(UTC)
    _require(not (utc.minute or utc.second or utc.microsecond), "Supply a whole UTC hour.")
    instant = _instant(interval_start_utc)
    for entry in _snapshot(directory)["entries"]:
        evidence = entry["evidence"]
        if evidence["station_id"] == station.pk and evidence["interval_start_utc"] == instant:
            return evidence
    raise WeatherSelectionError("Station/hour is outside the bounded weather review.")


def _append(evidence, *, outcome, candidate_id, reviewer, reason, report_sha256=""):
    """Internal append after complete snapshot validation in the caller's transaction."""
    previous = WeatherSelectionDecision.objects.filter(station_id=evidence["station_id"],
        interval_start_utc=evidence["interval_start_utc"]).order_by("-sequence").first()
    event = WeatherSelectionDecision(station_id=evidence["station_id"], interval_start_utc=evidence["interval_start_utc"],
        sequence=previous.sequence + 1 if previous else 1, outcome=outcome, candidate_id=candidate_id,
        reviewed_evidence=evidence, evidence_sha256=configuration_identity(evidence)[1], review_report_sha256=report_sha256,
        reviewer=reviewer, reason=reason, decided_at=timezone.now())
    event.full_clean()
    event.save()
    return event


@transaction.atomic
def record_decision(*, station, interval_start_utc, outcome, reviewed_evidence, reviewer, reason, candidate=None, directory=None):
    live = evidence_snapshot(station=station, interval_start_utc=interval_start_utc, directory=directory)
    _require(valid_weather_evidence(reviewed_evidence) and _same(live, reviewed_evidence), "Weather evidence is incomplete or stale.")
    candidate_id = candidate.pk if isinstance(candidate, WeatherObservation) else None
    _require(candidate is None or candidate_id is not None, "Supply a persisted weather candidate.")
    if outcome != "unresolved":
        _require(not live["blockers"] and outcome == live["proposed_outcome"]
                 and candidate_id == live["proposed_candidate_id"], "Decision must follow reviewed QC/ranking; no conflict override.")
    else:
        _require(candidate is None, "Unresolved decisions cannot select a candidate.")
    return _append(live, outcome=outcome, candidate_id=candidate_id, reviewer=reviewer, reason=reason)


def current_selection(*, station, interval_start_utc, directory=None):
    """Return (candidate or None, reason); never approve, repair or hide stale exclusions."""
    evidence = evidence_snapshot(station=station, interval_start_utc=interval_start_utc, directory=directory)
    latest = WeatherSelectionDecision.objects.filter(station=station, interval_start_utc=interval_start_utc).order_by("-sequence").first()
    if latest is None:
        return None, "no_decision"
    if not _same(latest.reviewed_evidence, evidence) or latest.evidence_sha256 != configuration_identity(evidence)[1]:
        return None, "stale_evidence"
    if latest.outcome != "selected":
        return None, latest.outcome
    if evidence["blockers"] or latest.candidate_id != evidence["proposed_candidate_id"]:
        return None, "invalid_selection"
    latest.full_clean()
    return latest.candidate, "selected"


def export_review(path, *, directory=None):
    with transaction.atomic():
        report = _snapshot(directory)
    data = json_bytes(report)
    destination = Path(path)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        _require(destination.read_bytes() == data, "Review destination contains different bytes; no overwrite.")
    except OSError as error:
        raise WeatherSelectionError("Cannot create the review file.") from error
    return {"path": str(destination.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "summary": report["summary"]}


def apply_review(path, *, reviewed_sha256, reviewer, reason, directory=None):
    _require(isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 120, "Supply a nonblank reviewer, at most 120 characters.")
    _require(isinstance(reason, str) and bool(reason.strip()), "Supply a nonblank reason.")
    _require(isinstance(reviewed_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", reviewed_sha256), "Supply the reviewed lowercase SHA-256.")
    try:
        data = Path(path).read_bytes()
        _require(len(data) <= 64 * 1024 * 1024, "Review file exceeds its size limit.")
        _require(hashlib.sha256(data).hexdigest() == reviewed_sha256, "Reviewed SHA-256 differs from file bytes.")
        report = parse_json(data)
        with transaction.atomic():
            live = _snapshot(directory)
            # Compare the entire typed report, including prior history. For replay,
            # restore the exported history only after verifying every appended event.
            _require(isinstance(report, dict) and set(report) == set(live) and report.get("schema_version") == SCHEMA
                     and isinstance(report.get("entries"), list) and len(report["entries"]) == 504,
                     "Malformed review scope/schema; export and inspect again.")
            states = []
            for expected, actual in zip(report["entries"], live["entries"]):
                _require(isinstance(expected, dict) and set(expected) == set(actual), "Malformed review entry.")
                old_count, current_count = expected["decision_count"], actual["decision_count"]
                _require(type(old_count) is int and old_count >= 0, "Invalid prior history count.")
                _require(not actual["evidence"]["blockers"], "Weather batch blocked; inspect conflicts, import status and missing spine.")
                if current_count == old_count:
                    states.append("new")
                elif current_count == old_count + 1:
                    latest = actual["latest_decision"]
                    prior = list(WeatherSelectionDecision.objects.filter(
                        station_id=actual["evidence"]["station_id"], interval_start_utc=actual["evidence"]["interval_start_utc"]
                    ).order_by("-sequence")[:2])
                    _require(latest["review_report_sha256"] == reviewed_sha256 and latest["reviewer"] == reviewer
                             and latest["reason"] == reason and latest["sequence"] == (prior[1].sequence + 1 if len(prior) > 1 else 1)
                             and latest["outcome"] == actual["evidence"]["proposed_outcome"]
                             and latest["candidate_id"] == actual["evidence"]["proposed_candidate_id"]
                             and latest["evidence_sha256"] == configuration_identity(actual["evidence"])[1]
                             and _same(latest["reviewed_evidence"], actual["evidence"]), "Unrelated or changed review history; no replay.")
                    actual["decision_count"] = old_count
                    actual["latest_decision"] = _decision(prior[1] if len(prior) > 1 else None)
                    states.append("reused")
                else:
                    raise WeatherSelectionError("Intervening or partial review history; no repair.")
            _require(len(set(states)) == 1 and _same(report, live), "Incomplete, malformed, stale or partial review; inspect a fresh export.")
            reused = states[0] == "reused"
            if not reused:
                for entry in live["entries"]:
                    evidence = entry["evidence"]
                    _append(evidence, outcome=evidence["proposed_outcome"], candidate_id=evidence["proposed_candidate_id"],
                            reviewer=reviewer, reason=reason, report_sha256=reviewed_sha256)
                # A final independent snapshot catches changed source evidence or
                # unexpected history during the transaction, rolling back all writes.
                after = _snapshot(directory)
                for before, entry in zip(live["entries"], after["entries"]):
                    latest = entry["latest_decision"]
                    _require(entry["decision_count"] == before["decision_count"] + 1
                             and _same(entry["evidence"], before["evidence"])
                             and latest["review_report_sha256"] == reviewed_sha256
                             and latest["reviewer"] == reviewer and latest["reason"] == reason
                             and latest["outcome"] == before["evidence"]["proposed_outcome"]
                             and latest["candidate_id"] == before["evidence"]["proposed_candidate_id"]
                             and latest["evidence_sha256"] == configuration_identity(before["evidence"])[1]
                             and _same(latest["reviewed_evidence"], before["evidence"]),
                             "Weather evidence changed during application; batch rolled back.")
    except (OSError, NOAAInputError) as error:
        raise WeatherSelectionError("Cannot read a valid weather review file: " + str(error)) from error
    return {"sha256": reviewed_sha256, "reused": reused, "created_decisions": 0 if reused else 504, "verified_decisions": 504}
