"""Explicit bounded weather review; importing or exporting grants no approval.

ADR-0035. Local serialized writes, not a concurrent review or SQL integrity API.
"""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import hashlib
from itertools import batched
import json
from pathlib import Path
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.ingestion import noaa_study
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_import import PARSER_NAME, PARSER_VERSION, _load_or_verify
from gridforecast.ingestion.noaa_psv import (
    CONTRACTS, DEFAULT_DIRECTORY, END, HEADER_SHA256, LOCATOR, PROJECTED_FIELDS_13, SCOPE, START, STATIONS,
    TOTAL_BYTES, NOAAInputError, checked, identity, json_bytes, parse_json, point, read_file, read_package,
)
from gridforecast.ingestion.noaa_study import TARGET_END, TARGET_START, WARMUP_START, read_noaa_study
from gridforecast.ingestion.noaa_study_import import (
    PARSER_NAME as STUDY_PARSER_NAME, PARSER_VERSION as STUDY_PARSER_VERSION,
    _reject_development_database as _reject_study_development_database,
    verify_noaa_study_import,
)
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    Authority, AuthorityHour, ImportRun, SourceArtifact, SourceRecord,
    SourceRetrieval, WeatherObservation, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.provenance import _raw_tree_valid
from gridforecast.models.weather_review import EVIDENCE_SCHEMA, valid_weather_evidence


