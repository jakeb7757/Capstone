"""Shared EIA CSV contracts and UTC interval-start parsing (ADRs 0026 and 0050)."""

import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import re


LOCATOR = "eia930-balance-csv-v1"
CSV_CONTRACT = "utf8-csv-excel-strict-v1"
TIME_CONTRACT = "utc-hour-ending-v1"
EXTRACTION_CONTRACT = "swpp-week-raw-spans-v1"
NUMERIC_CONTRACT = "whole-mw-adr0025-v1"
TIMESTAMP_CONVENTION = "UTC hour ending; interval start = ending - 1 hour"
REQUIRED_COLUMNS = {"Balancing Authority", "UTC Time at End of Hour", "Demand (MW)", "Demand Forecast (MW)"}
PUBLIC_HEADERS = {"Content-Type", "Content-Length", "Last-Modified", "ETag", "Retry-After"}
COUNTERPARTY_COLUMN = "Directly Interconnected Balancing Authority"
INTERCHANGE_REQUIRED_COLUMNS = {
    "Balancing Authority", COUNTERPARTY_COLUMN, "UTC Time at End of Hour", "Interchange (MW)",
}


@dataclass(frozen=True)
class EIACSVContract:
    numeric_contract: str
    archive_family: str
    required_columns: set

    @property
    def product(self):
        return f"Form EIA-930 {self.archive_family} six-month CSV"


BALANCE_CONTRACT = EIACSVContract(NUMERIC_CONTRACT, "BALANCE", REQUIRED_COLUMNS)
INTERCHANGE_CONTRACT = EIACSVContract("whole-mw-adr0047-v1", "INTERCHANGE", INTERCHANGE_REQUIRED_COLUMNS)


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
