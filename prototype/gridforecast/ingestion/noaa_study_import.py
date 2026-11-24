"""Batched annual NOAA loads and verified replay, strictly non-selecting (ADR-0056)."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import batched
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import (
    NOAAInputError, PROJECTED_FIELDS_13, json_bytes, require,
)
from gridforecast.ingestion.noaa_study import (
    SCHEMA_VERSION, STUDY_CONTRACTS, STUDY_DIRECTORY, _scope, _year_bounds, read_noaa_study,
)
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    ImportRun, SourceArtifact, SourceRecord, SourceRetrieval, WeatherObservation, WeatherStation,
)
from gridforecast.models.provenance import _raw_tree_valid


PARSER_NAME = "noaa-ghcnh-study-2025"
PARSER_VERSION = "1"
DEVELOPMENT_PARSERS = ("noaa-ghcnh-station-slice",)
DATASET = "noaa-study-2025"
DIAGNOSTICS = ("valid", "missing", "invalid_numeric", "unsupported_precision", "out_of_range")
BATCH_SIZE = 2000
MAX_SAMPLE_MISSING_LOCATORS = 25


def _save(instance, *, locator=""):
    try:
        instance.full_clean()
        instance.save()
    except Exception as error:
        if not locator:
            raise
        code = "validation_error" if isinstance(error, ValidationError) else "load_error"
        raise NOAAInputError(code, "Source-linked study weather row failed validation/storage.", locator) from error
    return instance


def _reject_development_database():
    if ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists():
        raise NOAAInputError(
            "development_database",
            "Use the separate study database with --settings=config.study_settings.",
        )


def _configuration(source_data):
    st = source_data.station
    src = source_data.source
    entry = source_data.entry
    homr = source_data.homr_entry
    return {
        "schema_version": SCHEMA_VERSION,
        "scope": _scope(),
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
        "contracts": STUDY_CONTRACTS,
    }


def _artifact(identity_dict, path, base_dir, *, create):
    found = SourceArtifact.objects.filter(sha256=identity_dict["sha256"]).first()
    if found is None:
        require(create, "reuse_corrupt", "Retained study weather source artifact is absent.")
        storage = ""
        if path is not None and base_dir is not None:
            resolved = Path(path).resolve()
            if resolved.is_relative_to(base_dir):
                storage = resolved.relative_to(base_dir).as_posix()
        return _save(SourceArtifact(**identity_dict, storage_path=storage))
    require(found.byte_size == identity_dict["byte_size"],
            "provenance_conflict", "Retained study artifact byte size differs.")
    found.full_clean()
    return found


def _retrieval(artifact, *, source_url, retrieved_at, product, evidence, create):
    key = {"artifact": artifact, "source_url": source_url, "retrieved_at": retrieved_at}
    convention = "UTC observation points; acquisition times do not establish historical publication times"
    found = SourceRetrieval.objects.filter(**key).first()
    if found is None:
        require(create, "reuse_corrupt", "Retained study weather retrieval evidence is absent.")
        return _save(SourceRetrieval(
            **key, product=product, timestamp_convention=convention, evidence=evidence,
        ))
    require(found.product == product and found.timestamp_convention == convention
            and json_bytes(found.evidence) == json_bytes(evidence),
            "provenance_conflict", "Retained study weather retrieval evidence differs.")
    found.full_clean()
    return found


def _retain_provenance(source_data, directory, base_dir, *, create):
    src = source_data.source
    st = source_data.station
    entry = source_data.entry
    homr = source_data.homr_entry

    parent_art = _artifact(entry["parent"], None, base_dir, create=create)
    extract_art = _artifact(
        entry["artifacts"][src.extract_name]["stored"], directory / src.extract_name, base_dir, create=create,
    )
    _artifact(entry["artifacts"][src.locator_name]["stored"], directory / src.locator_name, base_dir, create=create)
    homr_orig_art = _artifact(homr["original"], None, base_dir, create=create)
    _artifact(homr["stored"], directory / st.homr_extract_name, base_dir, create=create)

    psv_acq = entry["acquisition"]
    _retrieval(
        parent_art,
        source_url=psv_acq["source_url"],
        retrieved_at=datetime.fromisoformat(psv_acq["retrieved_at_utc"]),
        product=f"NOAA GHCNh v1.1 {src.year} station-year PSV",
        evidence={k: psv_acq[k] for k in ("saved_metadata_sha256", "http_status", "http_headers")},
        create=create,
    )
    homr_acq = homr["acquisition"]
    _retrieval(
        homr_orig_art,
        source_url=homr_acq["source_url"],
        retrieved_at=datetime.fromisoformat(homr_acq["completed_at_utc"]),
        product=homr_acq["product"],
        evidence={"acquisition": homr_acq},
        create=create,
    )
    return extract_art


def _validate_observation_contract(raw, ghcnh_id, locator):
    require(isinstance(raw, dict) and set(raw) == set(PROJECTED_FIELDS_13)
            and all(isinstance(v, str) for v in raw.values())
            and raw["STATION"] == ghcnh_id,
            "validation_error", "NOAA study record does not satisfy the 13-field contract.", locator)
    require(len(raw["temperature_Report_Type"]) <= 64
            and len(raw["temperature_Source_Code"]) <= 64
            and len(raw["temperature_Source_Station_ID"]) <= 128,
            "validation_error", "NOAA report or source identity exceeds column limit.", locator)


def _expected_evidence(source_data, station_id):
    src = source_data.source
    start, end = _year_bounds(src.year)
    expected_hours = {start + timedelta(hours=h) for h in range(int((end - start).total_seconds() // 3600))}

    counts = {code: 0 for code in DIAGNOSTICS}
    non_missing_locators = {code: [] for code in ("invalid_numeric", "unsupported_precision", "out_of_range")}
    missing_sample = []
    logical = Counter()
    temperature_evidence = defaultdict(set)
    represented = set()
    rows_prepared = []

    for row in source_data.rows:
        raw = row.payload
        _validate_observation_contract(raw, src.ghcnh_id, row.locator)
        require(_raw_tree_valid(row.original_locator),
                "validation_error", "Original locator must have string or null leaves.", row.locator)
        value, diagnostic = parse_temperature_tenths(raw["temperature"])
        counts[diagnostic] += 1
        if diagnostic == "missing":
            if len(missing_sample) < MAX_SAMPLE_MISSING_LOCATORS:
                missing_sample.append(row.locator)
        elif diagnostic != "valid":
            non_missing_locators[diagnostic].append(row.locator)
        report_type = raw["temperature_Report_Type"]
        source_code = raw["temperature_Source_Code"]
        source_station_id = raw["temperature_Source_Station_ID"]
        key = (row.instant, report_type, source_code, source_station_id)
        logical[key] += 1
        temperature_evidence[key].add((
            raw["temperature"], raw["temperature_Measurement_Code"], raw["temperature_Quality_Code"],
        ))
        represented.add(row.instant.replace(minute=0))
        rows_prepared.append((
            row.locator, raw, row.original_locator,
            (station_id, row.instant, report_type, source_code, source_station_id, value),
        ))

    summary = {
        "source_record_count": len(rows_prepared),
        "candidate_count": len(rows_prepared),
        "logical_key_count": len(logical),
        "duplicate_key_count": sum(n > 1 for n in logical.values()),
        "conflicting_key_count": sum(len(vals) > 1 for vals in temperature_evidence.values()),
        "numeric_counts": counts,
        "non_missing_diagnostic_locators": non_missing_locators,
        "missing_sample_locators": missing_sample,
        "expected_station_hours": len(expected_hours),
        "raw_represented_station_hours": len(represented),
        "missing_raw_station_hour_count": len(expected_hours - represented),
    }
    return rows_prepared, summary


def _load_or_verify_run(source_data, run, *, create):
    st = source_data.station
    station = WeatherStation.objects.filter(ghcnh_id=st.ghcnh_id).first()
    if station is None:
        require(create, "reuse_corrupt", "Retained study weather station is absent.", st.ghcnh_id)
        station = _save(WeatherStation(ghcnh_id=st.ghcnh_id))
    station.full_clean()

    rows_prepared, summary = _expected_evidence(source_data, station.pk)
    if create:
        use_returning = connection.features.can_return_rows_from_bulk_insert
        record_ids = {}
        for batch in batched(rows_prepared, BATCH_SIZE):
            created = SourceRecord.objects.bulk_create([
                SourceRecord(
                    import_run=run,
                    locator=locator,
                    raw_payload=raw,
                    original_locator=orig,
                )
                for locator, raw, orig, _ in batch
            ])
            if use_returning:
                for obj in created:
                    if obj.pk is None:
                        use_returning = False
                        break
                    record_ids[obj.locator] = obj.pk
        if not use_returning or len(record_ids) != len(rows_prepared):
            record_ids = dict(SourceRecord.objects.filter(import_run=run).values_list("locator", "pk").iterator())
        require(len(record_ids) == len(rows_prepared), "load_error", "SourceRecord count mismatch after bulk create.")
        for batch in batched(rows_prepared, BATCH_SIZE):
            WeatherObservation.objects.bulk_create([
                WeatherObservation(
                    station_id=obs[0],
                    source_record_id=record_ids[locator],
                    observed_at_utc=obs[1],
                    report_type=obs[2],
                    source_code=obs[3],
                    source_station_id=obs[4],
                    temperature_tenths_c=obs[5],
                )
                for locator, _, _, obs in batch
            ])
        run.status = ImportRun.Status.SUCCEEDED
        run.finished_at = timezone.now()
        run.record_count = summary["source_record_count"]
        run.validation_summary = summary
        _save(run)
        return summary

    retained_records = {}
    record_pks_by_locator = {}
    for pk, locator, raw_payload, orig_locator in SourceRecord.objects.filter(import_run=run).values_list(
        "pk", "locator", "raw_payload", "original_locator",
    ).iterator(chunk_size=BATCH_SIZE):
        retained_records[locator] = (raw_payload, orig_locator)
        record_pks_by_locator[pk] = locator

    require(len(retained_records) == len(rows_prepared),
            "reuse_corrupt", "Retained study weather record count differs.", source_data.source.parent_name)

    retained_obs = {}
    for sr_id, st_id, obs_at, rtype, scode, sstn, temp in WeatherObservation.objects.filter(
        source_record__import_run=run,
    ).values_list(
        "source_record_id", "station_id", "observed_at_utc",
        "report_type", "source_code", "source_station_id", "temperature_tenths_c",
    ).iterator(chunk_size=BATCH_SIZE):
        retained_obs[sr_id] = (st_id, obs_at, rtype, scode, sstn, temp)

    require(len(retained_obs) == len(rows_prepared) and set(retained_obs) == set(record_pks_by_locator),
            "reuse_corrupt", "Retained study weather observation membership differs.", source_data.source.parent_name)

    obs_by_locator = {record_pks_by_locator[sr_id]: obs for sr_id, obs in retained_obs.items()}
    for locator, raw, orig, expected_obs in rows_prepared:
        rec = retained_records.get(locator)
        require(rec is not None and rec == (raw, orig),
                "reuse_corrupt", "Retained study weather raw record or locator differs.", locator)
        obs = obs_by_locator.get(locator)
        require(obs == expected_obs,
                "reuse_corrupt", "Retained study weather observation disagrees with source evidence.", locator)

    require(run.record_count == summary["source_record_count"]
            and json_bytes(run.validation_summary) == json_bytes(summary),
            "reuse_corrupt", "Retained study weather import summary differs.", source_data.source.parent_name)
    return summary


def _find_runs(sources, directory):
    planned = []
    for source_data in sources:
        src = source_data.source
        configuration = _configuration(source_data)
        _, digest = configuration_identity(configuration)
        identity = {"parser_name": PARSER_NAME, "parser_version": PARSER_VERSION, "configuration_sha256": digest}
        extract_sha256 = source_data.entry["artifacts"][src.extract_name]["stored"]["sha256"]
        run = ImportRun.objects.filter(artifact__sha256=extract_sha256, **identity).first()
        if run is not None:
            require(json_bytes(run.configuration) == json_bytes(configuration),
                    "provenance_conflict", "Retained configuration disagrees with its digest.", src.parent_name)
            run.full_clean()
            require(run.status == ImportRun.Status.SUCCEEDED,
                    "import_not_reusable", f"Logical run {run.pk} is {run.status}; inspect before recovery.", src.parent_name)
        planned.append((identity, configuration, run))
    return planned


def _failure(runs, error):
    code = error.code if isinstance(error, NOAAInputError) else (
        "validation_error" if isinstance(error, ValidationError) else "load_error"
    )
    locator = error.locator if isinstance(error, NOAAInputError) else ""
    try:
        with transaction.atomic():
            for run in runs:
                run.refresh_from_db()
                run.status = ImportRun.Status.FAILED
                run.finished_at = timezone.now()
                run.record_count = 0
                run.validation_summary = {
                    "status": "failed",
                    "error_code": code,
                    "error_locator": locator,
                    "source_records_committed": 0,
                }
                _save(run)
    except Exception as recording_error:
        raise NOAAInputError(
            "failure_recording_unavailable",
            "Study weather load rolled back; retained runs may remain pending.",
        ) from recording_error
    raise NOAAInputError(code, "Study weather load rolled back; inspect the failed runs before recovery.", locator) from error


def _build_report(package, sources, summaries, runs, *, reused):
    by_period = {"warmup": {"rows": 0, "valid": 0, "missing": 0, "other_diagnostics": 0},
                 "target": {"rows": 0, "valid": 0, "missing": 0, "other_diagnostics": 0}}
    stations_out = []
    for source_data, run, summary in zip(sources, runs, summaries, strict=True):
        st = source_data.station
        src = source_data.source
        period = "warmup" if src.year == 2024 else "target"
        nc = summary["numeric_counts"]
        by_period[period]["rows"] += summary["source_record_count"]
        by_period[period]["valid"] += nc["valid"]
        by_period[period]["missing"] += nc["missing"]
        by_period[period]["other_diagnostics"] += (
            nc["invalid_numeric"] + nc["unsupported_precision"] + nc["out_of_range"]
        )
        stations_out.append({
            "icao": st.icao,
            "station": st.ghcnh_id,
            "authority": st.authority,
            "role": st.role,
            "year": src.year,
            "run_id": run.pk,
            "status": run.status,
            "reused": reused,
            "source_record_count": summary["source_record_count"],
            "numeric_counts": nc,
            "duplicate_key_count": summary["duplicate_key_count"],
            "conflicting_key_count": summary["conflicting_key_count"],
            "expected_station_hours": summary["expected_station_hours"],
            "raw_represented_station_hours": summary["raw_represented_station_hours"],
            "missing_raw_station_hour_count": summary["missing_raw_station_hour_count"],
        })
    return {
        "dataset": DATASET,
        "status": "succeeded",
        "complete": True,
        "reused": reused,
        "manifest_sha256": package["manifest_sha256"],
        "station_runs": len(runs),
        "total_rows": package["total_rows"],
        "by_period": by_period,
        "runs": stations_out,
    }


def import_noaa_study(directory, *, base_dir):
    """Import or verify replay of the full-study 13-station NOAA cohort without selecting weather."""
    require(not transaction.get_connection().in_atomic_block,
            "outer_transaction", "Run outside an enclosing transaction so failed run status survives rollback.")
    directory = Path(directory)
    base_dir = Path(base_dir).resolve()
    package, sources = read_noaa_study(directory)

    with transaction.atomic():
        _reject_development_database()
        planned = _find_runs(sources, directory)
        existing = sum(run is not None for _, _, run in planned)
        require(existing in (0, len(sources)),
                "incomplete_cohort", "Only some study weather import runs exist; inspect before recovery.")
        create = existing == 0
        if create:
            require(not ImportRun.objects.filter(parser_name=PARSER_NAME, status=ImportRun.Status.PENDING).exists(),
                    "import_not_reusable", "A study NOAA import run is pending; inspect before starting another.")
            runs = []
            for source_data, (identity, configuration, _) in zip(sources, planned, strict=True):
                artifact = _retain_provenance(source_data, directory, base_dir, create=True)
                runs.append(_save(ImportRun(
                    artifact=artifact, **identity, configuration=configuration, started_at=timezone.now(),
                )))
        else:
            runs = [run for _, _, run in planned]
            for source_data in sources:
                _retain_provenance(source_data, directory, base_dir, create=False)
            summaries = [_load_or_verify_run(source_data, run, create=False)
                         for source_data, run in zip(sources, runs, strict=True)]

    if create:
        try:
            with transaction.atomic():
                _reject_development_database()
                summaries = [_load_or_verify_run(source_data, run, create=True)
                             for source_data, run in zip(sources, runs, strict=True)]
        except Exception as error:
            _failure(runs, error)

    return _build_report(package, sources, summaries, runs, reused=not create)


def verify_noaa_study_import(package, sources, *, directory, base_dir):
    """Verify the previously loaded 26-run study NOAA cohort without writing."""
    directory = Path(directory)
    base_dir = Path(base_dir).resolve()
    _reject_development_database()
    planned = _find_runs(sources, directory)
    runs = [run for _, _, run in planned]
    require(bool(runs) and all(run is not None for run in runs),
            "study_import_required", "Import the full-study NOAA package first.")
    for source_data in sources:
        _retain_provenance(source_data, directory, base_dir, create=False)
    summaries = [_load_or_verify_run(source_data, run, create=False)
                 for source_data, run in zip(sources, runs, strict=True)]
    return runs, summaries, _build_report(package, sources, summaries, runs, reused=True)


def import_default_noaa_study(*, base_dir):
    return import_noaa_study(Path(base_dir) / STUDY_DIRECTORY, base_dir=base_dir)
