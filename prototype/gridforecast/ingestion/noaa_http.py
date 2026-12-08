"""Official NOAA NCEI GHCNh/HOMR HTTPS fetch-to-cache, verification, and offline import (ADR-0063)."""

from collections import Counter, defaultdict
import csv
from datetime import UTC, datetime, timedelta
import hashlib
import io
from itertools import batched, zip_longest
from pathlib import Path
import time

from django.db import transaction
from django.utils import timezone

from gridforecast.models import (
    ImportRun,
    PreparationState,
    SourceArtifact,
    SourceRecord,
    SourceRetrieval,
    WeatherObservation,
    WeatherStation,
)
from gridforecast.models.provenance import _raw_tree_valid

from .eia_api import parse_utc_hour_bound
from .eia_study_demand import DEVELOPMENT_PARSERS
from .http_client import HTTPClientError, NOAA_ALLOWED_HOSTS, fetch_https, validate_https_url
from .identity import configuration_identity
from .noaa_psv import (
    LOCATOR,
    NOAAInputError,
    PROJECTED_FIELDS_13,
    TOTAL_BYTES,
    check_identity,
    compressed,
    decoded,
    identity,
    json_bytes,
    keys,
    mapping_identity,
    parse_json,
    psv_records,
    read_file,
    require,
)
from .noaa_study import LOCATOR_HEADER, STATIONS_13, STUDY_CONTRACTS
from .temperature import parse_temperature_tenths


BUNDLE_SCHEMA_VERSION = "gridforecast-noaa-http-bundle-v1"
MANIFEST_NAME = "manifest.json"
PARSER_NAME = "noaa-ghcnh-http-v1"
PARSER_VERSION = "1"
TIMESTAMP_CONVENTION = "UTC observation points; acquisition times do not establish historical publication times"
STATIONS_BY_ICAO = {station.icao: station for station in STATIONS_13}
HOMR_URL_TEMPLATE = "https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:{icao}"
PSV_URL_TEMPLATE = (
    "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/"
    "hourly/access/by-year/{year}/psv/GHCNh_{ghcnh_id}_{year}.psv"
)
DIAGNOSTICS = ("valid", "missing", "invalid_numeric", "unsupported_precision", "out_of_range")
BATCH_SIZE = 2000


def _normalize_stations(stations):
    if stations is None:
        return tuple(station.icao for station in STATIONS_13)
    items = tuple(stations)
    invalid = [code for code in items if code not in STATIONS_BY_ICAO]
    require(bool(items) and not invalid, "invalid_station", f"Unsupported NOAA ICAO stations: {invalid or items}")
    return tuple(station.icao for station in STATIONS_13 if station.icao in items)


def _years_for_window(start_dt, end_dt):
    last_instant = end_dt - timedelta(microseconds=1)
    return tuple(range(start_dt.year, last_instant.year + 1))


def _window_bounds(start_utc, end_utc):
    try:
        start_dt = parse_utc_hour_bound(start_utc) if isinstance(start_utc, str) else start_utc.astimezone(UTC)
        end_dt = parse_utc_hour_bound(end_utc) if isinstance(end_utc, str) else end_utc.astimezone(UTC)
    except Exception as error:
        raise NOAAInputError("invalid_window", str(error)) from error
    require(start_dt < end_dt, "invalid_window", "start_utc must precede end_utc.")
    return start_dt, end_dt


def _acquisition_dict(resp, product):
    return {
        "source_url": resp.source_url,
        "final_url": resp.final_url,
        "requested_at_utc": resp.requested_at_utc.isoformat(),
        "completed_at_utc": resp.completed_at_utc.isoformat(),
        "http_status": resp.http_status,
        "http_headers": resp.http_headers,
        "product": product,
    }


