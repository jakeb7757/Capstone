"""Offline construction and verification of the frozen EIA study inputs."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import gzip
import hashlib
import io
from itertools import zip_longest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zlib

from .eia_csv import (
    BALANCE_CONTRACT, COUNTERPARTY_COLUMN, CSV_CONTRACT, INTERCHANGE_CONTRACT, PUBLIC_HEADERS, TIME_CONTRACT,
    EIAInputError, _first, _hash, _json, _keys, _positive, csv_records, interval_start, json_bytes, sha256,
)
from .eia_workbook import (
    EPOCHS, HOURLY_SHEET, WORKBOOK_CONTRACT, extract_hourly_workbook, validate_columns, workbook_interval_start,
)


STUDY_DIRECTORY = Path("data/study/eia-2025")
AUTHORITIES = ("SWPP", "MISO", "ERCO")
WARMUP_START = datetime(2024, 12, 1, tzinfo=UTC)
TARGET_START = datetime(2025, 1, 1, tzinfo=UTC)
TARGET_END = datetime(2026, 1, 1, tzinfo=UTC)
WORKBOOK_END = {code: TARGET_START + timedelta(hours=5 if code == "MISO" else 6) for code in AUTHORITIES}
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = "gridforecast-eia-study-2025-v1"
CSV_LOCATOR_HEADER = ("extract_record", "parent_record", "parent_line_start", "parent_line_end")
CSV_CONTRACTS = {"BALANCE": BALANCE_CONTRACT, "INTERCHANGE": INTERCHANGE_CONTRACT}
DEMAND_FIELDS = {
    "BALANCE": {"D": "Demand (MW)", "DF": "Demand Forecast (MW)"},
    "WORKBOOK": {"D": "Demand", "DF": "Demand forecast"},
}
GENERATION_FIELDS = {
    "BALANCE": {"NG": "Net Generation (MW)"},
    "WORKBOOK": {"NG": "Net generation"},
}
TOTAL_INTERCHANGE_FIELDS = {
    "BALANCE": {"TI": "Total Interchange (MW)"},
    "WORKBOOK": {"TI": "Total interchange"},
}
TI_BALANCE_PAYLOAD_COLUMNS = (
    "Balancing Authority",
    "UTC Time at End of Hour",
    "Local Time at End of Hour",
    "Total Interchange (MW)",
    "Total Interchange (MW) (Adjusted)",
    "Total Interchange (MW) (Imputed)",
    "Sum(Valid DIBAs) (MW)",
)
BILATERAL_COUNTERPARTIES = {
    "SWPP": ("AECI", "EPE", "ERCO", "MISO", "PNM", "PSCO", "SIKE", "SPA", "SPC", "WACM", "WAUW"),
    "MISO": ("AECI", "IESO", "LGEE", "MHEB", "PJM", "SIKE", "SOCO", "SPA", "SWPP", "TVA"),
    "ERCO": ("CEN", "SWPP"),
}
BILATERAL_CSV_FIELDS = {"INTERCHANGE": {"BI": "Interchange (MW)"}}


@dataclass(frozen=True)
class ParentSource:
    name: str
    family: str
    sha256: str
    metadata_sha256: str

    @property
    def authority(self):
        return Path(self.name).stem if self.family == "WORKBOOK" else None

    @property
    def url(self):
        directory = "knownissues/xls" if self.authority else "sixMonthFiles"
        return f"https://www.eia.gov/electricity/gridmonitor/{directory}/{self.name}"

    @property
    def extract_name(self):
        return f"{Path(self.name).stem}.cells.jsonl.gz" if self.authority else f"{self.name}.gz"

    @property
    def locator_name(self):
        return f"{Path(self.name).stem}.locators.csv.gz"


@dataclass(frozen=True)
class StudyDemandRow:
    authority: str
    hour: datetime
    locator: str
    original_locator: dict
    payload: dict


@dataclass(frozen=True)
class StudyDemandSource:
    parent: ParentSource
    entry: dict
    rows: list[StudyDemandRow]


# The parent and acquisition-sidecar hashes freeze the inputs selected for ADR-0050.
PARENTS = (
    ParentSource("EIA930_BALANCE_2025_Jan_Jun.csv", "BALANCE",
                 "fac4bb991dfa1dab3b4b35300ccab54ac99be13a40ce91954db8ddafb2816242",
                 "9ad0a2a277887812454ef0ef8f2e03a3d8a31a50e4d90fe8b5a39efa02a36bd2"),
    ParentSource("EIA930_BALANCE_2025_Jul_Dec.csv", "BALANCE",
                 "1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1",
                 "8955e238ad0d3782192f4c2dcdf2344a0bf9238d94527fb3b41475f5fdacd46d"),
    ParentSource("EIA930_INTERCHANGE_2025_Jan_Jun.csv", "INTERCHANGE",
                 "26346191ea9b738a166f75eeb3291b16d2863c74c51986c7779e71f194a2c32d",
                 "2001f29e5cd1e34e1cc7a3f4cc6bed9885ec434858d2d5eb5ba11bec38cde807"),
    ParentSource("EIA930_INTERCHANGE_2025_Jul_Dec.csv", "INTERCHANGE",
                 "6e9a627d9266975a65cf6a14f39a532332288d06c0ec1c228200585beecf13be",
                 "5f55876d711fda824a6ddd6af2c71ae29050c79d13da10051a90e2eaf3d07f5c"),
    ParentSource("SWPP.xlsx", "WORKBOOK",
                 "dbc138280c47e7a5bbc24a0665db22f55a3a1c6b6f9f4441315556a914318a01",
                 "df64a26f34e54f8c55e8376c497db76bd35fb8f28ea871618a53701b7e5b6442"),
    ParentSource("MISO.xlsx", "WORKBOOK",
                 "cee0302ce636685f769a2d946620cb0f713f30070cbbdfa968a1ea472aec7609",
                 "2c4a8cc1ac9b89359aa9cc23325c9669faa04a8f80034990303fc942a3c20610"),
    ParentSource("ERCO.xlsx", "WORKBOOK",
                 "d8c3be2dc8b563a8cf36f3b5cef70c172a60efc744a6c769f29b48e08ad3817c",
                 "723d377aeb91775621123adf495172e09561da2fc2b24b131ac2c829c3988027"),
)


def _scope():
    return {
        "authorities": list(AUTHORITIES),
        "target": [TARGET_START.isoformat(), TARGET_END.isoformat()],
        "warmup": [WARMUP_START.isoformat(), TARGET_START.isoformat()],
        "workbook_end_exclusive": {code: end.isoformat() for code, end in WORKBOOK_END.items()},
        "time_contract": TIME_CONTRACT,
    }


def _validate_acquisition(acquisition, source):
    _keys(acquisition, ["source_url", "retrieved_at_utc", "http_status", "http_headers", "parent_sha256",
                        "parent_byte_size", "saved_metadata_sha256"])
    if acquisition["parent_sha256"] != source.sha256:
        raise EIAInputError("parent_hash", "Acquisition disagrees with the frozen parent hash.", source.name)
    _positive(acquisition["parent_byte_size"])
    try:
        instant = datetime.fromisoformat(acquisition["retrieved_at_utc"])
    except (TypeError, ValueError) as error:
        raise EIAInputError("retrieval_invalid", "Saved retrieval time is invalid.", source.name) from error
    headers = acquisition["http_headers"]
    if (acquisition["source_url"] != source.url or type(acquisition["http_status"]) is not int
            or acquisition["http_status"] != 200
            or instant.utcoffset() != timedelta(0) or not isinstance(headers, dict)
            or not set(headers).issubset(PUBLIC_HEADERS)
            or any(value is not None and not isinstance(value, str) for value in headers.values())):
        raise EIAInputError("retrieval_invalid", "Expected saved public EIA acquisition evidence.", source.name)
    if acquisition["saved_metadata_sha256"] != source.metadata_sha256:
        raise EIAInputError("retrieval_invalid", "Saved acquisition metadata differs from the frozen evidence.", source.name)


def _read_acquisition(directory, source):
    raw = (directory / f"{source.name}.metadata.json").read_bytes()
    metadata = _json(raw)
    if not isinstance(metadata, dict) or not isinstance(metadata.get("headers"), dict):
        raise EIAInputError("retrieval_invalid", "Saved acquisition metadata must include response headers.", source.name)
    acquisition = {"source_url": metadata.get("url"), "retrieved_at_utc": metadata.get("retrieved_at_utc"),
                   "parent_sha256": metadata.get("sha256"), "parent_byte_size": metadata.get("bytes"),
                   "http_status": metadata.get("http_status"), "saved_metadata_sha256": sha256(raw),
                   "http_headers": {key: value for key, value in metadata["headers"].items() if key in PUBLIC_HEADERS}}
    _validate_acquisition(acquisition, source)
    return acquisition


def _check_parent(source, acquisition, digest, size):
    if digest != source.sha256:
        raise EIAInputError("parent_hash", "Parent bytes changed. Exact rebuild stopped.", source.name)
    if size != acquisition["parent_byte_size"]:
        raise EIAInputError("retrieval_invalid", "Saved acquisition size disagrees with the parent.", source.name)


def _artifact(stored, raw):
    return {"sha256": sha256(stored), "byte_size": len(stored),
            "uncompressed_sha256": sha256(raw), "uncompressed_byte_size": len(raw)}


def _write_artifact(directory, name, raw):
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, compresslevel=6, mtime=0) as stream:
        stream.write(raw)
    stored = buffer.getvalue()
    (directory / name).write_bytes(stored)
    return _artifact(stored, raw)


def _read_artifact(directory, name, identity):
    _keys(identity, ["sha256", "byte_size", "uncompressed_sha256", "uncompressed_byte_size"])
    _hash(identity["sha256"])
    _hash(identity["uncompressed_sha256"])
    _positive(identity["byte_size"])
    raw_size = identity["uncompressed_byte_size"]
    if type(raw_size) is not int or raw_size < 0:
        raise EIAInputError("artifact_hash", "Invalid uncompressed size.", name)
    stored = (directory / name).read_bytes()
    if len(stored) != identity["byte_size"] or sha256(stored) != identity["sha256"]:
        raise EIAInputError("artifact_hash", "Stored artifact bytes differ from the manifest.", name)
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(stored)) as stream:
            raw = stream.read(raw_size + 1)
    except (OSError, EOFError, OverflowError, zlib.error) as error:
        raise EIAInputError("gzip_invalid", "Stored artifact is not valid gzip.", name) from error
    if len(raw) != raw_size or sha256(raw) != identity["uncompressed_sha256"]:
        raise EIAInputError("artifact_hash", "Uncompressed artifact bytes differ from the manifest.", name)
    return raw


def _counts(observations):
    counter = Counter(("warmup" if hour < TARGET_START else "target", authority) for authority, hour in observations)
    return {period: {code: counter[period, code] for code in AUTHORITIES} for period in ("target", "warmup")}


def _csv_hour(fields, time_column, locator):
    try:
        return interval_start(fields[time_column])
    except EIAInputError as error:
        raise EIAInputError(error.code, str(error), locator) from error


def _csv_columns(header):
    return header.index("Balancing Authority"), header.index("UTC Time at End of Hour")


def _build_csv(path, destination, source, acquisition):
    digest = hashlib.sha256()
    extract = io.BytesIO()
    locator_table = io.StringIO(newline="")
    writer = csv.writer(locator_table, lineterminator="\n")
    writer.writerow(CSV_LOCATOR_HEADER)
    observations = []
    with path.open("rb") as stream:
        records = csv_records(stream, digest)
        _, header, header_bytes, *_ = _first(records, CSV_CONTRACTS[source.family])
        reporter_column, time_column = _csv_columns(header)
        extract.write(header_bytes)
        for ordinal, fields, raw, first_line, last_line in records:
            locator = f"{source.name}:record:{ordinal}"
            if len(fields) != len(header):
                raise EIAInputError("csv_width", "CSV row width differs from its header.", locator)
            reporter = fields[reporter_column]
            if reporter not in AUTHORITIES:
                continue
            hour = _csv_hour(fields, time_column, locator)
            if TARGET_START <= hour < TARGET_END:
                extract.write(raw)
                writer.writerow((len(observations) + 2, ordinal, first_line, last_line))
                observations.append((reporter, hour))
        _check_parent(source, acquisition, digest.hexdigest(), stream.tell())
    return {
        "format": {"contract": CSV_CONTRACT, "header": header}, "rows": _counts(observations),
        "artifacts": {source.extract_name: _write_artifact(destination, source.extract_name, extract.getvalue()),
                      source.locator_name: _write_artifact(destination, source.locator_name,
                                                          locator_table.getvalue().encode("ascii"))},
    }


def _workbook_observations(rows, source, layout, *, source_rows=None, source_fields=(), include_ba=False):
    _keys(layout, ["contract", "sheet", "epoch", "columns"])
    if (layout["contract"] != WORKBOOK_CONTRACT or layout["sheet"] != HOURLY_SHEET
            or not isinstance(layout["epoch"], str) or layout["epoch"] not in EPOCHS):
        raise EIAInputError("workbook_header", "Unsupported workbook layout.", source.name)
    columns = validate_columns(layout["columns"])
    if set(source_fields).difference(columns):
        raise EIAInputError("workbook_header", "Worksheet header is missing a reported study field.", source.name)
    column_order = {ref: index for index, (ref, _) in enumerate(layout["columns"])}
    previous_row = 1
    for record in rows:
        _keys(record, ["row", "cells"])
        number = record["row"]
        cells = record["cells"]
        locator = f"{source.name}:{HOURLY_SHEET}:row:{number}"
        if (type(number) is not int or not previous_row < number <= 1048576 or not isinstance(cells, dict)
                or any(ref not in column_order or (value is not None and not isinstance(value, str))
                       for ref, value in cells.items())
                or list(cells) != sorted(cells, key=column_order.__getitem__)):
            raise EIAInputError("mapping_invalid", "Workbook row or cell locators are malformed.", locator)
        previous_row = number
        hour = workbook_interval_start(cells.get(columns["UTC time"]), layout["epoch"], locator)
        if cells.get(columns["BA"]) != source.authority or not WARMUP_START <= hour < WORKBOOK_END[source.authority]:
            raise EIAInputError("scope_invalid", "Workbook row falls outside the declared supplement.", locator)
        if source_rows is not None:
            fields = ("BA", "UTC time", *source_fields) if include_ba else ("UTC time", *source_fields)
            source_rows.append(StudyDemandRow(
                source.authority, hour, locator,
                {"source_file": source.name, "worksheet": HOURLY_SHEET, "row": str(number),
                 "cells": {field: f"{columns[field]}{number}" for field in fields}},
                {**{field: cells.get(columns[field]) for field in fields}, "cells": cells},
            ))
        yield source.authority, hour


def _build_workbook(path, destination, source, acquisition):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        _check_parent(source, acquisition, digest, stream.tell())
        layout, rows = extract_hourly_workbook(stream, source.authority, WARMUP_START, WORKBOOK_END[source.authority])
    layout["contract"] = WORKBOOK_CONTRACT
    counts = _counts(_workbook_observations(rows, source, layout))
    raw = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    return {"format": layout, "rows": counts,
            "artifacts": {source.extract_name: _write_artifact(destination, source.extract_name, raw)}}


def _verify_csv(source, layout, raw, mappings, *, source_rows=None, source_fields=(),
                payload_columns=None, include_raw_row_sha256=False, validate_bilateral_counterparties=False):
    _keys(layout, ["contract", "header"])
    if layout["contract"] != CSV_CONTRACT:
        raise EIAInputError("csv_header", "Unsupported CSV contract.", source.name)
    records = csv_records(io.BytesIO(raw))
    _, header, _, _, header_last_line = _first(records, CSV_CONTRACTS[source.family])
    if header != layout["header"]:
        raise EIAInputError("csv_header", "Extract header differs from the manifest.", source.name)
    if set(source_fields).difference(header):
        raise EIAInputError("csv_header", "Extract header is missing a reported study field.", source.name)
    if payload_columns is not None and set(payload_columns).difference(header):
        raise EIAInputError("csv_header", "Extract header is missing a reported study field.", source.name)
    reporter_column, time_column = _csv_columns(header)
    counterparty_column = header.index(COUNTERPARTY_COLUMN) if validate_bilateral_counterparties else None
    mapping_rows = csv_records(io.BytesIO(mappings))
    first = next(mapping_rows, None)
    if first is None or tuple(first[1]) != CSV_LOCATOR_HEADER:
        raise EIAInputError("mapping_invalid", "Extract locator header is invalid.", source.name)
    previous_record = 1
    previous_line = header_last_line
    for record, mapping in zip_longest(records, mapping_rows):
        if record is None or mapping is None:
            raise EIAInputError("mapping_invalid", "Extract rows and locator rows differ in count.", source.name)
        ordinal, fields, raw_bytes, first_line, last_line = record
        locator = f"{source.name}:extract-record:{ordinal}"
        try:
            extract_record, parent_record, parent_start, parent_end = (int(part) for part in mapping[1])
        except ValueError as error:
            raise EIAInputError("mapping_invalid", "Locator requires four integers.", locator) from error
        if (extract_record != ordinal or parent_record <= previous_record or parent_start <= previous_line
                or parent_start - previous_line < parent_record - previous_record
                or parent_end - parent_start != last_line - first_line):
            raise EIAInputError("mapping_invalid", "Original record or line spans are incoherent.", locator)
        previous_record, previous_line = parent_record, parent_end
        if len(fields) != len(header):
            raise EIAInputError("csv_width", "CSV row width differs from its header.", locator)
        reporter = fields[reporter_column]
        hour = _csv_hour(fields, time_column, locator)
        if reporter not in AUTHORITIES or not TARGET_START <= hour < TARGET_END:
            raise EIAInputError("scope_invalid", "CSV row falls outside the declared study scope.", locator)
        if validate_bilateral_counterparties and fields[counterparty_column] not in BILATERAL_COUNTERPARTIES[reporter]:
            raise EIAInputError("scope_invalid", "Counterparty is outside the declared study roster.", locator)
        if source_rows is not None:
            row_dict = dict(zip(header, fields, strict=True))
            payload = {col: row_dict[col] for col in payload_columns} if payload_columns is not None else row_dict
            original_locator = {
                "source_file": source.name, "extract_record": str(ordinal), "parent_record": str(parent_record),
                "parent_line_start": str(parent_start), "parent_line_end": str(parent_end),
            }
            if include_raw_row_sha256:
                original_locator["raw_row_sha256"] = sha256(raw_bytes)
            source_rows.append(StudyDemandRow(reporter, hour, locator, original_locator, payload))
        yield reporter, hour


def verify_eia_study(directory):
    """Check the package and recalculate counts using only the frozen files."""
    return _verify_study(directory)


def read_eia_study_demand(directory):
    """Collect verified BALANCE and workbook rows for D/DF."""
    return read_eia_study_sources(directory, DEMAND_FIELDS)


def read_eia_study_generation(directory):
    """Collect verified BALANCE and workbook rows for reported NG."""
    return read_eia_study_sources(directory, GENERATION_FIELDS)


def read_eia_study_total_interchange(directory):
    """Collect verified TI rows with projected BALANCE payloads and raw-row hashes."""
    sources = []
    summary = _verify_study(
        directory,
        source_fields=TOTAL_INTERCHANGE_FIELDS,
        collected_sources=sources,
        payload_columns={"BALANCE": TI_BALANCE_PAYLOAD_COLUMNS},
        include_raw_row_sha256={"BALANCE": True},
    )
    return summary, sources


def read_eia_study_bilateral(directory):
    """Collect verified INTERCHANGE CSV and workbook rows across all 23 counterparties."""
    sources = []
    summary = _verify_study(
        directory,
        source_fields=BILATERAL_CSV_FIELDS,
        collected_sources=sources,
        workbook_fields_by_authority=BILATERAL_COUNTERPARTIES,
        include_workbook_ba=True,
        validate_bilateral_counterparties=True,
    )
    return summary, sources


def read_eia_study_sources(directory, fields):
    """Collect verified evidence for the requested fields by source family."""
    sources = []
    summary = _verify_study(directory, source_fields=fields, collected_sources=sources)
    return summary, sources


def _verify_study(directory, *, source_fields=None, collected_sources=None, payload_columns=None,
                  include_raw_row_sha256=None, workbook_fields_by_authority=None,
                  include_workbook_ba=False, validate_bilateral_counterparties=False):
    directory = Path(directory)
    try:
        manifest_bytes = (directory / MANIFEST_NAME).read_bytes()
        manifest = _json(manifest_bytes)
        _keys(manifest, ["schema_version", "scope", "sources"])
        if manifest["schema_version"] != SCHEMA_VERSION or manifest["scope"] != _scope():
            raise EIAInputError("schema_invalid", "Unsupported EIA study manifest or scope.")
        _keys(manifest["sources"], [source.name for source in PARENTS])
        row_counts = {}
        represented_balance_hours = set()
        package_size = len(manifest_bytes)
        for source in PARENTS:
            entry = manifest["sources"][source.name]
            _keys(entry, ["family", "acquisition", "format", "rows", "artifacts"])
            if entry["family"] != source.family:
                raise EIAInputError("schema_invalid", "Manifest source family is invalid.", source.name)
            _validate_acquisition(entry["acquisition"], source)
            names = [source.extract_name] if source.authority else [source.extract_name, source.locator_name]
            _keys(entry["artifacts"], names)
            artifacts = [_read_artifact(directory, name, entry["artifacts"][name]) for name in names]
            package_size += sum(entry["artifacts"][name]["byte_size"] for name in names)
            if source.authority and workbook_fields_by_authority is not None:
                row_fields = workbook_fields_by_authority[source.authority]
                source_rows = []
            else:
                fields = source_fields.get(source.family) if source_fields is not None else None
                source_rows = [] if fields is not None else None
                row_fields = fields.values() if fields is not None else ()
            if source.authority:
                rows = (_json(line) for line in io.BytesIO(artifacts[0]))
                observations = list(_workbook_observations(
                    rows, source, entry["format"], source_rows=source_rows,
                    source_fields=row_fields, include_ba=include_workbook_ba,
                ))
            else:
                observations = list(_verify_csv(
                    source, entry["format"], *artifacts, source_rows=source_rows, source_fields=row_fields,
                    payload_columns=(payload_columns or {}).get(source.family),
                    include_raw_row_sha256=bool((include_raw_row_sha256 or {}).get(source.family)),
                    validate_bilateral_counterparties=validate_bilateral_counterparties and source.family == "INTERCHANGE",
                ))
            observed_counts = _counts(observations)
            if json_bytes(entry["rows"]) != json_bytes(observed_counts):
                raise EIAInputError("count_invalid", "Manifest row counts differ from extract counts.", source.name)
            row_counts[source.name] = observed_counts
            if source.family != "INTERCHANGE":
                represented_balance_hours.update(observations)
            if source_rows is not None:
                collected_sources.append(StudyDemandSource(source, entry, source_rows))
    except OSError as error:
        raise EIAInputError("input_unreadable", "Study manifest or artifact could not be read.") from error
    return {"manifest_sha256": sha256(manifest_bytes), "package_bytes": package_size, "source_rows": row_counts,
            "expected_authority_hours": {"target": (TARGET_END - TARGET_START) // timedelta(hours=1) * len(AUTHORITIES),
                                         "warmup": (TARGET_START - WARMUP_START) // timedelta(hours=1) * len(AUTHORITIES)},
            "represented_balance_hours": _counts(represented_balance_hours)}


def _publish(staged, destination):
    if not destination.exists():
        try:
            staged.rename(destination)
            return
        except OSError:
            if not destination.exists():
                raise
    for file in staged.iterdir():
        target = destination / file.name
        if not target.is_file() or target.read_bytes() != file.read_bytes():
            raise EIAInputError("output_conflict", "Existing package is incomplete or differs.", file.name)


def build_eia_study(source_dir, output_dir):
    """Build a checked package from original, hash-matching acquisition bytes."""
    directory, destination = Path(source_dir), Path(output_dir)
    acquisitions = {}
    try:
        for source in PARENTS:
            acquisitions[source.name] = _read_acquisition(directory, source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as temporary:
            staged = Path(temporary) / "package"
            staged.mkdir()
            entries = {}
            for source in PARENTS:
                acquisition = acquisitions[source.name]
                build = _build_workbook if source.authority else _build_csv
                entry = build(directory / source.name, staged, source, acquisition)
                entries[source.name] = {"family": source.family, "acquisition": acquisition, **entry}
            manifest = {"schema_version": SCHEMA_VERSION, "scope": _scope(), "sources": entries}
            (staged / MANIFEST_NAME).write_bytes(json_bytes(manifest))
            summary = verify_eia_study(staged)
            _publish(staged, destination)
    except OSError as error:
        raise EIAInputError("build_io", "Study parents could not be read or output could not be published.") from error
    return summary
