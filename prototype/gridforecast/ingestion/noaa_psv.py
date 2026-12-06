"""Shared NOAA GHCNh PSV contracts, raw evidence verification, and UTC points (ADRs 0031/0056)."""

import csv
from datetime import UTC, datetime, timedelta
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
import zlib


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