def fetch_noaa_http_bundle(
    *,
    start_utc,
    end_utc,
    stations=None,
    output_dir,
    session=None,
    sleep_fn=time.sleep,
):
    """Fetch official NOAA NCEI HOMR and GHCNh v1.1 PSV inputs for a UTC window."""
    start_dt, end_dt = _window_bounds(start_utc, end_utc)
    selected_icaos = _normalize_stations(stations)
    years = _years_for_window(start_dt, end_dt)

    out_path = Path(output_dir)
    require(not out_path.exists(), "output_exists", f"Output directory already exists: {out_path}")
    out_path.mkdir(parents=True, exist_ok=False)

    total_stored_bytes = 0
    station_entries = {}
    psv_entries = {}

    for icao in selected_icaos:
        station = STATIONS_BY_ICAO[icao]
        homr_url = HOMR_URL_TEMPLATE.format(icao=icao)
        try:
            homr_resp = fetch_https(
                homr_url,
                allowed_hosts=NOAA_ALLOWED_HOSTS,
                allow_redirects=True,
                session=session,
                sleep_fn=sleep_fn,
            )
        except HTTPClientError as error:
            raise NOAAInputError(error.code, str(error), icao) from error

        ncdc_id = mapping_identity(homr_resp.body, station.icao, station.ghcnh_id)
        homr_gz = compressed(homr_resp.body)
        total_stored_bytes += len(homr_gz)
        require(total_stored_bytes <= TOTAL_BYTES, "size_limit", "NOAA HTTP bundle exceeded 256 MiB limit.")

        homr_filename = station.homr_extract_name
        with (out_path / homr_filename).open("xb") as handle:
            handle.write(homr_gz)

        station_entries[icao] = {
            "icao": station.icao,
            "ghcnh_id": station.ghcnh_id,
            "authority": station.authority,
            "role": station.role,
            "ncdc_station_id": ncdc_id,
            "filename": homr_filename,
            "original": {"sha256": homr_resp.sha256, "byte_size": homr_resp.byte_size},
            "stored": identity(homr_gz),
            "acquisition": _acquisition_dict(homr_resp, "NOAA HOMR station identity response"),
        }

        for year in years:
            psv_url = PSV_URL_TEMPLATE.format(year=year, ghcnh_id=station.ghcnh_id)
            try:
                psv_resp = fetch_https(
                    psv_url,
                    allowed_hosts=NOAA_ALLOWED_HOSTS,
                    allow_redirects=True,
                    session=session,
                    sleep_fn=sleep_fn,
                )
            except HTTPClientError as error:
                raise NOAAInputError(error.code, str(error), f"{icao}:{year}") from error

            extract_chunks = []
            locator_rows = []
            extract_row_ordinal = 0
            in_window_count = 0

            for rec in psv_records(psv_resp.body, station.ghcnh_id, expected_year=year):
                if "header" in rec:
                    extract_chunks.append(rec["raw"])
                    continue
                if start_dt <= rec["instant"] < end_dt:
                    extract_row_ordinal += 1
                    in_window_count += 1
                    extract_chunks.append(rec["raw"])
                    locator_rows.append([extract_row_ordinal, rec["ordinal"], rec["first"], rec["last"]])

            extract_raw = b"".join(extract_chunks)
            extract_gz = compressed(extract_raw)
            loc_buf = io.StringIO()
            writer = csv.writer(loc_buf, lineterminator="\n")
            writer.writerow(LOCATOR_HEADER)
            writer.writerows(locator_rows)
            loc_raw = loc_buf.getvalue().encode("ascii")
            loc_gz = compressed(loc_raw)

            total_stored_bytes += len(extract_gz) + len(loc_gz)
            require(total_stored_bytes <= TOTAL_BYTES, "size_limit", "NOAA HTTP bundle exceeded 256 MiB limit.")

            extract_name = f"{icao}_{year}.psv.gz"
            locator_name = f"{icao}_{year}.locators.csv.gz"
            with (out_path / extract_name).open("xb") as handle:
                handle.write(extract_gz)
            with (out_path / locator_name).open("xb") as handle:
                handle.write(loc_gz)

            psv_entries[f"{icao}_{year}"] = {
                "icao": icao,
                "ghcnh_id": station.ghcnh_id,
                "year": year,
                "row_count": in_window_count,
                "parent": {"sha256": psv_resp.sha256, "byte_size": psv_resp.byte_size},
                "acquisition": _acquisition_dict(psv_resp, f"NOAA GHCNh v1.1 {year} station-year PSV"),
                "artifacts": {
                    extract_name: {"raw": identity(extract_raw), "stored": identity(extract_gz)},
                    locator_name: {"raw": identity(loc_raw), "stored": identity(loc_gz)},
                },
            }

    manifest = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "window": {
            "start_utc": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_utc": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "years": list(years),
        "stations": station_entries,
        "psvs": psv_entries,
        "contracts": STUDY_CONTRACTS,
    }
    manifest_bytes = json_bytes(manifest)
    with (out_path / MANIFEST_NAME).open("xb") as handle:
        handle.write(manifest_bytes)

    return {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "output_dir": str(out_path),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "window": manifest["window"],
        "station_count": len(station_entries),
        "psv_count": len(psv_entries),
        "total_in_window_rows": sum(item["row_count"] for item in psv_entries.values()),
    }


