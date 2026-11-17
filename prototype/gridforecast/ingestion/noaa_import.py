"""Station-local NOAA loads and verified reuse, without weather selection (ADR-0033)."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import (
    CONTRACTS, END, SCOPE, START, NOAAInputError, json_bytes, read_package, require,
)
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import ImportRun, SourceArtifact, SourceRecord, SourceRetrieval, WeatherObservation, WeatherStation


PARSER_NAME = "noaa-ghcnh-station-slice"
PARSER_VERSION = "1"
DIAGNOSTICS = ("valid", "missing", "invalid_numeric", "unsupported_precision", "out_of_range")


def _save(instance, *, locator=""):
    try:
        instance.full_clean()
        instance.save()
    except Exception as error:
        if not locator:
            raise
        code = "validation_error" if isinstance(error, ValidationError) else "load_error"
        raise NOAAInputError(code, "Source-linked row failed validation/storage.", locator) from error
    return instance


def _artifact(identity, path=None, base_dir=None):
    found = SourceArtifact.objects.filter(sha256=identity["sha256"]).first()
    if found is None:
        storage = ""
        if path is not None:
            try:
                storage = Path(path).resolve().relative_to(Path(base_dir).resolve()).as_posix()
            except ValueError:
                pass
        return _save(SourceArtifact(**identity, storage_path=storage))
    require(found.byte_size == identity["byte_size"], "provenance_conflict", "Retained artifact size differs.")
    found.full_clean()
    return found


def _retrieval(artifact, metadata):
    fields = {"artifact": artifact, "source_url": metadata["source_url"],
              "retrieved_at": datetime.fromisoformat(metadata["completed_at_utc"])}
    evidence = {"acquisition": metadata}
    convention = "UTC observation points; acquisition times do not establish historical publication times"
    found = SourceRetrieval.objects.filter(**fields).first()
    if found is None:
        return _save(SourceRetrieval(**fields, product=metadata["product"],
                                     timestamp_convention=convention, evidence=evidence))
    require(found.product == metadata["product"] and found.timestamp_convention == convention
            and json_bytes(found.evidence) == json_bytes(evidence),
            "provenance_conflict", "Retained acquisition evidence differs.")
    found.full_clean()
    return found


def _provenance(package, base_dir):
    manifest = package.manifest
    parent = _artifact(manifest["parent"])
    extract = _artifact(manifest["extract"]["stored"], package.directory / f"{package.icao}.psv.gz", base_dir)
    original_mapping = _artifact(manifest["mapping"]["original"])
    _artifact(manifest["mapping"]["stored"], package.directory / f"{package.icao}.homr.json.gz", base_dir)
    _retrieval(parent, package.retrieval["parent"])
    _retrieval(original_mapping, package.retrieval["mapping"])
    return extract


def _load_or_verify(package, run, *, create):
    station = WeatherStation.objects.filter(ghcnh_id=package.station).first()
    if station is None:
        require(create, "reuse_corrupt", "Retained station is missing.")
        station = _save(WeatherStation(ghcnh_id=package.station))
    station.full_clean()
    source_ids = set()
    counts = {code: 0 for code in DIAGNOSTICS}
    diagnostic_locators = {code: [] for code in DIAGNOSTICS if code != "valid"}
    logical = Counter()
    temperature_evidence = defaultdict(set)
    represented = set()
    for row in package.rows:
        raw, locator = row["payload"], row["locator"]
        value, diagnostic = parse_temperature_tenths(raw["temperature"])
        counts[diagnostic] += 1
        if diagnostic != "valid":
            diagnostic_locators[diagnostic].append(locator)
        key = (row["instant"], raw["temperature_Report_Type"], raw["temperature_Source_Code"],
               raw["temperature_Source_Station_ID"])
        logical[key] += 1
        temperature_evidence[key].add(tuple(raw[k] for k in (
            "temperature", "temperature_Measurement_Code", "temperature_Quality_Code")))
        represented.add(row["instant"].replace(minute=0))
        if create:
            record = _save(SourceRecord(import_run=run, locator=locator, raw_payload=raw,
                                        original_locator=row["original_locator"]), locator=locator)
        else:
            record = SourceRecord.objects.filter(import_run=run, locator=locator).first()
            require(record is not None and json_bytes(record.raw_payload) == json_bytes(raw)
                    and json_bytes(record.original_locator) == json_bytes(row["original_locator"]),
                    "reuse_corrupt", "Retained raw record/locator differs.", locator)
            record.full_clean()
        source_ids.add(record.pk)
        fields = {"station_id": station.pk, "source_record_id": record.pk,
                  "observed_at_utc": row["instant"], "report_type": raw["temperature_Report_Type"],
                  "source_code": raw["temperature_Source_Code"],
                  "source_station_id": raw["temperature_Source_Station_ID"], "temperature_tenths_c": value}
        if create:
            _save(WeatherObservation(**fields), locator=locator)
        else:
            candidate = WeatherObservation.objects.filter(source_record=record).first()
            require(candidate is not None and all(getattr(candidate, k) == v for k, v in fields.items()),
                    "reuse_corrupt", "Retained candidate differs.", locator)
            candidate.full_clean()
    require(set(SourceRecord.objects.filter(import_run=run).values_list("pk", flat=True)) == source_ids
            and set(WeatherObservation.objects.filter(source_record__import_run=run)
                    .values_list("source_record_id", flat=True)) == source_ids,
            "reuse_corrupt", "Retained import membership differs.")
    expected_hours = {START + timedelta(hours=n) for n in range(int((END - START).total_seconds() / 3600))}
    summary = {"source_record_count": len(source_ids), "candidate_count": len(source_ids),
               "logical_key_count": len(logical), "duplicate_key_count": sum(n > 1 for n in logical.values()),
               "conflicting_key_count": sum(len(values) > 1 for values in temperature_evidence.values()),
               "numeric_counts": counts, "numeric_diagnostic_locators": diagnostic_locators,
               "expected_station_hours": len(expected_hours), "raw_represented_station_hours": len(represented),
               "missing_raw_station_hours": [h.isoformat().replace("+00:00", "Z") for h in sorted(expected_hours - represented)]}
    if not create:
        require(run.record_count == len(source_ids) and json_bytes(run.validation_summary) == json_bytes(summary),
                "reuse_corrupt", "Retained original summary differs.")
    return summary


def _station_run(package, base_dir):
    configuration = {"scope": SCOPE, "icao": package.icao, "station": package.station,
                     "record_manifest_sha256": package.manifest_sha256,
                     "parent_sha256": package.manifest["parent"]["sha256"],
                     "mapping_sha256": package.manifest["mapping"]["original"]["sha256"],
                     "contracts": CONTRACTS}
    _, digest = configuration_identity(configuration)
    with transaction.atomic():
        artifact = _provenance(package, base_dir)
        identity = {"artifact": artifact, "parser_name": PARSER_NAME, "parser_version": PARSER_VERSION,
                    "configuration_sha256": digest}
        run = ImportRun.objects.filter(**identity).first()
        if run is not None:
            require(json_bytes(run.configuration) == json_bytes(configuration),
                    "provenance_conflict", "Retained configuration contradicts its digest.")
            run.full_clean()
            require(run.status == ImportRun.Status.SUCCEEDED, "import_not_reusable",
                    f"Logical run {run.pk} is {run.status}; no implicit retry or repair.")
            summary = _load_or_verify(package, run, create=False)
            return {"icao": package.icao, "run_id": run.pk, "status": run.status, "reused": True, **summary}
        run = _save(ImportRun(**identity, configuration=configuration, started_at=timezone.now()))
    try:
        with transaction.atomic():
            summary = _load_or_verify(package, run, create=True)
            run.status, run.finished_at = ImportRun.Status.SUCCEEDED, timezone.now()
            run.record_count, run.validation_summary = summary["source_record_count"], summary
            _save(run)
            return {"icao": package.icao, "run_id": run.pk, "status": run.status, "reused": False, **summary}
    except Exception as error:
        code = error.code if isinstance(error, NOAAInputError) else (
            "validation_error" if isinstance(error, ValidationError) else "load_error")
        locator = error.locator if isinstance(error, NOAAInputError) else ""
        try:
            with transaction.atomic():
                run.refresh_from_db()
                run.status, run.finished_at, run.record_count = ImportRun.Status.FAILED, timezone.now(), 0
                run.validation_summary = {"status": "failed", "error_code": code,
                                          "error_locator": locator, "source_records_committed": 0}
                _save(run)
        except Exception as recording_error:
            raise NOAAInputError("failure_recording_unavailable", "Load rolled back; run may remain pending.") from recording_error
        raise NOAAInputError(code, f"Station run {run.pk} failed; load rolled back; inspect before recovery.", locator) from error


def import_slice(directory, *, base_dir):
    require(not transaction.get_connection().in_atomic_block, "outer_transaction",
            "Run outside an enclosing transaction so status survives rollback.")
    packages = read_package(directory)  # Every station is validated before any database write.
    results = []
    for package in packages:
        try:
            results.append(_station_run(package, base_dir))
        except NOAAInputError as error:
            error.completed, error.failed_station = results, package.icao
            raise
    return {"complete": True, "expected_authority_hours": 168, "expected_station_hours": 504, "stations": results}
