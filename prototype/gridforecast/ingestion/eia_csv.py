"""Bounded raw-byte EIA packages and UTC record contracts (ADRs 0026 and 0048)."""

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


START = datetime(2025, 7, 7, tzinfo=UTC)
END = datetime(2025, 7, 14, tzinfo=UTC)
SCOPE = {"authority": "SWPP", "start_utc": "2025-07-07T00:00:00Z", "end_exclusive_utc": "2025-07-14T00:00:00Z"}
LOCATOR = "eia930-balance-csv-v1"
CSV_CONTRACT = "utf8-csv-excel-strict-v1"
TIME_CONTRACT = "utc-hour-ending-v1"
EXTRACTION_CONTRACT = "swpp-week-raw-spans-v1"
NUMERIC_CONTRACT = "whole-mw-adr0025-v1"
RECORD_SCHEMA = "gridforecast-eia-balance-records-v1"
RETRIEVAL_SCHEMA = "gridforecast-eia-retrieval-v1"
TIMESTAMP_CONVENTION = "UTC hour ending; interval start = ending - 1 hour"
REQUIRED_COLUMNS = {"Balancing Authority", "UTC Time at End of Hour", "Demand (MW)", "Demand Forecast (MW)"}
PUBLIC_HEADERS = {"Content-Type", "Content-Length", "Last-Modified", "ETag", "Retry-After"}
DEFAULT_DIRECTORY = Path("data/development/eia-swpp-2025-07-07_2025-07-14")
INTERCHANGE_DIRECTORY = Path("data/development/eia-interchange-swpp-2025-07-07_2025-07-14")
INTERCHANGE_COUNTERPARTIES = ("AECI", "EPE", "ERCO", "MISO", "PNM", "PSCO", "SIKE", "SPA", "SPC", "WACM", "WAUW")
COUNTERPARTY_COLUMN = "Directly Interconnected Balancing Authority"
INTERCHANGE_REQUIRED_COLUMNS = {
    "Balancing Authority", COUNTERPARTY_COLUMN, "UTC Time at End of Hour", "Interchange (MW)",
}


@dataclass(frozen=True)
class EIACSVContract:
    scope: dict
    locator: str
    extraction_contract: str
    numeric_contract: str
    record_schema: str
    archive_family: str
    extract_name: str
    required_columns: set

    @property
    def product(self):
        return f"Form EIA-930 {self.archive_family} six-month CSV"


BALANCE_CONTRACT = EIACSVContract(
    SCOPE, LOCATOR, EXTRACTION_CONTRACT, NUMERIC_CONTRACT, RECORD_SCHEMA,
    "BALANCE", "balance.csv.gz", REQUIRED_COLUMNS,
)
PRODUCT = BALANCE_CONTRACT.product
INTERCHANGE_CONTRACT = EIACSVContract(
    {**SCOPE, "counterparties": list(INTERCHANGE_COUNTERPARTIES)},
    "eia930-interchange-csv-v1", "swpp-week-interchange-raw-spans-v1",
    "whole-mw-adr0047-v1", "gridforecast-eia-interchange-records-v1",
    "INTERCHANGE", "interchange.csv.gz", INTERCHANGE_REQUIRED_COLUMNS,
)