def _check_acquisition(acq, expected_product):
    keys(
        acq,
        (
            "source_url",
            "final_url",
            "requested_at_utc",
            "completed_at_utc",
            "http_status",
            "http_headers",
            "product",
        ),
    )
    require(type(acq["http_status"]) is int and acq["http_status"] == 200, "acquisition_invalid", "Require HTTP 200.")
    require(acq["product"] == expected_product, "acquisition_invalid", "Unexpected NOAA acquisition product.")
    for url_key in ("source_url", "final_url"):
        try:
            validate_https_url(acq[url_key], allowed_hosts=NOAA_ALLOWED_HOSTS)
        except HTTPClientError as error:
            raise NOAAInputError("acquisition_invalid", str(error)) from error


def verify_noaa_http_bundle(bundle_dir):
    """Verify an offline NOAA NCEI HTTP bundle directory against its manifest and PSV contracts."""
    directory = Path(bundle_dir)
    require(directory.is_dir(), "input_unavailable", f"NOAA HTTP bundle directory does not exist: {directory}")
    manifest_bytes = read_file(directory, MANIFEST_NAME)
    manifest = parse_json(manifest_bytes)
    keys(manifest, ("schema_version", "window", "years", "stations", "psvs", "contracts"))
    require(manifest["schema_version"] == BUNDLE_SCHEMA_VERSION, "schema_invalid", "Unsupported NOAA HTTP manifest schema.")
    require(manifest["contracts"] == STUDY_CONTRACTS, "schema_invalid", "NOAA HTTP manifest contracts disagree.")

    window = manifest["window"]
    require(isinstance(window, dict) and set(window) == {"start_utc", "end_utc"}, "schema_invalid", "Invalid window.")
    start_dt, end_dt = _window_bounds(window["start_utc"], window["end_utc"])
    years = _years_for_window(start_dt, end_dt)
    require(manifest["years"] == list(years), "schema_invalid", "Manifest years disagree with window.")

    stations = manifest["stations"]
    psvs = manifest["psvs"]
    require(isinstance(stations, dict) and bool(stations), "schema_invalid", "Manifest missing stations.")
    require(isinstance(psvs, dict) and bool(psvs), "schema_invalid", "Manifest missing psvs.")

    verified_stations = {}
    for icao, entry in stations.items():
        require(icao in STATIONS_BY_ICAO and isinstance(entry, dict), "schema_invalid", f"Unknown station {icao!r}.")
        station = STATIONS_BY_ICAO[icao]
        keys(
            entry,
            ("icao", "ghcnh_id", "authority", "role", "ncdc_station_id", "filename", "original", "stored", "acquisition"),
        )
        require(
            entry["icao"] == station.icao
            and entry["ghcnh_id"] == station.ghcnh_id
            and entry["authority"] == station.authority
            and entry["role"] == station.role
            and entry["filename"] == station.homr_extract_name,
            "schema_invalid",
            f"Station metadata mismatch for {icao}.",
        )
        check_identity(entry["original"])
        check_identity(entry["stored"])
        _check_acquisition(entry["acquisition"], "NOAA HOMR station identity response")

        homr_gz = read_file(directory, entry["filename"])
        require(identity(homr_gz) == entry["stored"], "hash_mismatch", f"HOMR gzip digest mismatch for {icao}.")
        homr_raw = decoded(homr_gz, entry["original"])
        ncdc_id = mapping_identity(homr_raw, station.icao, station.ghcnh_id)
        require(ncdc_id == entry["ncdc_station_id"], "mapping_invalid", f"HOMR NCDC ID mismatch for {icao}.")
        verified_stations[icao] = entry

    verified_psvs = []
    for key_name, entry in sorted(psvs.items()):
        require(isinstance(entry, dict), "schema_invalid", f"Invalid PSV entry {key_name!r}.")
        keys(entry, ("icao", "ghcnh_id", "year", "row_count", "parent", "acquisition", "artifacts"))
        icao = entry["icao"]
        year = entry["year"]
        require(icao in verified_stations and year in years, "schema_invalid", f"Unexpected PSV key {key_name!r}.")
        station = STATIONS_BY_ICAO[icao]
        require(entry["ghcnh_id"] == station.ghcnh_id, "schema_invalid", f"PSV ghcnh_id mismatch for {key_name}.")
        check_identity(entry["parent"])
        _check_acquisition(entry["acquisition"], f"NOAA GHCNh v1.1 {year} station-year PSV")

        extract_name = f"{icao}_{year}.psv.gz"
        locator_name = f"{icao}_{year}.locators.csv.gz"
        artifacts = entry["artifacts"]
        require(isinstance(artifacts, dict) and set(artifacts) == {extract_name, locator_name}, "schema_invalid", "Artifact keys mismatch.")

        extract_gz = read_file(directory, extract_name)
        require(identity(extract_gz) == artifacts[extract_name]["stored"], "hash_mismatch", f"Extract gzip mismatch {extract_name}.")
        extract_raw = decoded(extract_gz, artifacts[extract_name]["raw"])

        loc_gz = read_file(directory, locator_name)
        require(identity(loc_gz) == artifacts[locator_name]["stored"], "hash_mismatch", f"Locator gzip mismatch {locator_name}.")
        loc_raw = decoded(loc_gz, artifacts[locator_name]["raw"])

        loc_reader = csv.reader(io.StringIO(loc_raw.decode("ascii"), newline=""))
        loc_header = next(loc_reader, None)
        require(tuple(loc_header or ()) == LOCATOR_HEADER, "locator_invalid", f"Locator header mismatch for {locator_name}.")

        psv_iter = psv_records(extract_raw, station.ghcnh_id, expected_year=year)
        header_rec = next(psv_iter, None)
        require(header_rec is not None and "header" in header_rec, "psv_header", f"Missing header in {extract_name}.")

        rows = []
        for idx, (psv_rec, loc_fields) in enumerate(zip_longest(psv_iter, loc_reader), start=1):
            require(psv_rec is not None and loc_fields is not None, "locator_invalid", f"Locator count mismatch in {key_name}.")
            require(len(loc_fields) == 4 and all(cell.isdigit() for cell in loc_fields), "locator_invalid", f"Bad locator row in {key_name}.")
            require(int(loc_fields[0]) == idx, "locator_invalid", f"Non-sequential extract_record in {locator_name}.")
            instant = psv_rec["instant"]
            require(start_dt <= instant < end_dt, "out_of_window", f"PSV row outside window in {extract_name}.")
            projected = {field: psv_rec["payload"][field] for field in PROJECTED_FIELDS_13}
            locator = f"{LOCATOR}:{station.ghcnh_id}:{year}:extract-record:{idx}"
            original_locator = {
                "parent_sha256": entry["parent"]["sha256"],
                "extract_record": loc_fields[0],
                "parent_record": loc_fields[1],
                "physical_start": loc_fields[2],
                "physical_end": loc_fields[3],
                "raw_sha256": hashlib.sha256(psv_rec["raw"]).hexdigest(),
            }
            rows.append((locator, instant, projected, original_locator))

        require(len(rows) == entry["row_count"], "schema_invalid", f"Row count mismatch for {key_name}.")
        verified_psvs.append((station, verified_stations[icao], entry, extract_name, locator_name, rows))

    return {
        "directory": directory,
        "manifest": manifest,
        "manifest_identity": identity(manifest_bytes),
        "start_utc": start_dt,
        "end_utc": end_dt,
        "psvs": verified_psvs,
    }