SCHEMA = "gridforecast-weather-review-v1"
POLICY = "adr0008-weather-qc-ranking-v1"
STUDY_APPROVAL_MANIFEST_SCHEMA = "gridforecast-study-selection-approval-v1"
STUDY_SUMMARY_SCHEMA = "gridforecast-noaa-study-selection-summary-v1"
STUDY_STREAM_DOMAIN = b"gridforecast-noaa-study-selection-stream-v1\n"
STUDY_BATCH_SIZE = 5000
STUDY_DISPOSITIONS = ("selected", "excluded_no_reports", "excluded_rejected_only", "blocked")
_DECIMAL_RE = re.compile(r"[0-9]{1,18}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_PROJECTED_FIELDS_13_SET = frozenset(PROJECTED_FIELDS_13)
_STUDY_LOCATOR_KEYS = frozenset((
    "parent_sha256", "parent_record", "physical_start", "physical_end", "extract_record", "raw_sha256",
))
_STUDY_CONFIG_KEYS = frozenset((
    "schema_version", "scope", "authority", "role", "icao", "station",
    "ncdc_station_id", "year", "parent_sha256", "locator_sha256",
    "homr_sha256", "homr_stored_sha256", "contracts",
))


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


def _study_canonical_update(hasher, payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _expected_study_hours():
    total = int((TARGET_END - WARMUP_START).total_seconds() // 3600)
    _require(total > 0, "Study weather evaluation window must be non-empty.")
    return tuple(WARMUP_START + timedelta(hours=h) for h in range(total))


def _study_periods():
    return {
        "warmup": (WARMUP_START, TARGET_START),
        "target": (TARGET_START, TARGET_END),
    }


def _verify_study_package_metadata(directory):
    """Verify 68-file package membership, manifest, and stored binary hashes without decompressing PSVs."""
    root = Path(directory)
    expected_files = noaa_study._expected_package_files()
    _require(root.is_dir(), "NOAA study package directory does not exist.")
    actual_entries = list(root.iterdir())
    _require(
        all(not entry.is_symlink() and entry.is_file() for entry in actual_entries)
        and {entry.name for entry in actual_entries} == expected_files,
        "NOAA study package file membership disagrees with expected 68 files.",
    )
    manifest_raw = read_file(root, noaa_study.MANIFEST_NAME)
    manifest = parse_json(manifest_raw)
    _require(
        isinstance(manifest, dict)
        and set(manifest) == {"schema_version", "scope", "contracts", "stations", "psvs"}
        and manifest["schema_version"] == noaa_study.SCHEMA_VERSION
        and manifest["scope"] == noaa_study._scope()
        and manifest["contracts"] == noaa_study.STUDY_CONTRACTS
        and isinstance(manifest["stations"], dict)
        and set(manifest["stations"]) == {s.icao for s in noaa_study.STATIONS_13}
        and isinstance(manifest["psvs"], dict)
        and set(manifest["psvs"]) == {src.parent_name for src in noaa_study.PSV_SOURCES_26},
        "NOAA study manifest schema, scope, or inventory differs.",
    )
    total_stored = len(manifest_raw)
    for st in noaa_study.STATIONS_13:
        entry = manifest["stations"][st.icao]
        _require(
            isinstance(entry, dict)
            and entry.get("authority") == st.authority
            and entry.get("role") == st.role
            and entry.get("ghcnh_id") == st.ghcnh_id
            and entry.get("ncdc_station_id") == st.homr_ncdc_station_id
            and entry.get("original") == {"sha256": st.homr_sha256, "byte_size": st.homr_byte_size}
            and entry.get("acquisition_sha256") == st.homr_retrieval_sha256,
            f"Station HOMR identity disagrees with frozen record ({st.icao}).",
        )
        blob = read_file(root, st.homr_extract_name)
        checked(blob, entry["stored"])
        total_stored += len(blob)
        _require(total_stored <= TOTAL_BYTES, "NOAA study package exceeds size limit.")
    for src in noaa_study.PSV_SOURCES_26:
        entry = manifest["psvs"][src.parent_name]
        _require(
            isinstance(entry, dict)
            and entry.get("icao") == src.icao
            and entry.get("station") == src.ghcnh_id
            and entry.get("year") == src.year
            and entry.get("header_sha256") == HEADER_SHA256
            and entry.get("parent") == {"sha256": src.parent_sha256, "byte_size": src.parent_byte_size}
            and type(entry.get("rows")) is int and entry["rows"] >= 0,
            f"PSV manifest metadata disagrees with frozen identity ({src.parent_name}).",
        )
        artifacts = entry.get("artifacts", {})
        _require(
            isinstance(artifacts, dict) and set(artifacts) == {src.extract_name, src.locator_name},
            f"PSV artifact keys mismatch ({src.parent_name}).",
        )
        ext_blob = read_file(root, src.extract_name)
        loc_blob = read_file(root, src.locator_name)
        checked(ext_blob, artifacts[src.extract_name]["stored"])
        checked(loc_blob, artifacts[src.locator_name]["stored"])
        total_stored += len(ext_blob) + len(loc_blob)
        _require(total_stored <= TOTAL_BYTES, "NOAA study package exceeds size limit.")
    return {"manifest_sha256": identity(manifest_raw)["sha256"]}, manifest["stations"], manifest["psvs"]


def _verify_artifact(identity_dict):
    found = SourceArtifact.objects.filter(sha256=identity_dict["sha256"]).first()
    _require(
        found is not None and found.byte_size == identity_dict["byte_size"],
        "Retained study weather source artifact is absent or differs.",
    )
    found.full_clean()


def _verify_retrieval(sha256, *, source_url, retrieved_at, product, evidence):
    convention = "UTC observation points; acquisition times do not establish historical publication times"
    found = SourceRetrieval.objects.filter(
        artifact__sha256=sha256, source_url=source_url, retrieved_at=retrieved_at,
    ).first()
    _require(
        found is not None
        and found.product == product
        and found.timestamp_convention == convention
        and _same(found.evidence, evidence),
        "Retained study weather retrieval evidence differs or is absent.",
    )
    found.full_clean()


def _verify_study_runs_fast(directory):
    _reject_study_development_database()
    package_summary, stations_meta, psvs_meta = _verify_study_package_metadata(directory)
    station_by_icao = {st.icao: st for st in noaa_study.STATIONS_13}
    scope_obj = noaa_study._scope()
    runs = []
    for src in noaa_study.PSV_SOURCES_26:
        st = station_by_icao[src.icao]
        homr = stations_meta[st.icao]
        entry = psvs_meta[src.parent_name]
        configuration = {
            "schema_version": noaa_study.SCHEMA_VERSION,
            "scope": scope_obj,
            "authority": st.authority,
            "role": st.role,
            "icao": st.icao,
            "station": st.ghcnh_id,
            "ncdc_station_id": st.homr_ncdc_station_id,
            "year": src.year,
            "parent_sha256": src.parent_sha256,
            "locator_sha256": entry["artifacts"][src.locator_name]["stored"]["sha256"],
            "homr_sha256": homr["original"]["sha256"],
            "homr_stored_sha256": homr["stored"]["sha256"],
            "contracts": noaa_study.STUDY_CONTRACTS,
        }
        _, digest = configuration_identity(configuration)
        extract_sha256 = entry["artifacts"][src.extract_name]["stored"]["sha256"]
        run = ImportRun.objects.select_related("artifact").filter(
            artifact__sha256=extract_sha256,
            parser_name=STUDY_PARSER_NAME,
            parser_version=STUDY_PARSER_VERSION,
            configuration_sha256=digest,
        ).first()
        _require(
            run is not None
            and run.status == ImportRun.Status.SUCCEEDED
            and _same(run.configuration, configuration)
            and run.record_count == entry["rows"],
            f"Retained study weather import run is missing, not succeeded, or differs ({src.parent_name}).",
        )
        run.full_clean()
        run.artifact.full_clean()
        _verify_artifact(entry["parent"])
        _verify_artifact(entry["artifacts"][src.extract_name]["stored"])
        _verify_artifact(entry["artifacts"][src.locator_name]["stored"])
        _verify_artifact(homr["original"])
        _verify_artifact(homr["stored"])
        psv_acq = entry["acquisition"]
        _verify_retrieval(
            entry["parent"]["sha256"],
            source_url=psv_acq["source_url"],
            retrieved_at=datetime.fromisoformat(psv_acq["retrieved_at_utc"]),
            product=f"NOAA GHCNh v1.1 {src.year} station-year PSV",
            evidence={k: psv_acq[k] for k in ("saved_metadata_sha256", "http_status", "http_headers")},
        )
        homr_acq = homr["acquisition"]
        _verify_retrieval(
            homr["original"]["sha256"],
            source_url=homr_acq["source_url"],
            retrieved_at=datetime.fromisoformat(homr_acq["completed_at_utc"]),
            product=homr_acq["product"],
            evidence={"acquisition": homr_acq},
        )
        runs.append(run)
    return package_summary, runs, stations_meta


def _study_candidate_evidence(cand, st_spec, expected_scope, expected_config_keys, artifact_hashes):
    record = cand.source_record
    run = record.import_run
    config = run.configuration
    obs_utc = cand.observed_at_utc.astimezone(UTC)
    obs_year = obs_utc.year
    _require(
        run.parser_name == STUDY_PARSER_NAME
        and run.parser_version == STUDY_PARSER_VERSION
        and isinstance(config, dict)
        and set(config) == expected_config_keys
        and config["schema_version"] == noaa_study.SCHEMA_VERSION
        and _same(config["scope"], expected_scope)
        and _same(config["contracts"], noaa_study.STUDY_CONTRACTS)
        and config["authority"] == st_spec.authority
        and config["role"] == st_spec.role
        and config["icao"] == st_spec.icao
        and config["station"] == st_spec.ghcnh_id
        and config["ncdc_station_id"] == st_spec.homr_ncdc_station_id
        and config["year"] == obs_year
        and obs_year in (2024, 2025),
        "Unsupported study weather provenance profile; inspect all retained alternatives.",
    )
    for key in ("parent_sha256", "locator_sha256", "homr_sha256", "homr_stored_sha256"):
        _require(
            isinstance(config[key], str) and _SHA256_RE.fullmatch(config[key]) is not None
            and config[key] in artifact_hashes,
            "Study weather parent or mapping artifact evidence is absent.",
        )

    raw = record.raw_payload
    loc = record.original_locator
    _require(
        isinstance(raw, dict)
        and set(raw) == set(PROJECTED_FIELDS_13)
        and all(isinstance(v, str) for v in raw.values())
        and point(raw, st_spec.ghcnh_id, record.locator, expected_year=obs_year) == obs_utc
        and cand.temperature_tenths_c == parse_temperature_tenths(raw["temperature"])[0]
        and cand.report_type == raw["temperature_Report_Type"]
        and cand.source_code == raw["temperature_Source_Code"]
        and cand.source_station_id == raw["temperature_Source_Station_ID"],
        "Retained 13-field study weather payload differs from candidate row.",
    )
    _require(
        isinstance(loc, dict)
        and set(loc) == {"parent_sha256", "parent_record", "physical_start", "physical_end", "extract_record", "raw_sha256"}
        and loc["parent_sha256"] == config["parent_sha256"]
        and isinstance(loc["raw_sha256"], str)
        and _SHA256_RE.fullmatch(loc["raw_sha256"]) is not None
        and _raw_tree_valid(loc),
        "Malformed original study weather locator.",
    )
    nums = {}
    for name in ("parent_record", "physical_start", "physical_end", "extract_record"):
        token = loc[name]
        _require(isinstance(token, str) and _DECIMAL_RE.fullmatch(token) is not None, "Malformed parent-record ordinal.")
        nums[name] = int(token)
    _require(
        nums["parent_record"] >= 2
        and nums["physical_start"] >= 2
        and nums["physical_end"] >= nums["physical_start"]
        and nums["extract_record"] >= 2
        and record.locator == f"{LOCATOR}:{st_spec.ghcnh_id}:{obs_year}:parent-record:{nums['parent_record']}",
        "Parent/extract study weather locator disagrees.",
    )
    diagnostics = quality_diagnostics(raw)
    return {
        "id": cand.pk,
        "source_record_id": record.pk,
        "station_id": cand.station_id,
        "observed_at_utc": _instant(obs_utc),
        "report_type": cand.report_type,
        "source_code": cand.source_code,
        "source_station_id": cand.source_station_id,
        "temperature_tenths_c": cand.temperature_tenths_c,
        "raw_temperature_fields": {
            "temperature": raw["temperature"],
            "measurement_code": raw["temperature_Measurement_Code"],
            "quality_code": raw["temperature_Quality_Code"],
        },
        "diagnostics": diagnostics,
        "locator": record.locator,
        "parent_record": nums["parent_record"],
        "import": {
            "id": run.pk,
            "status": run.status,
            "configuration": config,
            "configuration_sha256": run.configuration_sha256,
        },
    }


def _evaluate_study_weather(
    *,
    directory,
    base_dir,
    verify_source_rows=True,
    stations=None,
    include_slot_evidence=True,
    retain_reviewed_evidence=True,
):
    """Verify full-study NOAA source-to-DB state and evaluate deterministic QC/ranking over expected slots."""
    try:
        all_stations = noaa_study.STATIONS_13
        stations = all_stations if stations is None else tuple(stations)
        directory = Path(directory)
        base_dir = Path(base_dir).resolve()
        if verify_source_rows:
            package_summary, sources = read_noaa_study(directory)
            req_runs, _, _ = verify_noaa_study_import(package_summary, sources, directory=directory, base_dir=base_dir)
            stations_meta = {s.station.icao: s.homr_entry for s in sources}
        else:
            package_summary, req_runs, stations_meta = _verify_study_runs_fast(directory)

        all_db_stations = {s.ghcnh_id: s for s in WeatherStation.objects.filter(ghcnh_id__in=[st.ghcnh_id for st in all_stations])}
        _require(set(all_db_stations) == {st.ghcnh_id for st in all_stations}, "Import all 13 study weather stations before selection.")
        for station_obj in all_db_stations.values():
            station_obj.full_clean()

        req_by_ghcnh_year = {}
        for run, src in zip(req_runs, noaa_study.PSV_SOURCES_26, strict=True):
            req_by_ghcnh_year[src.ghcnh_id, src.year] = run

        scoped_study_runs = list(
            ImportRun.objects.filter(parser_name=STUDY_PARSER_NAME).select_related("artifact").order_by("pk")
        )
        runs_by_id = {}
        checked_runs = set()
        for run in [*req_runs, *scoped_study_runs]:
            runs_by_id[run.pk] = run
            if run.pk not in checked_runs:
                run.full_clean()
                run.artifact.full_clean()
                checked_runs.add(run.pk)

        expected_hours = _expected_study_hours()
        warmup_bound, target_bound = WARMUP_START, TARGET_END
        all_station_pks = [all_db_stations[st.ghcnh_id].pk for st in all_stations]
        spec_by_station_pk = {all_db_stations[st.ghcnh_id].pk: st for st in all_stations}
        target_pks = {all_db_stations[st.ghcnh_id].pk for st in stations}

        expected_scope = noaa_study._scope()
        expected_contracts = noaa_study.STUDY_CONTRACTS
        artifact_hashes = set(SourceArtifact.objects.values_list("sha256", flat=True))
        validated_runs = {}

        # Audit ALL 13 stations' in-window candidates and source-record completeness so no subset hides corruption.
        grouped = defaultdict(list)
        seen_sr_ids = set()
        cand_run_ids = set()
        reason_counts = Counter()
        total_raw_reports = 0
        total_usable_reports = 0

        candidates_qs = (
            WeatherObservation.objects.filter(
                station_id__in=all_station_pks,
                observed_at_utc__gte=warmup_bound,
                observed_at_utc__lt=target_bound,
            )
            .values_list(
                "pk",
                "station_id",
                "observed_at_utc",
                "report_type",
                "source_code",
                "source_station_id",
                "temperature_tenths_c",
                "source_record_id",
                "source_record__locator",
                "source_record__raw_payload",
                "source_record__original_locator",
                "source_record__import_run_id",
            )
            .order_by("pk")
        )
        for (
            cand_pk, station_id, observed_at_utc, report_type, source_code, source_station_id,
            temp_tenths, sr_id, sr_locator, raw, loc, run_id,
        ) in candidates_qs.iterator(chunk_size=STUDY_BATCH_SIZE):
            run_cache_key = (run_id, station_id)
            cached_run = validated_runs.get(run_cache_key)
            if cached_run is None:
                run = runs_by_id.get(run_id)
                if run is None:
                    run = ImportRun.objects.select_related("artifact").get(pk=run_id)
                    runs_by_id[run_id] = run
                if run_id not in checked_runs:
                    run.full_clean()
                    run.artifact.full_clean()
                    checked_runs.add(run_id)
                st_spec = spec_by_station_pk[station_id]
                config = run.configuration
                _require(
                    run.parser_name == STUDY_PARSER_NAME
                    and run.parser_version == STUDY_PARSER_VERSION
                    and isinstance(config, dict)
                    and set(config) == _STUDY_CONFIG_KEYS
                    and config["schema_version"] == noaa_study.SCHEMA_VERSION
                    and _same(config["scope"], expected_scope)
                    and _same(config["contracts"], expected_contracts)
                    and config["authority"] == st_spec.authority
                    and config["role"] == st_spec.role
                    and config["icao"] == st_spec.icao
                    and config["station"] == st_spec.ghcnh_id
                    and config["ncdc_station_id"] == st_spec.homr_ncdc_station_id
                    and config["year"] in (2024, 2025),
                    "Unsupported study weather provenance profile; inspect all retained alternatives.",
                )
                for key in ("parent_sha256", "locator_sha256", "homr_sha256", "homr_stored_sha256"):
                    _require(
                        isinstance(config[key], str) and _SHA256_RE.fullmatch(config[key]) is not None
                        and config[key] in artifact_hashes,
                        "Study weather parent or mapping artifact evidence is absent.",
                    )
                cached_run = (
                    st_spec,
                    config["year"],
                    config["parent_sha256"],
                    {
                        "id": run.pk,
                        "status": run.status,
                        "configuration": config,
                        "configuration_sha256": run.configuration_sha256,
                    },
                )
                validated_runs[run_cache_key] = cached_run
            else:
                st_spec, _, _, _ = cached_run

            run_year = cached_run[1]
            expected_parent_sha256 = cached_run[2]
            import_meta = cached_run[3]
            cand_run_ids.add(run_id)
            seen_sr_ids.add(sr_id)

            obs_utc = observed_at_utc.astimezone(UTC)
            obs_year = obs_utc.year
            _require(
                obs_year == run_year,
                "Unsupported study weather provenance profile; inspect all retained alternatives.",
            )
            _require(
                isinstance(raw, dict)
                and raw.keys() == _PROJECTED_FIELDS_13_SET
                and all(isinstance(v, str) for v in raw.values())
                and point(raw, st_spec.ghcnh_id, sr_locator, expected_year=obs_year) == obs_utc
                and temp_tenths == parse_temperature_tenths(raw["temperature"])[0]
                and report_type == raw["temperature_Report_Type"]
                and source_code == raw["temperature_Source_Code"]
                and source_station_id == raw["temperature_Source_Station_ID"],
                "Retained 13-field study weather payload differs from candidate row.",
            )
            _require(
                isinstance(loc, dict)
                and loc.keys() == _STUDY_LOCATOR_KEYS
                and loc["parent_sha256"] == expected_parent_sha256
                and isinstance(loc["raw_sha256"], str)
                and _SHA256_RE.fullmatch(loc["raw_sha256"]) is not None
                and _raw_tree_valid(loc),
                "Malformed original study weather locator.",
            )
            nums = {}
            for name in ("parent_record", "physical_start", "physical_end", "extract_record"):
                token = loc[name]
                _require(isinstance(token, str) and _DECIMAL_RE.fullmatch(token) is not None, "Malformed parent-record ordinal.")
                nums[name] = int(token)
            _require(
                nums["parent_record"] >= 2
                and nums["physical_start"] >= 2
                and nums["physical_end"] >= nums["physical_start"]
                and nums["extract_record"] >= 2
                and sr_locator == f"{LOCATOR}:{st_spec.ghcnh_id}:{obs_year}:parent-record:{nums['parent_record']}",
                "Parent/extract study weather locator disagrees.",
            )
            if station_id in target_pks:
                diagnostics = quality_diagnostics(raw)
                total_raw_reports += 1
                diag_reasons = diagnostics["reasons"]
                if diag_reasons:
                    for r in diag_reasons:
                        reason_counts[r] += 1
                else:
                    total_usable_reports += 1
                hour_utc = obs_utc.replace(minute=0, second=0, microsecond=0)
                grouped[station_id, hour_utc].append({
                    "id": cand_pk,
                    "source_record_id": sr_id,
                    "station_id": station_id,
                    "observed_at_utc": _instant(obs_utc),
                    "report_type": report_type,
                    "source_code": source_code,
                    "source_station_id": source_station_id,
                    "temperature_tenths_c": temp_tenths,
                    "raw_temperature_fields": {
                        "temperature": raw["temperature"],
                        "measurement_code": raw["temperature_Measurement_Code"],
                        "quality_code": raw["temperature_Quality_Code"],
                    },
                    "diagnostics": diagnostics,
                    "locator": sr_locator,
                    "parent_record": nums["parent_record"],
                    "import": import_meta,
                })

        # Ensure zero orphaned SourceRecords across all in-scope study runs when verifying the full cohort.
        if not verify_source_rows and WARMUP_START == datetime(2024, 12, 1, tzinfo=UTC) and TARGET_END == datetime(2026, 1, 1, tzinfo=UTC):
            all_relevant_run_ids = {r.pk for r in req_runs} | {r.pk for r in scoped_study_runs} | cand_run_ids
            records_meta = list(
                SourceRecord.objects.filter(import_run_id__in=all_relevant_run_ids)
                .values_list("pk", "import_run_id")
                .iterator(chunk_size=STUDY_BATCH_SIZE)
            )
            _require(
                {pk for pk, _ in records_meta} == seen_sr_ids,
                "Source/candidate membership differs across retained study weather imports.",
            )
            rec_counts = Counter(ir_id for _, ir_id in records_meta)
            for run in scoped_study_runs:
                _require(
                    run.status != ImportRun.Status.SUCCEEDED or run.record_count == rec_counts[run.pk],
                    "Succeeded study weather import record count differs from retained SourceRecord membership.",
                )
        else:
            # Verify at minimum that scoped runs with observations have complete SourceRecord membership in-window,
            # or for custom window tests ensure no orphan SourceRecords exist in any matching run.
            all_relevant_run_ids = {r.pk for r in req_runs} | {r.pk for r in scoped_study_runs} | cand_run_ids
            extra_orphans = (
                SourceRecord.objects.filter(import_run_id__in=all_relevant_run_ids, weatherobservation__isnull=True).exists()
            )
            _require(not extra_orphans, "Orphaned study weather SourceRecord detected without candidate row.")

        scoped_runs_by_station_year = defaultdict(list)
        all_relevant_runs = list(ImportRun.objects.filter(pk__in=({r.pk for r in req_runs} | {r.pk for r in scoped_study_runs} | cand_run_ids)).select_related("artifact").order_by("pk"))
        run_meta = {}
        for run in all_relevant_runs:
            run_meta[run.pk] = [
                run.artifact.sha256, run.parser_name, run.parser_version, run.configuration_sha256, run.status,
            ]
            cfg = run.configuration
            if isinstance(cfg, dict) and isinstance(cfg.get("station"), str) and isinstance(cfg.get("year"), int):
                scoped_runs_by_station_year[cfg["station"], cfg["year"]].append(run)

        manifest_sha = package_summary["manifest_sha256"]
        hasher = hashlib.sha256(STUDY_STREAM_DOMAIN)
        _study_canonical_update(
            hasher,
            {
                "policy_version": POLICY,
                "noaa_manifest_sha256": manifest_sha,
                "scope": {
                    "authorities": list(noaa_study.AUTHORITIES),
                    "stations": {st.icao: st.ghcnh_id for st in stations},
                    "warmup": [WARMUP_START.isoformat(), TARGET_START.isoformat()],
                    "target": [TARGET_START.isoformat(), TARGET_END.isoformat()],
                },
                "runs": sorted(run_meta.values()),
            },
        )

        counts = {"expected_station_hours": 0, **{d: 0 for d in STUDY_DISPOSITIONS}}
        by_period = {
            period: {"expected_station_hours": 0, **{d: 0 for d in STUDY_DISPOSITIONS}}
            for period in ("warmup", "target")
        }
        by_station = {}
        blocked_samples = []
        slots = {}

        hour_meta = []
        for instant in expected_hours:
            utc_hr = instant.astimezone(UTC)
            period = "warmup" if utc_hr < TARGET_START else "target"
            hour_meta.append((utc_hr, utc_hr.year, _instant(utc_hr), period))

        for st in stations:
            db_station = all_db_stations[st.ghcnh_id]
            st_counts = {
                "authority": st.authority,
                "role": st.role,
                "expected_station_hours": 0,
                **{d: 0 for d in STUDY_DISPOSITIONS},
            }
            by_station[st.icao] = st_counts
            for utc_hr, hr_year, instant_iso, period in hour_meta:
                req_run = req_by_ghcnh_year[st.ghcnh_id, hr_year]
                cand_list = grouped.get((db_station.pk, utc_hr), ())
                conflicts, blockers, outcome, chosen_id = ranked_proposal(cand_list)
                if req_run.status != ImportRun.Status.SUCCEEDED:
                    blockers.append("required_import_not_succeeded")
                if any(r.status != ImportRun.Status.SUCCEEDED for r in scoped_runs_by_station_year[st.ghcnh_id, hr_year]):
                    blockers.append("scoped_import_not_succeeded")
                if blockers:
                    outcome = "unresolved"
                    chosen_id = None
                    disposition = "blocked"
                    if len(blocked_samples) < 20:
                        blocked_samples.append({
                            "icao": st.icao,
                            "interval_start_utc": instant_iso,
                            "blockers": blockers,
                            "conflict_count": len(conflicts),
                        })
                elif outcome == "selected":
                    disposition = "selected"
                elif not cand_list:
                    disposition = "excluded_no_reports"
                else:
                    disposition = "excluded_rejected_only"

                counts["expected_station_hours"] += 1
                counts[disposition] += 1
                by_period[period]["expected_station_hours"] += 1
                by_period[period][disposition] += 1
                st_counts["expected_station_hours"] += 1
                st_counts[disposition] += 1

                sorted_cands_digest = [
                    [
                        c["locator"],
                        c["observed_at_utc"],
                        c["report_type"],
                        c["source_code"],
                        c["source_station_id"],
                        c["raw_temperature_fields"]["temperature"],
                        c["raw_temperature_fields"]["measurement_code"],
                        c["raw_temperature_fields"]["quality_code"],
                        c["diagnostics"]["reasons"],
                        run_meta[c["import"]["id"]],
                    ]
                    for c in sorted(
                        cand_list,
                        key=lambda item: (
                            item["locator"], item["observed_at_utc"], item["report_type"],
                            item["source_code"], item["source_station_id"],
                        ),
                    )
                ]
                chosen_cand = next((c for c in cand_list if c["id"] == chosen_id), None)
                _study_canonical_update(
                    hasher,
                    [
                        period, st.authority, st.role, st.icao, st.ghcnh_id,
                        instant_iso, disposition, chosen_cand["locator"] if chosen_cand else None,
                        sorted_cands_digest, conflicts, blockers,
                    ],
                )

                if include_slot_evidence:
                    compact_cands = [
                        {
                            "id": c["id"],
                            "source_record_id": c["source_record_id"],
                            "observed_at_utc": c["observed_at_utc"],
                            "temperature_tenths_c": c["temperature_tenths_c"],
                            "reasons": c["diagnostics"]["reasons"],
                            "locator": c["locator"],
                        }
                        for c in sorted(cand_list, key=lambda item: item["id"])
                    ]
                    evidence = {
                        "schema_version": EVIDENCE_SCHEMA,
                        "station_id": db_station.pk,
                        "interval_start_utc": instant_iso,
                        "context": {
                            "policy": POLICY,
                            "icao": st.icao,
                            "ghcnh_id": st.ghcnh_id,
                            "manifest_sha256": manifest_sha,
                            "import_run_id": req_run.pk,
                        },
                        "candidates": compact_cands,
                        "conflicting_keys": conflicts,
                        "blockers": blockers,
                        "proposed_outcome": outcome,
                        "proposed_candidate_id": chosen_id,
                    }
                    _, ev_sha = configuration_identity(evidence)
                    slots[db_station.pk, utc_hr] = {
                        "station_id": db_station.pk,
                        "icao": st.icao,
                        "ghcnh_id": st.ghcnh_id,
                        "interval_start_utc": utc_hr,
                        "instant_iso": instant_iso,
                        "period": period,
                        "disposition": disposition,
                        "proposed_outcome": outcome,
                        "proposed_candidate_id": chosen_id,
                        "temperature_tenths_c": chosen_cand["temperature_tenths_c"] if chosen_cand else None,
                        "candidates_meta": compact_cands,
                        "blockers": blockers,
                        "reviewed_evidence": evidence if retain_reviewed_evidence else None,
                        "evidence_sha256": ev_sha,
                    }

        existing_decisions = WeatherSelectionDecision.objects.filter(
            station_id__in=[all_db_stations[st.ghcnh_id].pk for st in stations],
            interval_start_utc__gte=warmup_bound,
            interval_start_utc__lt=target_bound,
        ).count()
        summary = {
            "schema_version": STUDY_SUMMARY_SCHEMA,
            "noaa_manifest_sha256": manifest_sha,
            "policy_version": POLICY,
            "evidence_sha256": hasher.hexdigest(),
            "counts": counts,
            "by_period": by_period,
            "by_station": by_station,
            "raw_report_count": total_raw_reports,
            "usable_report_count": total_usable_reports,
            "rejection_reasons": dict(sorted(reason_counts.items())),
            "blocked_samples": blocked_samples,
            "existing_decisions": existing_decisions,
        }
        return summary, slots, {
            "stations": all_db_stations,
            "station_specs": stations,
            "expected_hours": expected_hours,
            "stations_meta": stations_meta,
        }
    except (
        NOAAInputError, KeyError, TypeError, ValueError, ValidationError,
        ImportRun.DoesNotExist, WeatherStation.DoesNotExist,
    ) as error:
        if isinstance(error, WeatherSelectionError):
            raise
        raise WeatherSelectionError("Source/database evidence cannot be verified: " + str(error)) from error


def inspect_noaa_study_selection(*, directory=None, base_dir=None):
    """Compute read-only 13-station NOAA annual summary, counts, and streaming SHA-256 digest."""
    base = Path(base_dir or settings.BASE_DIR).resolve()
    pkg_dir = Path(directory) if directory is not None else base / noaa_study.STUDY_DIRECTORY
    with transaction.atomic():
        summary, _, _ = _evaluate_study_weather(
            directory=pkg_dir, base_dir=base, verify_source_rows=True,
            stations=noaa_study.STATIONS_13, include_slot_evidence=False,
        )
    return summary


def export_noaa_study_selection_summary(path, *, directory=None, base_dir=None):
    """Write the verified compact 13-station NOAA inspection summary cleanly with no overwrite."""
    summary = inspect_noaa_study_selection(directory=directory, base_dir=base_dir)
    data = (json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    destination = Path(path)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except OSError as error:
        raise WeatherSelectionError(f"Cannot create NOAA summary file (no overwrite): {destination}") from error
    return {"path": str(destination.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "summary": summary}


def _parse_noaa_study_approval(approval_path):
    try:
        raw = Path(approval_path).read_bytes()
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WeatherSelectionError("Cannot read a valid JSON study approval manifest.") from error
    required_top = {"schema_version", "noaa_weather"}
    allowed_top = required_top | {"eia_manifest_sha256", "cohorts"}
    _require(
        isinstance(manifest, dict) and required_top <= set(manifest) and set(manifest) <= allowed_top,
        "Approval manifest does not match the declared schema containing noaa_weather.",
    )
    _require(manifest["schema_version"] == STUDY_APPROVAL_MANIFEST_SCHEMA, "Unsupported approval manifest schema_version.")
    entry = manifest["noaa_weather"]
    required_keys = {
        "noaa_manifest_sha256", "policy_version", "evidence_sha256", "counts",
        "rejection_reasons", "reviewer", "reason", "approved_at_utc",
    }
    _require(isinstance(entry, dict) and set(entry) == required_keys, "NOAA approval entry fields do not match the required schema.")
    _require(
        isinstance(entry["noaa_manifest_sha256"], str) and _SHA256_RE.fullmatch(entry["noaa_manifest_sha256"]) is not None,
        "NOAA approval manifest noaa_manifest_sha256 must be a 64-character lowercase SHA-256.",
    )
    _require(entry["policy_version"] == POLICY, "Unsupported NOAA approval policy_version.")
    _require(
        isinstance(entry["evidence_sha256"], str) and _SHA256_RE.fullmatch(entry["evidence_sha256"]) is not None,
        "Invalid NOAA approval evidence_sha256.",
    )
    counts = entry["counts"]
    expected_count_keys = {"expected_station_hours", *STUDY_DISPOSITIONS}
    _require(
        isinstance(counts, dict) and set(counts) == expected_count_keys
        and all(type(v) is int and v >= 0 for v in counts.values()),
        "Invalid counts map in NOAA approval entry.",
    )
    reasons = entry["rejection_reasons"]
    _require(
        isinstance(reasons, dict)
        and all(isinstance(k, str) and type(v) is int and v > 0 for k, v in reasons.items()),
        "Invalid rejection_reasons map in NOAA approval entry.",
    )
    reviewer, reason, approved_at = entry["reviewer"], entry["reason"], entry["approved_at_utc"]
    _require(isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer) <= 120,
             "Supply a nonblank reviewer of at most 120 characters for NOAA weather approval.")
    _require(isinstance(reason, str) and bool(reason.strip()), "Supply a nonblank NOAA weather approval reason.")
    _require(isinstance(approved_at, str), "Supply a valid UTC ISO approved_at_utc timestamp for NOAA weather.")
    try:
        parsed_time = datetime.fromisoformat(approved_at)
    except ValueError as error:
        raise WeatherSelectionError("Invalid ISO approved_at_utc timestamp for NOAA weather.") from error
    _require(parsed_time.tzinfo is not None and parsed_time.utcoffset() is not None,
             "approved_at_utc must be timezone-aware for NOAA weather.")
    return entry


def _verify_study_decisions(decisions_qs, slots, *, reviewer, stored_reason, report_sha256, expected_time=None):
    rows = decisions_qs.values_list(
        "station_id", "interval_start_utc", "sequence", "outcome", "candidate_id",
        "reviewed_evidence", "evidence_sha256", "review_report_sha256", "reviewer", "reason", "decided_at",
    )
    seen = set()
    batch_time = expected_time
    for (
        station_id, interval_start, sequence, outcome, candidate_id,
        reviewed_ev, ev_sha, rpt_sha, row_reviewer, row_reason, decided_at,
    ) in rows.iterator(chunk_size=STUDY_BATCH_SIZE):
        utc_hr = interval_start.astimezone(UTC) if interval_start is not None else None
        key = (station_id, utc_hr)
        slot = slots.get(key)
        _require(slot is not None and key not in seen, "Unrelated or intervening study weather decision history.")
        seen.add(key)
        if batch_time is None:
            batch_time = decided_at
        try:
            actual_ev_sha = configuration_identity(reviewed_ev)[1]
        except (ValueError, TypeError):
            actual_ev_sha = None
        _require(
            sequence == 1
            and outcome == slot["proposed_outcome"]
            and candidate_id == slot["proposed_candidate_id"]
            and ev_sha == slot["evidence_sha256"]
            and rpt_sha == report_sha256
            and row_reviewer == reviewer
            and row_reason == stored_reason
            and valid_weather_evidence(reviewed_ev)
            and actual_ev_sha == slot["evidence_sha256"]
            and decided_at is not None and not is_naive(decided_at) and decided_at == batch_time,
            "Unrelated, stale, or intervening study weather decision history.",
        )
    if not seen and expected_time is None:
        return False
    _require(seen == slots.keys(), "Incomplete study weather decision history. The batch was not repaired.")
    return True


def _append_study_decisions(slots, *, reviewer, stored_reason, report_sha256, decided_at):
    for batch in batched(slots.values(), STUDY_BATCH_SIZE):
        WeatherSelectionDecision.objects.bulk_create([
            WeatherSelectionDecision(
                station_id=slot["station_id"],
                interval_start_utc=slot["interval_start_utc"],
                sequence=1,
                outcome=slot["proposed_outcome"],
                candidate_id=slot["proposed_candidate_id"],
                reviewed_evidence=slot["reviewed_evidence"],
                evidence_sha256=slot["evidence_sha256"],
                review_report_sha256=report_sha256,
                reviewer=reviewer,
                reason=stored_reason,
                decided_at=decided_at,
            )
            for slot in batch
        ])


def apply_noaa_study_selection_approval(approval_path, *, directory=None, base_dir=None):
    """Apply or verify idempotent replay of the compact frozen-snapshot NOAA approval entry."""
    entry = _parse_noaa_study_approval(approval_path)
    base = Path(base_dir or settings.BASE_DIR).resolve()
    pkg_dir = Path(directory) if directory is not None else base / noaa_study.STUDY_DIRECTORY

    with transaction.atomic():
        live, slots, meta = _evaluate_study_weather(
            directory=pkg_dir, base_dir=base, verify_source_rows=True,
            stations=noaa_study.STATIONS_13, include_slot_evidence=True,
        )
        _require(
            live["noaa_manifest_sha256"] == entry["noaa_manifest_sha256"],
            "Approval manifest noaa_manifest_sha256 disagrees with verified study package.",
        )
        _require(
            live["counts"]["blocked"] == 0,
            f"Study weather cohort has {live['counts']['blocked']} blocked slots; unattended selection halted.",
        )
        _require(
            entry["evidence_sha256"] == live["evidence_sha256"]
            and entry["counts"] == live["counts"]
            and entry["rejection_reasons"] == live["rejection_reasons"],
            "NOAA approval manifest does not match live verified evidence.",
        )
        _require(slots, "Study weather review has no expected station-hour slots.")

        station_pks = [meta["stations"][st.ghcnh_id].pk for st in noaa_study.STATIONS_13]
        decisions = WeatherSelectionDecision.objects.filter(
            station_id__in=station_pks,
            interval_start_utc__gte=WARMUP_START,
            interval_start_utc__lt=TARGET_END,
        ).order_by("pk")
        reviewer = entry["reviewer"]
        stored_reason = f"{entry['reason']}\nApproval Evidence SHA-256: {live['evidence_sha256']}"
        slot_count = len(slots)
        reused = _verify_study_decisions(
            decisions, slots, reviewer=reviewer, stored_reason=stored_reason, report_sha256=live["evidence_sha256"],
        )
        if not reused:
            decided_at = timezone.now()
            _append_study_decisions(
                slots, reviewer=reviewer, stored_reason=stored_reason,
                report_sha256=live["evidence_sha256"], decided_at=decided_at,
            )
            del slots
            after_live, after_slots, _ = _evaluate_study_weather(
                directory=pkg_dir, base_dir=base, verify_source_rows=False,
                stations=noaa_study.STATIONS_13, include_slot_evidence=True,
                retain_reviewed_evidence=False,
            )
            _require(
                after_live["evidence_sha256"] == live["evidence_sha256"]
                and after_live["counts"] == live["counts"]
                and after_live["rejection_reasons"] == live["rejection_reasons"],
                "Study weather evidence changed during application. The batch was rolled back.",
            )
            after_decisions = WeatherSelectionDecision.objects.filter(
                station_id__in=station_pks,
                interval_start_utc__gte=WARMUP_START,
                interval_start_utc__lt=TARGET_END,
            ).order_by("pk")
            _verify_study_decisions(
                after_decisions, after_slots, reviewer=reviewer, stored_reason=stored_reason,
                report_sha256=live["evidence_sha256"], expected_time=decided_at,
            )

    return {
        "noaa_manifest_sha256": live["noaa_manifest_sha256"],
        "evidence_sha256": live["evidence_sha256"],
        "reused": reused,
        "created_decisions": 0 if reused else slot_count,
        "verified_decisions": slot_count,
        "counts": live["counts"],
        "rejection_reasons": live["rejection_reasons"],
    }


def study_current_selection(*, station, interval_start_utc, directory=None, base_dir=None):
    """Return (candidate or None, status) for one study station-hour without writing."""
    _require(isinstance(interval_start_utc, datetime) and not is_naive(interval_start_utc), "Supply an aware UTC hour.")
    utc_hr = interval_start_utc.astimezone(UTC)
    _require(not (utc_hr.minute or utc_hr.second or utc_hr.microsecond), "Supply a whole UTC hour.")
    base = Path(base_dir or settings.BASE_DIR).resolve()
    pkg_dir = Path(directory) if directory is not None else base / noaa_study.STUDY_DIRECTORY
    with transaction.atomic():
        _, slots, _ = _evaluate_study_weather(
            directory=pkg_dir, base_dir=base, verify_source_rows=False,
            stations=noaa_study.STATIONS_13, include_slot_evidence=True,
        )
    slot = slots.get((station.pk, utc_hr))
    _require(slot is not None, "Station/hour is outside the study weather review window.")
    latest = (
        WeatherSelectionDecision.objects.filter(station=station, interval_start_utc=utc_hr)
        .select_related("candidate")
        .order_by("-sequence")
        .first()
    )
    if latest is None:
        return None, "no_decision"
    try:
        same_evidence = (
            latest.evidence_sha256 == slot["evidence_sha256"]
            and _same(latest.reviewed_evidence, slot["reviewed_evidence"])
        )
    except WeatherSelectionError:
        same_evidence = False
    if not same_evidence:
        return None, "stale_evidence"
    if latest.outcome != "selected":
        return None, latest.outcome
    if slot["blockers"] or latest.candidate_id != slot["proposed_candidate_id"]:
        return None, "invalid_selection"
    latest.full_clean()
    return latest.candidate, "selected"
