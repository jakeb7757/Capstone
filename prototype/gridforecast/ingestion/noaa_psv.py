"""Offline NOAA development package, raw evidence and UTC points (ADRs 0031/0034)."""

import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
import zlib


STATIONS = {"KOKC": "USW00013967", "KICT": "USW00003928", "KOMA": "USW00014942"}
START, END = datetime(2025, 7, 7, tzinfo=UTC), datetime(2025, 7, 14, tzinfo=UTC)
SCOPE = {"authority": "SWPP", "start_utc": "2025-07-07T00:00:00Z",
         "end_exclusive_utc": "2025-07-14T00:00:00Z"}
DEFAULT_DIRECTORY = Path("data/development/noaa-swpp-2025-07-07_2025-07-14")
HEADER_SHA256 = "39333e797266413db505f2b61f5ef025da90fe7600e05bfb8f24ce5ebccd7910"
MAX_BYTES = 100 * 1024 * 1024
TOTAL_BYTES = 256 * 1024 * 1024
PUBLIC_HEADERS = {"Content-Type", "Content-Length", "Last-Modified", "ETag"}
LOCATOR = "ghcnh-psv-v1"
CONTRACTS = {"source": "ghcnh-ordered-header-v1", "locator": LOCATOR,
             "time": "utc-observation-minute-v1", "numeric": "celsius-tenths-adr0032-v1"}
PROJECTED_FIELDS_13 = (
    "STATION", "DATE", "Year", "Month", "Day", "Hour", "Minute",
    "temperature", "temperature_Measurement_Code", "temperature_Quality_Code",
    "temperature_Report_Type", "temperature_Source_Code", "temperature_Source_Station_ID",
)


class NOAAInputError(ValueError):
    def __init__(self, code, message, locator=""):
        self.code, self.locator = code, locator
        self.completed, self.failed_station = [], ""
        super().__init__(message)


def require(condition, code, message, locator=""):
    if not condition:
        raise NOAAInputError(code, message, locator)


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def identity(data):
    return {"sha256": hashlib.sha256(data).hexdigest(), "byte_size": len(data)}


def parse_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def reject(value):
        raise ValueError("nonfinite JSON")

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise NOAAInputError("json_invalid", "Require finite JSON with unique keys.") from error


def keys(value, expected):
    require(isinstance(value, dict) and set(value) == set(expected),
            "schema_invalid", "Fields do not match the declared schema.")