def _save(instance):
    instance.full_clean()
    instance.save()
    return instance


def _reject_incompatible_database():
    if ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists():
        raise NOAAInputError(
            "development_database",
            "Refusing NOAA HTTP import into a legacy development-slice database.",
        )
    if PreparationState.objects.exists():
        raise NOAAInputError(
            "prepared_study_database",
            "Refusing NOAA HTTP import into a prepared review_demo study database; use a separate database.",
        )


def _artifact(identity_dict, path, base_dir, *, create):
    found = SourceArtifact.objects.filter(sha256=identity_dict["sha256"]).first()
    if found is None:
        require(create, "reuse_corrupt", "Retained NOAA HTTP source artifact is absent.")
        storage = ""
        if path is not None and base_dir is not None:
            resolved = Path(path).resolve()
            base_resolved = Path(base_dir).resolve()
            if resolved.is_relative_to(base_resolved):
                storage = resolved.relative_to(base_resolved).as_posix()
        return _save(SourceArtifact(**identity_dict, storage_path=storage))
    require(found.byte_size == identity_dict["byte_size"], "provenance_conflict", "Retained artifact byte_size differs.")
    found.full_clean()
    return found


def _retrieval(artifact, *, source_url, retrieved_at, product, evidence, create):
    key = {"artifact": artifact, "source_url": source_url, "retrieved_at": retrieved_at}
    found = SourceRetrieval.objects.filter(**key).first()
    if found is None:
        require(create, "reuse_corrupt", "Retained NOAA HTTP source retrieval is absent.")
        return _save(
            SourceRetrieval(
                **key,
                product=product,
                timestamp_convention=TIMESTAMP_CONVENTION,
                evidence=evidence,
            )
        )
    require(
        found.product == product
        and found.timestamp_convention == TIMESTAMP_CONVENTION
        and json_bytes(found.evidence) == json_bytes(evidence),
        "provenance_conflict",
        "Retained NOAA HTTP retrieval evidence disagrees.",
    )
    found.full_clean()
    return found