class EIAInputError(ValueError):
    """A public error code/locator, without private filesystem/error payloads."""

    def __init__(self, code, message, locator=""):
        self.code = code
        self.locator = locator
        super().__init__(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def _json(data):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("nonfinite JSON")

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise EIAInputError("json_invalid", "Sidecar must contain valid JSON with unique keys.") from error


def _keys(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise EIAInputError("schema_invalid", "Sidecar fields do not match the declared schema.")


def _hash(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise EIAInputError("schema_invalid", "Use a lowercase SHA-256 digest.")


def _positive(value):
    if type(value) is not int or value <= 0:
        raise EIAInputError("schema_invalid", "Use a positive integer.")


def _header(fields, contract):
    if (not isinstance(fields, list) or not all(isinstance(field, str) and field.strip() for field in fields)
            or len(fields) != len(set(fields)) or not contract.required_columns.issubset(fields)):
        required = "reported D/DF columns" if contract is BALANCE_CONTRACT else "reported INTERCHANGE columns"
        raise EIAInputError("csv_header", f"CSV requires unique nonblank column names and {required}.")


def interval_start(label):
    """Parse source English AM/PM explicitly; never interpret local labels."""
    match = re.fullmatch(
        r"([0-9]{2})/([0-9]{2})/([0-9]{4}) ([0-9]{1,2}):([0-9]{2}):([0-9]{2}) (AM|PM)",
        label,
    ) if isinstance(label, str) else None
    if match is None:
        raise EIAInputError("timestamp_invalid", "UTC ending label does not match the source format.")
    month, day, year, hour, minute, second = map(int, match.groups()[:6])
    if not 1 <= hour <= 12 or minute != 0 or second != 0:
        raise EIAInputError("timestamp_invalid", "UTC ending must be a whole hour in 12-hour source format.")
    hour = hour % 12 + (12 if match[7] == "PM" else 0)
    try:
        return datetime(year, month, day, hour, tzinfo=UTC) - timedelta(hours=1)
    except (ValueError, OverflowError) as error:
        raise EIAInputError("timestamp_invalid", "UTC ending is not a valid supported date.") from error


def csv_records(stream, digest=None):
    """Yield ordinal, fields, original bytes and physical start/end line numbers."""
    spans = []

    def lines():
        for index, raw in enumerate(stream):
            if digest is not None:
                digest.update(raw)
            if b"\r" in raw.replace(b"\r\n", b""):
                raise EIAInputError("csv_invalid", "CSV physical lines must use LF or CRLF.")
            spans.append(raw)
            yield raw.decode("utf-8-sig" if index == 0 else "utf-8")

    reader = csv.reader(lines(), dialect="excel", strict=True)
    previous_line = 0
    try:
        for ordinal, fields in enumerate(reader, start=1):
            raw = b"".join(spans)
            spans.clear()
            yield ordinal, fields, raw, previous_line + 1, reader.line_num
            previous_line = reader.line_num
    except (csv.Error, UnicodeError) as error:
        raise EIAInputError("csv_invalid", "CSV structure or UTF-8 encoding is invalid.") from error


def _first(records, contract):
    try:
        packet = next(records)
    except StopIteration as error:
        raise EIAInputError("csv_header", "CSV header is missing.") from error
    _header(packet[1], contract)
    return packet


def _payload(fields, header, locator):
    if len(fields) != len(header):
        raise EIAInputError("csv_width", "CSV row width does not match its header.", locator)
    return dict(zip(header, fields))


def validate_retrieval(value, parent, *, contract=BALANCE_CONTRACT):
    _keys(value, ["schema_version", "parent", "source_url", "retrieved_at_utc", "product",
                  "timestamp_convention", "saved_metadata_sha256", "http_status", "http_headers"])
    _keys(value["parent"], ["sha256", "byte_size"])
    _hash(value["parent"]["sha256"])
    _positive(value["parent"]["byte_size"])
    if value["schema_version"] != RETRIEVAL_SCHEMA or value["parent"] != parent:
        raise EIAInputError("retrieval_invalid", "Acquisition parent/schema disagrees with the record manifest.")
    _hash(value["saved_metadata_sha256"])
    url = value["source_url"]
    if not isinstance(url, str):
        raise EIAInputError("retrieval_invalid", "Use the official public EIA source URL.")
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme == "https" and parsed.hostname in {"eia.gov", "www.eia.gov"}
                 and parsed.port is None and parsed.username is None and parsed.password is None
                 and not parsed.query and not parsed.fragment
                 and parsed.path == f"/electricity/gridmonitor/sixMonthFiles/EIA930_{contract.archive_family}_2025_Jul_Dec.csv")
    except ValueError:
        valid = False
    if not valid:
        raise EIAInputError("retrieval_invalid", "Use the official public EIA source URL without credentials/query.")
    try:
        instant = datetime.fromisoformat(value["retrieved_at_utc"])
        if instant.utcoffset() is None:
            raise ValueError("naive")
    except (TypeError, ValueError) as error:
        raise EIAInputError("retrieval_invalid", "Saved retrieval time must be timezone-aware.") from error
    if (value["product"] != contract.product or value["timestamp_convention"] != TIMESTAMP_CONVENTION
            or type(value["http_status"]) is not int or value["http_status"] != 200):
        raise EIAInputError("retrieval_invalid", "Saved acquisition product/convention/status is unsupported.")
    headers = value["http_headers"]
    if (not isinstance(headers, dict) or not set(headers).issubset(PUBLIC_HEADERS)
            or any(item is not None and not isinstance(item, str) for item in headers.values())):
        raise EIAInputError("retrieval_invalid", "Use only the declared public response headers.")


def validate_manifest(value, *, contract=BALANCE_CONTRACT):
    _keys(value, ["schema_version", "scope", "parent", "extract", "csv", "locator_contract",
                  "time_contract", "extraction_contract", "numeric_contract", "records"])
    if (value["schema_version"] != contract.record_schema or value["scope"] != contract.scope
            or value["locator_contract"] != contract.locator or value["time_contract"] != TIME_CONTRACT
            or value["extraction_contract"] != contract.extraction_contract
            or value["numeric_contract"] != contract.numeric_contract):
        raise EIAInputError("schema_invalid", "Unsupported source/scope/transformation contract.")
    _keys(value["parent"], ["sha256", "byte_size"])
    _keys(value["extract"], ["sha256", "byte_size", "uncompressed_sha256", "uncompressed_byte_size"])
    for item in (value["parent"], value["extract"]):
        _hash(item["sha256"])
        _positive(item["byte_size"])
    _hash(value["extract"]["uncompressed_sha256"])
    _positive(value["extract"]["uncompressed_byte_size"])
    _keys(value["csv"], ["contract", "header"])
    if value["csv"]["contract"] != CSV_CONTRACT:
        raise EIAInputError("schema_invalid", "Unsupported CSV contract.")
    _header(value["csv"]["header"], contract)
    if not isinstance(value["records"], list):
        raise EIAInputError("schema_invalid", "Use a list of record mappings.")
    previous_record = previous_line = 1
    for ordinal, mapping in enumerate(value["records"], start=2):
        _keys(mapping, ["extract_record", "parent_record", "parent_line_start", "parent_line_end"])
        for number in mapping.values():
            _positive(number)
        if (mapping["extract_record"] != ordinal or mapping["parent_record"] <= previous_record
                or mapping["parent_line_start"] <= previous_line
                or mapping["parent_line_start"] < mapping["parent_record"]
                or mapping["parent_line_end"] < mapping["parent_line_start"]):
            raise EIAInputError("mapping_invalid", "Record/physical-line mappings are not ordered and coherent.")
        previous_record, previous_line = mapping["parent_record"], mapping["parent_line_end"]


@dataclass
class EIAPackage:
    manifest: dict
    retrieval: dict
    manifest_sha256: str
    retrieval_sha256: str
    csv_bytes: bytes
    source_path: Path
    contract: EIACSVContract = BALANCE_CONTRACT


def read_package(source, manifest, retrieval, *, contract=BALANCE_CONTRACT):
    try:
        source_bytes = Path(source).read_bytes()
        manifest_bytes = Path(manifest).read_bytes()
        retrieval_bytes = Path(retrieval).read_bytes()
    except OSError as error:
        raise EIAInputError("input_unreadable", "Package inputs could not be read.") from error
    record_map, acquisition = _json(manifest_bytes), _json(retrieval_bytes)
    validate_manifest(record_map, contract=contract)
    validate_retrieval(acquisition, record_map["parent"], contract=contract)
    extract = record_map["extract"]
    if len(source_bytes) != extract["byte_size"] or sha256(source_bytes) != extract["sha256"]:
        raise EIAInputError("extract_hash", "Stored extract bytes do not match the manifest.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(source_bytes)) as archive:
            raw = archive.read(extract["uncompressed_byte_size"] + 1)
    except (OSError, EOFError, zlib.error) as error:
        raise EIAInputError("gzip_invalid", "Stored extract is not valid complete gzip.") from error
    if len(raw) != extract["uncompressed_byte_size"] or sha256(raw) != extract["uncompressed_sha256"]:
        raise EIAInputError("extract_hash", "Uncompressed extract does not match the manifest.")
    return EIAPackage(
        record_map, acquisition, sha256(manifest_bytes), sha256(retrieval_bytes), raw, Path(source), contract,
    )


def _check_counterparty(payload, contract, locator):
    if contract is INTERCHANGE_CONTRACT and payload[COUNTERPARTY_COLUMN] not in INTERCHANGE_COUNTERPARTIES:
        raise EIAInputError("scope_invalid", "Counterparty is outside the declared SWPP roster.", locator)


def package_rows(package):
    contract = package.contract
    records = csv_records(io.BytesIO(package.csv_bytes))
    header = _first(records, contract)[1]
    if header != package.manifest["csv"]["header"]:
        raise EIAInputError("csv_header", "Extract header disagrees with the record manifest.")
    mappings = package.manifest["records"]
    count = 0
    for ordinal, fields, _, first_line, last_line in records:
        index = ordinal - 2
        if index >= len(mappings):
            raise EIAInputError("mapping_invalid", "Extract has an unmapped record.")
        mapping = mappings[index]
        locator = f"{contract.locator}:parent-record:{mapping['parent_record']}"
        if last_line - first_line != mapping["parent_line_end"] - mapping["parent_line_start"]:
            raise EIAInputError("mapping_invalid", "Logical record span disagrees with the parent map.", locator)
        payload = _payload(fields, header, locator)
        try:
            start = interval_start(payload["UTC Time at End of Hour"])
        except EIAInputError as error:
            raise EIAInputError(error.code, str(error), locator) from error
        if payload["Balancing Authority"] != "SWPP" or not START <= start < END:
            raise EIAInputError("scope_invalid", "Extract record is outside the declared SWPP week.", locator)
        _check_counterparty(payload, contract, locator)
        original_locator = {"namespace": contract.locator, "parent_sha256": package.manifest["parent"]["sha256"]}
        original_locator.update({key: str(value) for key, value in mapping.items()})
        count += 1
        yield start, payload, locator, original_locator
    if count != len(mappings):
        raise EIAInputError("mapping_invalid", "Manifest contains records absent from the extract.")


def build_slice(parent_csv, retrieval_metadata, expected_parent_sha256, output_dir, *, contract=BALANCE_CONTRACT):
    _hash(expected_parent_sha256)
    try:
        metadata_bytes = Path(retrieval_metadata).read_bytes()
        metadata = _json(metadata_bytes)
        if not isinstance(metadata, dict):
            raise EIAInputError("retrieval_invalid", "Saved acquisition metadata must be an object.")
        digest = hashlib.sha256()
        selected, mappings = [], []
        byte_size = 0
        with Path(parent_csv).open("rb") as stream:
            records = csv_records(stream, digest)
            first = _first(records, contract)
            header, header_bytes = first[1], first[2]
            byte_size += len(header_bytes)
            for ordinal, fields, raw, first_line, last_line in records:
                byte_size += len(raw)
                locator = f"{contract.locator}:parent-record:{ordinal}"
                payload = _payload(fields, header, locator)
                if payload["Balancing Authority"] != "SWPP":
                    continue
                start = interval_start(payload["UTC Time at End of Hour"])
                if START <= start < END:
                    _check_counterparty(payload, contract, locator)
                    selected.append(raw)
                    mappings.append({"extract_record": len(mappings) + 2, "parent_record": ordinal,
                                     "parent_line_start": first_line, "parent_line_end": last_line})
    except OSError as error:
        raise EIAInputError("input_unreadable", "Parent/acquisition metadata could not be read.") from error
    if digest.hexdigest() != expected_parent_sha256:
        raise EIAInputError("parent_hash", "Parent bytes changed; exact reconstruction stopped.")
    parent = {"sha256": digest.hexdigest(), "byte_size": byte_size}
    if metadata.get("sha256") != parent["sha256"] or type(metadata.get("bytes")) is not int or metadata["bytes"] != byte_size:
        raise EIAInputError("retrieval_invalid", "Saved acquisition hash/size disagrees with the parent.")
    headers = metadata.get("headers")
    if not isinstance(headers, dict):
        raise EIAInputError("retrieval_invalid", "Saved acquisition response headers must be an object.")
    acquisition = {
        "schema_version": RETRIEVAL_SCHEMA, "parent": parent, "source_url": metadata.get("url"),
        "retrieved_at_utc": metadata.get("retrieved_at_utc"), "product": contract.product,
        "timestamp_convention": TIMESTAMP_CONVENTION, "saved_metadata_sha256": sha256(metadata_bytes),
        "http_status": metadata.get("http_status"),
        "http_headers": {key: value for key, value in headers.items() if key in PUBLIC_HEADERS},
    }
    validate_retrieval(acquisition, parent, contract=contract)
    raw = header_bytes + b"".join(selected)
    compressed = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=compressed, mode="wb", compresslevel=6, mtime=0) as archive:
        archive.write(raw)
    stored = compressed.getvalue()
    record_map = {
        "schema_version": contract.record_schema, "scope": contract.scope, "parent": parent,
        "extract": {"sha256": sha256(stored), "byte_size": len(stored),
                    "uncompressed_sha256": sha256(raw), "uncompressed_byte_size": len(raw)},
        "csv": {"contract": CSV_CONTRACT, "header": header}, "locator_contract": contract.locator,
        "time_contract": TIME_CONTRACT, "extraction_contract": contract.extraction_contract,
        "numeric_contract": contract.numeric_contract, "records": mappings,
    }
    validate_manifest(record_map, contract=contract)
    outputs = {contract.extract_name: stored, "retrieval.json": json_bytes(acquisition), "records.json": json_bytes(record_map)}
    output = Path(output_dir)
    try:
        # Check every target before writing any; never overwrite a different file.
        for name, content in outputs.items():
            target = output / name
            if target.exists() and target.read_bytes() != content:
                raise EIAInputError("output_conflict", "Existing package output differs; nothing overwritten.")
        output.mkdir(parents=True, exist_ok=True)
        for name, content in outputs.items():
            target = output / name
            if not target.exists():
                with target.open("xb") as handle:
                    handle.write(content)
    except OSError as error:
        raise EIAInputError("output_io", "Package output could not be completed; no success is claimed.") from error
    return {"dataset": "development-slice", "parent_sha256": parent["sha256"], "source_records": len(mappings),
            "expected_hours": 168, "extract_sha256": sha256(stored),
            "files": {name: len(content) for name, content in outputs.items()}}