def check_identity(value):
    keys(value, ("sha256", "byte_size"))
    require(isinstance(value["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None
            and type(value["byte_size"]) is int and 0 < value["byte_size"] <= MAX_BYTES,
            "schema_invalid", "Require a lowercase hash and bounded positive byte size.")


def checked(data, expected):
    check_identity(expected)
    require(identity(data) == expected, "hash_mismatch", "Source bytes/size do not match declared identity.")
    return data


def read_file(directory, name):
    require(Path(name).name == name and name not in ("", ".", "..") and "\\" not in name,
            "file_membership", "Require an explicit package basename.")
    path = Path(directory) / name
    require(not path.is_symlink() and path.is_file() and path.resolve().parent == Path(directory).resolve(),
            "file_membership", "Require a regular file inside the declared directory.")
    try:
        require(path.stat().st_size <= MAX_BYTES, "size_limit", "Input exceeds the source limit.")
        with path.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
        require(len(data) <= MAX_BYTES, "size_limit", "Input exceeds the source limit.")
        return data
    except OSError as error:
        raise NOAAInputError("input_unavailable", "Cannot read a declared source input.") from error


def compressed(data):
    result = io.BytesIO()
    with gzip.GzipFile(fileobj=result, mode="wb", compresslevel=6, mtime=0, filename="") as out:
        out.write(data)
    return result.getvalue()


def decoded(data, expected):
    check_identity(expected)
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as source:
            result = source.read(expected["byte_size"] + 1)
    except (OSError, EOFError, zlib.error) as error:
        raise NOAAInputError("gzip_invalid", "Require a complete bounded gzip source.") from error
    return checked(result, expected)


def point(payload, station, locator="", *, expected_year=2025):
    fields = ("Year", "Month", "Day", "Hour", "Minute")
    try:
        require(payload["STATION"] == station, "station_invalid", "Station differs from declared source.", locator)
        require(all(re.fullmatch(r"[0-9]+", payload[k]) for k in fields),
                "timestamp_invalid", "UTC components require ASCII decimal text.", locator)
        value = datetime(*(int(payload[k]) for k in fields), tzinfo=UTC)
        allowed_years = (expected_year,) if isinstance(expected_year, int) else tuple(expected_year)
        require(value.year in allowed_years and payload["DATE"] == value.strftime("%Y-%m-%dT%H:%M:%S"),
                "timestamp_invalid", f"DATE and components must agree as {allowed_years} UTC minutes.", locator)
        return value
    except (KeyError, ValueError, OverflowError) as error:
        if isinstance(error, NOAAInputError):
            raise
        raise NOAAInputError("timestamp_invalid", "Invalid station/time source fields.", locator) from error


def psv_records(data, station, *, expected_year=2025):
    """Yield original record bytes/spans; validate every row, including outside scope."""
    spans = []

    def lines():
        for number, line in enumerate(io.BytesIO(data), 1):
            spans.append(line)
            yield line.decode("utf-8-sig" if number == 1 else "utf-8")

    reader = csv.reader(lines(), delimiter="|", strict=True)
    previous = 0
    header = None
    try:
        for ordinal, fields in enumerate(reader, 1):
            raw = b"".join(spans)
            spans.clear()
            first, last = previous + 1, reader.line_num
            previous = last
            locator = f"{LOCATOR}:{station}:{expected_year}:parent-record:{ordinal}"
            if ordinal == 1:
                fingerprint = hashlib.sha256(b"gridforecast-ghcnh-header-v1\n" +
                    json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
                require(len(fields) == 329 and len(set(fields)) == 329 and all(fields)
                        and fingerprint == HEADER_SHA256,
                        "psv_header", "Unsupported ordered NOAA source header.", locator)
                header = fields
                yield {"header": fields, "raw": raw, "ordinal": ordinal, "first": first, "last": last}
            else:
                require(len(fields) == len(header), "psv_width", "Blank/malformed source record.", locator)
                payload = dict(zip(header, fields))
                yield {"payload": payload, "instant": point(payload, station, locator, expected_year=expected_year),
                       "raw": raw, "ordinal": ordinal, "first": first, "last": last}
        require(header is not None, "psv_header", "The source is empty.")
    except (csv.Error, UnicodeError) as error:
        raise NOAAInputError("psv_invalid", "Malformed or non-UTF-8 PSV source.") from error


def mapping_identity(data, airport, station):
    value = parse_json(data)
    try:
        rows = value["stationCollection"]["stations"]
        require(isinstance(rows, list), "mapping_invalid", "HOMR requires a station list.")
        matches = []
        for row in rows:
            pairs = {(item["idType"], item["id"]) for item in row["identifiers"]}
            if ("ICAO", airport) in pairs and ("GHCNH", station) in pairs:
                matches.append(row)
        require(len(matches) == 1 and isinstance(matches[0]["ncdcStnId"], str)
                and bool(matches[0]["ncdcStnId"]), "mapping_invalid", "Require one explicit ICAO/GHCNh mapping.")
        return matches[0]["ncdcStnId"]
    except (KeyError, TypeError) as error:
        raise NOAAInputError("mapping_invalid", "Unsupported or ambiguous HOMR evidence.") from error


def acquisition(value, expected, airport, station, kind):
    keys(value, ("schema", "source_url", "final_url", "requested_at_utc", "completed_at_utc",
                 "product", "station", "icao", "http_status", "http_headers", "sha256", "byte_size"))
    require(value["schema"] == "gridforecast-noaa-acquisition-v1" and value["icao"] == airport
            and value["station"] == station and type(value["http_status"]) is int and value["http_status"] == 200
            and {k: value[k] for k in expected} == expected,
            "acquisition_invalid", "Acquisition evidence disagrees with original response identity.")
    try:
        for field in ("source_url", "final_url"):
            url = urlsplit(value[field])
            require(url.scheme == "https" and url.hostname in ("www.ncei.noaa.gov", "ncei.noaa.gov")
                    and not url.username and not url.password and url.port in (None, 443),
                    "acquisition_invalid", "Require a public official HTTPS source.")
        begin, finish = (datetime.fromisoformat(value[k]) for k in ("requested_at_utc", "completed_at_utc"))
        require(begin.utcoffset() == timedelta(0) and finish.utcoffset() == timedelta(0) and begin <= finish,
                "acquisition_invalid", "Require ordered actual aware UTC acquisition times.")
        headers = value["http_headers"]
        require(isinstance(headers, dict) and set(headers) <= PUBLIC_HEADERS
                and all(isinstance(v, str) for v in headers.values()),
                "acquisition_invalid", "Only declared public headers are retained.")
        if "Content-Length" in headers:
            require(int(headers["Content-Length"]) == expected["byte_size"],
                    "acquisition_invalid", "Content length disagrees with saved bytes.")
        product = "NOAA HOMR station identity response" if kind == "mapping" else "NOAA GHCNh v1.1 2025 station-year PSV"
        require(value["product"] == product, "acquisition_invalid", "Unsupported source product.")
    except (TypeError, ValueError) as error:
        if isinstance(error, NOAAInputError):
            raise
        raise NOAAInputError("acquisition_invalid", "Invalid acquisition field types or times.") from error


@dataclass(frozen=True)
class StationPackage:
    icao: str
    station: str
    manifest: dict
    manifest_sha256: str
    retrieval: dict
    rows: tuple
    directory: Path


def station_names(airport):
    return [f"{airport}.{suffix}" for suffix in ("psv.gz", "records.json", "retrieval.json", "homr.json.gz")]


def read_package(directory, *, parse_rows=True):
    """Verify package bytes; omit PSV decoding only for frozen-evidence reads."""
    directory = Path(directory)
    names = {name for airport in STATIONS for name in station_names(airport)}
    allowed = names | {"package.json", "README.md", ".gitattributes"}
    require(directory.is_dir() and {p.name for p in directory.iterdir()} == allowed,
            "file_membership", "Require the complete declared fifteen-file package.")
    files, total = {}, 0
    for name in sorted(allowed):
        files[name] = read_file(directory, name)
        total += len(files[name])
        require(total <= TOTAL_BYTES, "size_limit", "Package exceeds its size limit.")
    index = parse_json(files["package.json"])
    keys(index, ("schema", "scope", "stations", "files"))
    require(index["schema"] == "gridforecast-noaa-package-v1" and index["scope"] == SCOPE
            and index["stations"] == STATIONS and isinstance(index["files"], dict) and set(index["files"]) == names,
            "schema_invalid", "Wrong package scope, station membership or schema.")
    for name in names:
        checked(files[name], index["files"][name])
    result = []
    for airport, station in STATIONS.items():
        manifest_bytes = files[f"{airport}.records.json"]
        manifest = parse_json(manifest_bytes)
        keys(manifest, ("schema", "scope", "icao", "station", "header", "parent", "extract", "mapping", "records"))
        require(manifest["schema"] == "gridforecast-noaa-records-v1" and manifest["scope"] == SCOPE
                and manifest["icao"] == airport and manifest["station"] == station,
                "schema_invalid", "Wrong station manifest scope/schema.")
        check_identity(manifest["parent"])
        keys(manifest["extract"], ("stored", "decoded"))
        checked(files[f"{airport}.psv.gz"], manifest["extract"]["stored"])
        keys(manifest["mapping"], ("original", "stored", "ncdc_station_id"))
        checked(files[f"{airport}.homr.json.gz"], manifest["mapping"]["stored"])
        mapping = decoded(files[f"{airport}.homr.json.gz"], manifest["mapping"]["original"])
        require(mapping_identity(mapping, airport, station) == manifest["mapping"]["ncdc_station_id"],
                "mapping_invalid", "Retained mapping identity disagrees.")
        retrieval = parse_json(files[f"{airport}.retrieval.json"])
        keys(retrieval, ("schema", "parent", "mapping"))
        require(retrieval["schema"] == "gridforecast-noaa-retrieval-v1", "schema_invalid", "Unsupported retrieval sidecar.")
        acquisition(retrieval["parent"], manifest["parent"], airport, station, "parent")
        acquisition(retrieval["mapping"], manifest["mapping"]["original"], airport, station, "mapping")
        keys(manifest["header"], ("names_sha256", "raw"))
        require(manifest["header"]["names_sha256"] == HEADER_SHA256, "psv_header", "Wrong header fingerprint.")
        manifest_sha256 = identity(manifest_bytes)["sha256"]
        if not parse_rows:
            # The caller must bind the manifest and stored extract hashes to
            # the succeeded import and compare live records with frozen evidence.
            result.append(StationPackage(airport, station, manifest, manifest_sha256, retrieval, (), directory))
            continue
        source = decoded(files[f"{airport}.psv.gz"], manifest["extract"]["decoded"])
        parsed = psv_records(source, station)
        header = next(parsed)
        checked(header["raw"], manifest["header"]["raw"])
        rows = list(parsed)
        require(isinstance(manifest["records"], list) and len(rows) == len(manifest["records"]),
                "record_mapping", "Extract row count differs from parent mapping.")
        last_record, last_line = 1, header["last"]
        for extract_record, (row, retained) in enumerate(zip(rows, manifest["records"]), 2):
            keys(retained, ("parent_record", "physical_start", "physical_end", "extract_record", "raw_sha256"))
            require(all(type(retained[k]) is int for k in ("parent_record", "physical_start", "physical_end", "extract_record"))
                    and retained["parent_record"] > last_record and retained["physical_start"] > last_line
                    and retained["physical_end"] >= retained["physical_start"]
                    and retained["physical_end"] - retained["physical_start"] == row["last"] - row["first"]
                    and retained["extract_record"] == extract_record
                    and retained["raw_sha256"] == identity(row["raw"])["sha256"]
                    and START <= row["instant"] < END, "record_mapping", "Invalid parent/extract row mapping.")
            row["locator"] = f"{LOCATOR}:{station}:2025:parent-record:{retained['parent_record']}"
            row["original_locator"] = {"parent_sha256": manifest["parent"]["sha256"],
                                       **{k: str(v) for k, v in retained.items()}}
            last_record, last_line = retained["parent_record"], retained["physical_end"]
        result.append(StationPackage(airport, station, manifest, manifest_sha256, retrieval, tuple(rows), directory))
    return tuple(result)


def build_slice(inputs_dir, expected_sources, output_dir):
    expected_path = Path(expected_sources)
    expected = parse_json(read_file(expected_path.parent, expected_path.name))
    keys(expected, ("schema", "sources"))
    source_names = {name for airport, station in STATIONS.items()
                    for name in (f"GHCNh_{station}_2025.psv", f"homr-{airport}.json")}
    require(expected["schema"] == "gridforecast-noaa-expected-sources-v1"
            and isinstance(expected["sources"], dict) and set(expected["sources"]) == source_names,
            "schema_invalid", "Require explicitly frozen identities for exactly six original sources.")
    files, counts, acquired = {}, {}, []
    total = 0
    for airport, station in STATIONS.items():
        parent_name, mapping_name = f"GHCNh_{station}_2025.psv", f"homr-{airport}.json"
        parent = checked(read_file(inputs_dir, parent_name), expected["sources"][parent_name])
        mapping = checked(read_file(inputs_dir, mapping_name), expected["sources"][mapping_name])
        total += len(parent) + len(mapping)
        require(total <= TOTAL_BYTES, "size_limit", "Sources exceed combined size limit.")
        ncdc = mapping_identity(mapping, airport, station)
        receipts = {}
        for kind, name in (("parent", parent_name), ("mapping", mapping_name)):
            receipt = parse_json(read_file(inputs_dir, name + ".retrieval.json"))
            acquisition(receipt, expected["sources"][name], airport, station, kind)
            receipts[kind] = receipt
            acquired.append({"file": name, "sha256": receipt["sha256"], "source_url": receipt["source_url"],
                             "completed_at_utc": receipt["completed_at_utc"]})
        records = psv_records(parent, station)
        header = next(records)
        parts, locators = [header["raw"]], []
        for row in records:
            if START <= row["instant"] < END:
                parts.append(row["raw"])
                locators.append({"parent_record": row["ordinal"], "physical_start": row["first"],
                                 "physical_end": row["last"], "extract_record": len(locators) + 2,
                                 "raw_sha256": identity(row["raw"])["sha256"]})
        extract = b"".join(parts)
        packed, packed_mapping = compressed(extract), compressed(mapping)
        manifest = {"schema": "gridforecast-noaa-records-v1", "scope": SCOPE, "icao": airport, "station": station,
                    "header": {"names_sha256": HEADER_SHA256, "raw": identity(header["raw"])},
                    "parent": identity(parent), "extract": {"stored": identity(packed), "decoded": identity(extract)},
                    "mapping": {"original": identity(mapping), "stored": identity(packed_mapping), "ncdc_station_id": ncdc},
                    "records": locators}
        files.update({f"{airport}.psv.gz": packed, f"{airport}.homr.json.gz": packed_mapping,
                      f"{airport}.records.json": json_bytes(manifest),
                      f"{airport}.retrieval.json": json_bytes({"schema": "gridforecast-noaa-retrieval-v1", **receipts})})
        counts[airport] = len(locators)
    files["package.json"] = json_bytes({"schema": "gridforecast-noaa-package-v1", "scope": SCOPE,
                                        "stations": STATIONS, "files": {n: identity(v) for n, v in files.items()}})
    files[".gitattributes"] = ("# Preserve byte-identified NOAA development inputs.\n" +
                              "\n".join(name + " -text" for name in sorted(files)) + "\n").encode("ascii")
    files["README.md"] = ("# NOAA SWPP development inputs\n\n"
        "Authentic raw GHCNh v1.1 reports for UTC points [2025-07-07, 2025-07-14). "
        "Development data, not the final three-authority study. No QC/selection/proxy is applied.\n\n"
        "Original headers, row bytes, flags and duplicates are retained; parent ordinals/physical spans "
        "are in each records manifest. UTC observation points receive no hour-ending shift. "
        "Station mappings are evidenced by complete HOMR responses, including the extra KICT radar record.\n\n"
        "New acquisitions under ADR-0034; PSV hashes match the approved W2A parents. "
        "No claim of reproducing the missing November 16 HOMR responses, as-issued publication times, "
        "source accuracy/completeness or authority-wide temperature exposure.\n\n"
        "Source: NOAA/NCEI Global Historical Climatology Network - Hourly, version 1.1. "
        "Dataset https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly ; "
        "metadata https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01688 . "
        "CC0-1.0; retain NOAA attribution and subset access dates below.\n\n"
        "From prototype/, after README environment setup: `python manage.py import_noaa_slice`; "
        "repeat to verify reuse. Offline reconstruction: `python manage.py build_noaa_slice "
        "--inputs-dir <saved-originals> --expected-sources <reviewed-six-source-hashes.json> "
        "--output-dir <new-package-directory>`. Changed parent bytes stop exact reconstruction. "
        "Normal Django launches do no preparation. Full source preparation remains later work.\n\n"
        "Raw report counts: " + json.dumps(counts, sort_keys=True) +
        ". Expected slots: 168 authority hours, 504 station hours; these are not usable-weather counts.\n\n"
        "Actual source identities and acquisitions:\n\n```json\n" +
        json.dumps(acquired, indent=2, sort_keys=True) + "\n```\n").encode("utf-8")
    output = Path(output_dir)
    if output.exists():
        require(output.is_dir() and {p.name for p in output.iterdir()} <= set(files),
                "output_conflict", "Output directory contains undeclared files.")
        for name, data in files.items():
            if (output / name).exists():
                require(read_file(output, name) == data, "output_conflict", "Refuse conflicting named output.")
    output.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        if not (output / name).exists():
            with (output / name).open("xb") as out:
                out.write(data)
    read_package(output)
    return {"raw_records": counts, "package_files": len(files), "package_bytes": sum(map(len, files.values()))}