def import_noaa_http_bundle(bundle_dir, *, base_dir=None):
    """Verify and deterministically import an offline NOAA NCEI HTTP bundle without selecting."""
    bundle = verify_noaa_http_bundle(bundle_dir)
    directory = bundle["directory"]
    window = bundle["manifest"]["window"]

    results = []
    with transaction.atomic():
        _reject_incompatible_database()
        for station, homr_entry, psv_entry, extract_name, locator_name, rows in bundle["psvs"]:
            config = {
                "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
                "window": window,
                "authority": station.authority,
                "role": station.role,
                "icao": station.icao,
                "station": station.ghcnh_id,
                "ncdc_station_id": homr_entry["ncdc_station_id"],
                "year": psv_entry["year"],
                "parent_sha256": psv_entry["parent"]["sha256"],
                "locator_sha256": psv_entry["artifacts"][locator_name]["stored"]["sha256"],
                "homr_sha256": homr_entry["original"]["sha256"],
                "homr_stored_sha256": homr_entry["stored"]["sha256"],
                "contracts": STUDY_CONTRACTS,
            }
            _, config_sha = configuration_identity(config)
            extract_stored_id = psv_entry["artifacts"][extract_name]["stored"]
            existing_run = ImportRun.objects.filter(
                artifact__sha256=extract_stored_id["sha256"],
                parser_name=PARSER_NAME,
                parser_version=PARSER_VERSION,
                configuration_sha256=config_sha,
            ).first()
            create = existing_run is None

            parent_art = _artifact(psv_entry["parent"], None, base_dir, create=create)
            extract_art = _artifact(extract_stored_id, directory / extract_name, base_dir, create=create)
            _artifact(psv_entry["artifacts"][locator_name]["stored"], directory / locator_name, base_dir, create=create)
            homr_orig_art = _artifact(homr_entry["original"], None, base_dir, create=create)
            _artifact(homr_entry["stored"], directory / station.homr_extract_name, base_dir, create=create)

            psv_acq = psv_entry["acquisition"]
            _retrieval(
                parent_art,
                source_url=psv_acq["source_url"],
                retrieved_at=datetime.fromisoformat(psv_acq["completed_at_utc"]),
                product=psv_acq["product"],
                evidence={
                    "final_url": psv_acq["final_url"],
                    "requested_at_utc": psv_acq["requested_at_utc"],
                    "http_status": psv_acq["http_status"],
                    "http_headers": psv_acq["http_headers"],
                },
                create=create,
            )
            homr_acq = homr_entry["acquisition"]
            _retrieval(
                homr_orig_art,
                source_url=homr_acq["source_url"],
                retrieved_at=datetime.fromisoformat(homr_acq["completed_at_utc"]),
                product=homr_acq["product"],
                evidence={
                    "final_url": homr_acq["final_url"],
                    "requested_at_utc": homr_acq["requested_at_utc"],
                    "http_status": homr_acq["http_status"],
                    "http_headers": homr_acq["http_headers"],
                },
                create=create,
            )

            ws = WeatherStation.objects.filter(ghcnh_id=station.ghcnh_id).first()
            if ws is None:
                require(create, "reuse_corrupt", "Retained WeatherStation is absent.", station.ghcnh_id)
                ws = _save(WeatherStation(ghcnh_id=station.ghcnh_id))
            ws.full_clean()

            if existing_run is not None:
                require(
                    existing_run.status == ImportRun.Status.SUCCEEDED,
                    "incomplete_import",
                    f"Existing {PARSER_NAME} ImportRun is {existing_run.status}.",
                )
                existing_run.full_clean()
                summary = dict(existing_run.validation_summary)
                actual_records = SourceRecord.objects.filter(import_run=existing_run).count()
                actual_obs = WeatherObservation.objects.filter(source_record__import_run=existing_run).count()
                require(
                    actual_records == existing_run.record_count
                    and actual_records == summary.get("source_record_count")
                    and actual_obs == summary.get("candidate_count"),
                    "reuse_corrupt",
                    f"Retained {PARSER_NAME} counts disagree for {station.icao} {psv_entry['year']}.",
                )
                results.append(dict(summary, reused=True))
                continue

            run = _save(
                ImportRun(
                    artifact=extract_art,
                    parser_name=PARSER_NAME,
                    parser_version=PARSER_VERSION,
                    configuration=config,
                    configuration_sha256=config_sha,
                    status=ImportRun.Status.PENDING,
                    started_at=timezone.now(),
                    record_count=0,
                    validation_summary={},
                )
            )

            counts = {code: 0 for code in DIAGNOSTICS}
            logical = Counter()
            temps = defaultdict(set)
            prepared = []
            for locator, instant, projected, original_locator in rows:
                require(
                    _raw_tree_valid(projected) and _raw_tree_valid(original_locator),
                    "validation_error",
                    "NOAA HTTP record or locator failed string/null leaf contract.",
                    locator,
                )
                require(
                    len(projected["temperature_Report_Type"]) <= 64
                    and len(projected["temperature_Source_Code"]) <= 64
                    and len(projected["temperature_Source_Station_ID"]) <= 128,
                    "validation_error",
                    "NOAA report or source identity exceeds column limit.",
                    locator,
                )
                temp_tenths, diagnostic = parse_temperature_tenths(projected["temperature"])
                counts[diagnostic] += 1
                key = (
                    instant,
                    projected["temperature_Report_Type"],
                    projected["temperature_Source_Code"],
                    projected["temperature_Source_Station_ID"],
                )
                logical[key] += 1
                temps[key].add((
                    projected["temperature"],
                    projected["temperature_Measurement_Code"],
                    projected["temperature_Quality_Code"],
                ))
                prepared.append((locator, instant, projected, original_locator, temp_tenths))

            records = [
                SourceRecord(
                    import_run=run,
                    locator=locator,
                    raw_payload=projected,
                    original_locator=original_locator,
                )
                for locator, _instant, projected, original_locator, _temp in prepared
            ]
            for batch in batched(records, BATCH_SIZE):
                SourceRecord.objects.bulk_create(batch)

            observations = [
                WeatherObservation(
                    station=ws,
                    source_record=record,
                    observed_at_utc=instant,
                    report_type=projected["temperature_Report_Type"],
                    source_code=projected["temperature_Source_Code"],
                    source_station_id=projected["temperature_Source_Station_ID"],
                    temperature_tenths_c=temp_tenths,
                )
                for record, (_locator, instant, projected, _orig, temp_tenths) in zip(records, prepared, strict=True)
            ]
            for batch in batched(observations, BATCH_SIZE):
                WeatherObservation.objects.bulk_create(batch)

            summary = {
                "icao": station.icao,
                "ghcnh_id": station.ghcnh_id,
                "year": psv_entry["year"],
                "parser_name": PARSER_NAME,
                "parser_version": PARSER_VERSION,
                "source_record_count": len(records),
                "candidate_count": len(observations),
                "numeric_counts": counts,
                "conflicting_key_count": sum(len(vals) > 1 for vals in temps.values()),
                "selection_decisions_created": 0,
            }
            run.status = ImportRun.Status.SUCCEEDED
            run.finished_at = timezone.now()
            run.record_count = len(records)
            run.validation_summary = summary
            _save(run)
            results.append(dict(summary, reused=False))

    return {
        "bundle_dir": str(directory),
        "manifest_sha256": bundle["manifest_identity"]["sha256"],
        "window": window,
        "imports": results,
        "reused": all(item["reused"] for item in results),
    }
