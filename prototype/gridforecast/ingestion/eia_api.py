"""Authenticated EIA Open Data API v2 fetch-to-cache, verification, and offline import (ADR-0063)."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import gzip
import hashlib
import io
import json
from itertools import batched
import os
from pathlib import Path
import re
import time

from django.db import transaction
from django.utils import timezone

from gridforecast.models import (
    AggregateGenerationObservation,
    Authority,
    AuthorityHour,
    BilateralInterchangeObservation,
    DemandObservation,
    ImportRun,
    PreparationState,
    PublishedForecastObservation,
    QualityIssue,
    SeriesDefinition,
    SourceArtifact,
    SourceRecord,
    SourceRetrieval,
    TotalInterchangeObservation,
    FuelGenerationObservation,
)
from gridforecast.models.electricity import (
    EIA_API_VALUE_FIELD,
    FUEL_GENERATION_SOURCE_FIELDS,
    _parse_eia_api_interval_start,
)
from gridforecast.models.provenance import _raw_tree_valid

from .eia_csv import EIAInputError, json_bytes, sha256
from .eia_study_demand import DEVELOPMENT_PARSERS
from .electricity import CONFLICT_MESSAGE, MWValueError, parse_whole_mw
from .http_client import EIA_ALLOWED_HOSTS, HTTPClientError, fetch_https, redact_url, validate_https_url
from .identity import configuration_identity


EIA_API_BASE_URL = "https://api.eia.gov/v2/"
BUNDLE_SCHEMA_VERSION = "gridforecast-eia-api-v2-bundle-v1"
MANIFEST_NAME = "manifest.json"
DEFAULT_CACHE_ROOT = Path("data/api_cache")
PAGE_LENGTH = 5000
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
TIMESTAMP_CONVENTION = "EIA API v2 UTC hour ending (YYYY-MM-DDTHH); interval start = ending - 1 hour"
NUMERIC_CONTRACT = "whole-mw-adr0025-v1"
VALID_AUTHORITIES = ("SWPP", "MISO", "ERCO")
VALID_FAMILIES = ("region", "fuel", "interchange")
PARSER_VERSION = "1"
PARSERS = {
    "region": "eia930-api-v2-region",
    "fuel": "eia930-api-v2-fuel",
    "interchange": "eia930-api-v2-interchange",
}
VALID_FUEL_CODES = frozenset(product.removeprefix("FUEL_") for product in FUEL_GENERATION_SOURCE_FIELDS)
ACCEPTED_VALUE_UNITS = frozenset({"megawatthours"})
ONE_HOUR = timedelta(hours=1)
BATCH_SIZE = 2000
_REGION_TYPES = ("D", "DF", "NG", "TI")
_REGION_MODELS = {
    "D": (SeriesDefinition.Family.DEMAND, "D", DemandObservation, "EIA Form 930 reported demand (D), MW."),
    "DF": (
        SeriesDefinition.Family.PUBLISHED_FORECAST,
        "DF",
        PublishedForecastObservation,
        "EIA Form 930 archived published demand forecast (DF), MW; issue time unknown.",
    ),
    "NG": (
        SeriesDefinition.Family.AGGREGATE_GENERATION,
        "NG",
        AggregateGenerationObservation,
        "EIA Form 930 reported aggregate net generation (NG), MW.",
    ),
    "TI": (
        SeriesDefinition.Family.TOTAL_INTERCHANGE,
        "TI",
        TotalInterchangeObservation,
        "EIA Form 930 reported total interchange (TI), MW.",
    ),
}
_BILATERAL_DESCRIPTION = "Reported bilateral interchange"
_COUNTERPARTY_RE = re.compile(r"[A-Z0-9]{2,4}")
_DIGITS_RE = re.compile(r"[0-9]+")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class RouteSpec:
    family: str
    path: str
    product: str
    sort_columns: tuple[str, ...]


ROUTES = {
    "region": RouteSpec(
        family="region",
        path="electricity/rto/region-data/data/",
        product="EIA API v2 Form EIA-930 hourly region-data",
        sort_columns=("period", "respondent", "type"),
    ),
    "fuel": RouteSpec(
        family="fuel",
        path="electricity/rto/fuel-type-data/data/",
        product="EIA API v2 Form EIA-930 hourly fuel-type-data",
        sort_columns=("period", "respondent", "fueltype"),
    ),
    "interchange": RouteSpec(
        family="interchange",
        path="electricity/rto/interchange-data/data/",
        product="EIA API v2 Form EIA-930 hourly interchange-data",
        sort_columns=("period", "fromba", "toba"),
    ),
}


def parse_utc_hour_bound(value):
    """Parse an explicit aware UTC whole-hour ISO-8601 timestamp (e.g. 2025-07-07T00:00:00Z)."""
    if not isinstance(value, str) or not value.strip():
        raise EIAInputError("invalid_window", "Provide an explicit aware UTC whole-hour timestamp.")
    text = value.strip()
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00(?:Z|\+00:00)", text) is None:
        raise EIAInputError(
            "invalid_window",
            f"Timestamp {text!r} must use YYYY-MM-DDTHH:00:00Z whole-hour UTC format.",
        )
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise EIAInputError("invalid_window", f"Invalid UTC timestamp {text!r}.") from error
    return parsed.astimezone(UTC)


def format_utc_iso(instant):
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def eia_api_interval_start(period_str):
    """Convert EIA API v2 UTC hour-ending period (YYYY-MM-DDTHH) to interval start."""
    start = _parse_eia_api_interval_start(period_str)
    if start is None:
        raise EIAInputError("timestamp_invalid", f"Invalid EIA API v2 period {period_str!r}.")
    return start


def api_period_range_for_utc_window(start_utc, end_utc):
    """Map half-open interval starts [start_utc, end_utc) to inclusive API hour-ending bounds."""
    return (
        (start_utc + ONE_HOUR).strftime("%Y-%m-%dT%H"),
        (end_utc).strftime("%Y-%m-%dT%H"),
    )


def _normalize_authorities(authorities):
    items = tuple(authorities or VALID_AUTHORITIES)
    invalid = [code for code in items if code not in VALID_AUTHORITIES]
    if not items or invalid:
        raise EIAInputError("invalid_authority", f"Unsupported authorities {invalid or items}; choose from {VALID_AUTHORITIES}.")
    return tuple(code for code in VALID_AUTHORITIES if code in items)


def _normalize_families(families):
    items = tuple(families or VALID_FAMILIES)
    if "all" in items:
        if len(items) != 1:
            raise EIAInputError("invalid_family", "Specify either 'all' or explicit EIA API families.")
        return VALID_FAMILIES
    invalid = [name for name in items if name not in VALID_FAMILIES]
    if not items or invalid:
        raise EIAInputError("invalid_family", f"Unsupported EIA API families {invalid or items}; choose from {VALID_FAMILIES}.")
    return tuple(name for name in VALID_FAMILIES if name in items)


def _parse_json_strict(raw_bytes, *, numbers_as_strings=False):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError(f"Non-finite JSON constant: {value}")

    kwargs = {"object_pairs_hook": unique_keys, "parse_constant": reject_constant}
    if numbers_as_strings:
        kwargs["parse_int"] = str
        kwargs["parse_float"] = str
    try:
        return json.loads(raw_bytes.decode("utf-8"), **kwargs)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise EIAInputError("json_invalid", "EIA API payload must be valid UTF-8 finite JSON with unique keys.") from error


def _parse_json_exact_strings(raw_bytes):
    return _parse_json_strict(raw_bytes, numbers_as_strings=True)


def _parse_non_negative_int(value, label):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and _DIGITS_RE.fullmatch(value):
        return int(value)
    raise EIAInputError("schema_invalid", f"Expected non-negative integer for {label}.")


def _normalize_api_row(row, locator=""):
    if not isinstance(row, dict) or not row:
        raise EIAInputError("payload_invalid", "Each EIA API data row must be a non-empty JSON object.", locator)
    normalized = {}
    for key, value in row.items():
        if not isinstance(key, str) or not key:
            raise EIAInputError("payload_invalid", "EIA API row keys must be non-empty strings.", locator)
        if value is not None and not isinstance(value, str):
            raise EIAInputError(
                "payload_invalid",
                f"EIA API field {key!r} must be a scalar string or null.",
                locator,
            )
        normalized[key] = value
    if not _raw_tree_valid(normalized):
        raise EIAInputError("payload_invalid", "Normalized EIA API row failed raw tree validation.", locator)
    return normalized


def _compressed_bytes(data):
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", compresslevel=6, mtime=0, filename="") as handle:
        handle.write(data)
    return buffer.getvalue()


def _decompress_checked(gz_bytes, expected):
    if not isinstance(expected, dict) or set(expected) != {"sha256", "byte_size"}:
        raise EIAInputError("schema_invalid", "Invalid artifact identity dictionary.")
    if not isinstance(expected["sha256"], str) or not _SHA256_RE.fullmatch(expected["sha256"]):
        raise EIAInputError("schema_invalid", "Artifact digest must be lowercase SHA-256 hex.")
    if type(expected["byte_size"]) is not int or expected["byte_size"] <= 0 or expected["byte_size"] > MAX_BUNDLE_BYTES:
        raise EIAInputError("schema_invalid", "Artifact byte_size must be positive and bounded.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(gz_bytes)) as handle:
            raw = handle.read(expected["byte_size"] + 1)
    except (OSError, EOFError, ValueError) as error:
        raise EIAInputError("gzip_invalid", "Corrupt or truncated gzip page artifact.") from error
    if len(raw) != expected["byte_size"] or sha256(raw) != expected["sha256"]:
        raise EIAInputError("hash_mismatch", "Decompressed page bytes/hash do not match declared identity.")
    return raw


def _read_bundle_file(bundle_dir, name):
    if Path(name).name != name or name in ("", ".", "..") or "\\" in name:
        raise EIAInputError("file_membership", f"Invalid bundle filename {name!r}.")
    path = Path(bundle_dir) / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != Path(bundle_dir).resolve():
        raise EIAInputError("file_membership", f"Missing or unsafe bundle file {name!r}.")
    try:
        if path.stat().st_size > MAX_BUNDLE_BYTES:
            raise EIAInputError("size_limit", f"Bundle file {name!r} exceeds size limit.")
        data = path.read_bytes()
    except OSError as error:
        raise EIAInputError("input_unavailable", f"Cannot read bundle file {name!r}.") from error
    if len(data) > MAX_BUNDLE_BYTES:
        raise EIAInputError("size_limit", f"Bundle file {name!r} exceeds size limit.")
    return data


def _build_query_params(family, *, authorities, api_start, api_end, offset, api_key):
    spec = ROUTES[family]
    pairs = [
        ("api_key", api_key),
        ("frequency", "hourly"),
        ("data[0]", "value"),
        ("start", api_start),
        ("end", api_end),
        ("offset", str(offset)),
        ("length", str(PAGE_LENGTH)),
    ]
    if family in ("region", "fuel"):
        for code in authorities:
            pairs.append(("facets[respondent][]", code))
        if family == "region":
            for type_code in _REGION_TYPES:
                pairs.append(("facets[type][]", type_code))
    else:
        for code in authorities:
            pairs.append(("facets[fromba][]", code))
    for idx, column in enumerate(spec.sort_columns):
        pairs.append((f"sort[{idx}][column]", column))
        pairs.append((f"sort[{idx}][direction]", "asc"))
    return pairs


def _extract_eia_page(raw_bytes, *, expected_offset, family):
    payload = _parse_json_exact_strings(raw_bytes)
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        raise EIAInputError("schema_invalid", f"EIA API {family} page missing 'response' object.")
    body = payload["response"]
    total = _parse_non_negative_int(body.get("total"), "response.total")
    rows = body.get("data")
    if not isinstance(rows, list):
        raise EIAInputError("schema_invalid", f"EIA API {family} page missing 'response.data' list.")
    if len(rows) > PAGE_LENGTH:
        raise EIAInputError("pagination_error", f"EIA API {family} page exceeded PAGE_LENGTH={PAGE_LENGTH}.")
    if total > 0 and expected_offset < total and not rows:
        raise EIAInputError("pagination_error", f"EIA API {family} returned empty page at offset {expected_offset} of {total}.")
    return total, rows


def fetch_eia_api_bundle(
    *,
    start_utc,
    end_utc,
    authorities=VALID_AUTHORITIES,
    families=VALID_FAMILIES,
    output_dir,
    api_key=None,
    session=None,
    sleep_fn=time.sleep,
):
    """Fetch paginated EIA API v2 responses into a self-verifying local bundle directory."""
    start_dt = parse_utc_hour_bound(start_utc) if isinstance(start_utc, str) else start_utc.astimezone(UTC)
    end_dt = parse_utc_hour_bound(end_utc) if isinstance(end_utc, str) else end_utc.astimezone(UTC)
    if start_dt >= end_dt:
        raise EIAInputError("invalid_window", "start_utc must precede end_utc.")
    auths = _normalize_authorities(authorities)
    fams = _normalize_families(families)

    resolved_key = os.environ.get("EIA_API_KEY", "") if api_key is None else api_key
    if not isinstance(resolved_key, str) or not resolved_key.strip():
        raise EIAInputError(
            "missing_api_key",
            "Set EIA_API_KEY in the process environment before invoking fetch_eia_api.",
        )
    secret_values = (resolved_key.strip(),)

    out_path = Path(output_dir)
    if out_path.exists():
        raise EIAInputError("output_exists", f"Output directory already exists: {out_path}")
    out_path.mkdir(parents=True, exist_ok=False)

    api_start, api_end = api_period_range_for_utc_window(start_dt, end_dt)
    bundle_bytes = 0
    family_entries = {}

    for family in fams:
        spec = ROUTES[family]
        endpoint_url = f"{EIA_API_BASE_URL}{spec.path}"
        offset = 0
        expected_total = None
        received_total = 0
        pages = []
        page_index = 0

        while True:
            params = _build_query_params(
                family,
                authorities=auths,
                api_start=api_start,
                api_end=api_end,
                offset=offset,
                api_key=resolved_key.strip(),
            )
            try:
                resp = fetch_https(
                    endpoint_url,
                    allowed_hosts=EIA_ALLOWED_HOSTS,
                    params=params,
                    allow_redirects=False,
                    secret_values=secret_values,
                    session=session,
                    sleep_fn=sleep_fn,
                )
            except HTTPClientError as error:
                raise EIAInputError(error.code, str(error)) from error

            total, rows = _extract_eia_page(resp.body, expected_offset=offset, family=family)
            if expected_total is None:
                expected_total = total
            elif total != expected_total:
                raise EIAInputError(
                    "pagination_error",
                    f"EIA API {family} total changed mid-pagination ({expected_total} -> {total}).",
                )

            gz_bytes = _compressed_bytes(resp.body)
            bundle_bytes += len(gz_bytes)
            if bundle_bytes > MAX_BUNDLE_BYTES:
                raise EIAInputError("size_limit", "EIA API bundle exceeded 256 MiB limit.")

            page_filename = f"{family}_page_{page_index:04d}.json.gz"
            with (out_path / page_filename).open("xb") as handle:
                handle.write(gz_bytes)

            pages.append({
                "page_index": page_index,
                "filename": page_filename,
                "offset": offset,
                "limit": PAGE_LENGTH,
                "row_count": len(rows),
                "raw": {"sha256": resp.sha256, "byte_size": resp.byte_size},
                "stored": {"sha256": sha256(gz_bytes), "byte_size": len(gz_bytes)},
                "acquisition": {
                    "source_url": resp.source_url,
                    "final_url": resp.final_url,
                    "requested_at_utc": resp.requested_at_utc.isoformat(),
                    "completed_at_utc": resp.completed_at_utc.isoformat(),
                    "http_status": resp.http_status,
                    "http_headers": resp.http_headers,
                },
            })

            received_total += len(rows)
            if expected_total == 0 or received_total >= expected_total:
                break
            if not rows:
                raise EIAInputError("pagination_error", f"EIA API {family} pagination stalled before reaching total.")
            offset += len(rows)
            page_index += 1

        if received_total != expected_total:
            raise EIAInputError(
                "pagination_error",
                f"EIA API {family} received {received_total} rows, expected {expected_total}.",
            )

        family_entries[family] = {
            "route": spec.path,
            "product": spec.product,
            "parser_name": PARSERS[family],
            "parser_version": PARSER_VERSION,
            "reported_total": expected_total,
            "received_rows": received_total,
            "pages": pages,
        }

    manifest = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "window": {
            "start_utc": format_utc_iso(start_dt),
            "end_utc": format_utc_iso(end_dt),
            "api_period_start": api_start,
            "api_period_end": api_end,
        },
        "authorities": list(auths),
        "families": family_entries,
        "contracts": {
            "timestamp_convention": TIMESTAMP_CONVENTION,
            "numeric_contract": NUMERIC_CONTRACT,
            "source_value_field": EIA_API_VALUE_FIELD,
        },
    }
    manifest_bytes = json_bytes(manifest)
    manifest_text = manifest_bytes.decode("ascii")
    if "api_key" in manifest_text.lower() or resolved_key.strip() in manifest_text:
        raise EIAInputError("secret_leak", "Refusing to write manifest containing secret material.")
    with (out_path / MANIFEST_NAME).open("xb") as handle:
        handle.write(manifest_bytes)

    return {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "output_dir": str(out_path),
        "manifest_sha256": sha256(manifest_bytes),
        "window": manifest["window"],
        "authorities": list(auths),
        "families": {
            family: {"reported_total": entry["reported_total"], "pages": len(entry["pages"])}
            for family, entry in family_entries.items()
        },
    }


def verify_eia_api_bundle(bundle_dir):
    """Verify an EIA API v2 bundle directory completely offline."""
    directory = Path(bundle_dir)
    if not directory.is_dir():
        raise EIAInputError("input_unavailable", f"EIA API bundle directory does not exist: {directory}")

    manifest_bytes = _read_bundle_file(directory, MANIFEST_NAME)
    manifest_text = manifest_bytes.decode("utf-8", errors="replace")
    if "api_key" in manifest_text.lower():
        raise EIAInputError("secret_leak", "Manifest must not retain api_key query parameters or secrets.")
    manifest = _parse_json_strict(manifest_bytes, numbers_as_strings=False)

    expected_keys = {"schema_version", "window", "authorities", "families", "contracts"}
    if not isinstance(manifest, dict) or set(manifest) != expected_keys:
        raise EIAInputError("schema_invalid", "EIA API bundle manifest keys do not match schema.")
    if manifest["schema_version"] != BUNDLE_SCHEMA_VERSION:
        raise EIAInputError("schema_invalid", "Unsupported EIA API bundle schema_version.")

    window = manifest["window"]
    if not isinstance(window, dict):
        raise EIAInputError("schema_invalid", "Manifest window must be an object.")
    start_dt = parse_utc_hour_bound(window.get("start_utc"))
    end_dt = parse_utc_hour_bound(window.get("end_utc"))
    if start_dt >= end_dt:
        raise EIAInputError("invalid_window", "Manifest window start_utc must precede end_utc.")
    auths = _normalize_authorities(manifest["authorities"])

    families = manifest["families"]
    if not isinstance(families, dict) or not families:
        raise EIAInputError("schema_invalid", "Manifest families must be a non-empty object.")

    verified_pages = {}
    for family, entry in families.items():
        if family not in VALID_FAMILIES or not isinstance(entry, dict):
            raise EIAInputError("schema_invalid", f"Unsupported family entry {family!r} in manifest.")
        reported_total = _parse_non_negative_int(entry.get("reported_total"), f"{family}.reported_total")
        received_rows = _parse_non_negative_int(entry.get("received_rows"), f"{family}.received_rows")
        if reported_total != received_rows:
            raise EIAInputError("pagination_error", f"Manifest {family} received_rows disagrees with reported_total.")
        pages = entry.get("pages")
        if not isinstance(pages, list) or not pages:
            raise EIAInputError("schema_invalid", f"Manifest {family} pages must be a non-empty list.")

        total_rows = 0
        decoded_pages = []
        for idx, page in enumerate(pages):
            if not isinstance(page, dict):
                raise EIAInputError("schema_invalid", f"Page {idx} in {family} must be an object.")
            page_idx = _parse_non_negative_int(page.get("page_index"), "page_index")
            offset = _parse_non_negative_int(page.get("offset"), "offset")
            row_count = _parse_non_negative_int(page.get("row_count"), "row_count")
            if page_idx != idx or offset != total_rows:
                raise EIAInputError("pagination_error", f"Non-contiguous page index/offset in {family}.")

            acq = page.get("acquisition")
            if not isinstance(acq, dict) or _parse_non_negative_int(acq.get("http_status"), "http_status") != 200:
                raise EIAInputError("acquisition_invalid", f"Page {idx} acquisition must record HTTP 200.")
            for url_key in ("source_url", "final_url"):
                raw_url = acq.get(url_key)
                try:
                    validate_https_url(raw_url, allowed_hosts=EIA_ALLOWED_HOSTS)
                except HTTPClientError as error:
                    raise EIAInputError("acquisition_invalid", str(error)) from error
                if redact_url(raw_url) != raw_url:
                    raise EIAInputError("secret_leak", f"Page {idx} {url_key} contains disallowed secret parameter.")

            stored = page.get("stored")
            raw_meta = page.get("raw")
            if not isinstance(stored, dict) or not isinstance(raw_meta, dict):
                raise EIAInputError("schema_invalid", "Page identity metadata missing.")
            stored_size = _parse_non_negative_int(stored.get("byte_size"), "stored.byte_size")
            raw_size = _parse_non_negative_int(raw_meta.get("byte_size"), "raw.byte_size")
            gz_bytes = _read_bundle_file(directory, page["filename"])
            if len(gz_bytes) != stored_size or sha256(gz_bytes) != stored.get("sha256"):
                raise EIAInputError("hash_mismatch", f"Stored gzip digest mismatch for {page['filename']}.")
            raw_bytes = _decompress_checked(gz_bytes, {"sha256": raw_meta.get("sha256"), "byte_size": raw_size})
            page_total, rows = _extract_eia_page(raw_bytes, expected_offset=offset, family=family)
            if page_total != reported_total or len(rows) != row_count:
                raise EIAInputError("pagination_error", f"Decoded page {page['filename']} disagrees with manifest counts.")
            total_rows += len(rows)
            decoded_pages.append((page, raw_bytes, rows))

        if total_rows != reported_total:
            raise EIAInputError("pagination_error", f"Decoded {family} rows ({total_rows}) != reported_total ({reported_total}).")
        verified_pages[family] = {
            "entry": entry,
            "pages": decoded_pages,
        }

    return {
        "directory": directory,
        "manifest": manifest,
        "manifest_identity": {"sha256": sha256(manifest_bytes), "byte_size": len(manifest_bytes)},
        "start_utc": start_dt,
        "end_utc": end_dt,
        "authorities": auths,
        "families": verified_pages,
    }


def _save(instance):
    instance.full_clean()
    instance.save()
    return instance


def _reject_incompatible_database():
    if ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists():
        raise EIAInputError(
            "development_database",
            "Refusing API import into a legacy development-slice database.",
        )
    if PreparationState.objects.exists():
        raise EIAInputError(
            "prepared_study_database",
            "Refusing API import into a prepared review_demo study database; use a separate database.",
        )


def _ensure_artifact(identity_dict, path, base_dir, *, create=True):
    artifact = SourceArtifact.objects.filter(sha256=identity_dict["sha256"]).first()
    if artifact is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained SourceArtifact is absent.")
        storage = ""
        if path is not None and base_dir is not None:
            resolved = Path(path).resolve()
            base_resolved = Path(base_dir).resolve()
            if resolved.is_relative_to(base_resolved):
                storage = resolved.relative_to(base_resolved).as_posix()
        return _save(
            SourceArtifact(
                sha256=identity_dict["sha256"],
                byte_size=identity_dict["byte_size"],
                storage_path=storage,
            )
        )
    if artifact.byte_size != identity_dict["byte_size"]:
        raise EIAInputError("provenance_conflict", "Retained SourceArtifact byte_size disagrees with bundle.")
    artifact.full_clean()
    return artifact


def _ensure_retrieval(artifact, *, source_url, retrieved_at, product, evidence, create=True):
    key = {"artifact": artifact, "source_url": source_url, "retrieved_at": retrieved_at}
    existing = SourceRetrieval.objects.filter(**key).first()
    if existing is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained SourceRetrieval is absent.")
        return _save(
            SourceRetrieval(
                **key,
                product=product,
                timestamp_convention=TIMESTAMP_CONVENTION,
                evidence=evidence,
            )
        )
    existing.full_clean()
    if (
        existing.product != product
        or existing.timestamp_convention != TIMESTAMP_CONVENTION
        or json_bytes(existing.evidence) != json_bytes(evidence)
    ):
        raise EIAInputError("provenance_conflict", "Retained SourceRetrieval metadata disagrees with bundle.")
    return existing


def _ensure_spine(authorities, start_dt, end_dt):
    auth_map = {}
    hours = {}
    hour_count = int((end_dt - start_dt).total_seconds() // 3600)
    expected_starts = [start_dt + idx * ONE_HOUR for idx in range(hour_count)]
    for code in authorities:
        clock = Authority.OperatingClock.FIXED_EST if code == Authority.Code.MISO else Authority.OperatingClock.CENTRAL
        auth = Authority.objects.filter(code=code).first()
        if auth is None:
            auth = _save(Authority(code=code, name=Authority.Code(code).label, operating_clock=clock))
        else:
            auth.full_clean()
        auth_map[code] = auth
        existing = dict(
            AuthorityHour.objects.filter(
                authority=auth,
                interval_start_utc__gte=start_dt,
                interval_start_utc__lt=end_dt,
            ).values_list("interval_start_utc", "pk")
        )
        missing = [
            AuthorityHour(authority=auth, interval_start_utc=instant)
            for instant in expected_starts
            if instant not in existing
        ]
        for instance in missing:
            instance.full_clean()
        if missing:
            AuthorityHour.objects.bulk_create(missing, batch_size=BATCH_SIZE)
            existing = dict(
                AuthorityHour.objects.filter(
                    authority=auth,
                    interval_start_utc__gte=start_dt,
                    interval_start_utc__lt=end_dt,
                ).values_list("interval_start_utc", "pk")
            )
        hours[code] = existing
    return auth_map, hours


def _ensure_series(authority, family, product, description, *, counterparty=""):
    key = dict(authority=authority, family=family, product=product, counterparty_code=counterparty)
    series = SeriesDefinition.objects.filter(**key).first()
    if series is None:
        return _save(SeriesDefinition(**key, units="MW", description=description))
    if series.units != "MW" or series.description != description:
        raise EIAInputError("definition_conflict", f"Existing SeriesDefinition conflicts for {authority.code} {product}.")
    series.full_clean()
    return series


def _row_specs_for_family(family, row, *, auth_map, start_dt, end_dt, series_cache, locator):
    normalized = _normalize_api_row(row, locator)
    units = normalized.get("value-units")
    if units is not None and units not in ACCEPTED_VALUE_UNITS:
        raise EIAInputError("unsupported_units", f"Unexpected value-units {units!r} in EIA API row.", locator)
    interval = eia_api_interval_start(normalized.get("period"))
    if not start_dt <= interval < end_dt:
        raise EIAInputError("out_of_window", f"Row period {normalized.get('period')!r} falls outside bundle window.", locator)

    if family == "region":
        reporter = normalized.get("respondent")
        type_code = normalized.get("type")
        if reporter not in auth_map:
            raise EIAInputError("payload_invalid", f"Unexpected respondent {reporter!r}.", locator)
        if type_code not in _REGION_MODELS:
            raise EIAInputError("payload_invalid", f"Unexpected region-data type {type_code!r}.", locator)
        ser_family, product, model, description = _REGION_MODELS[type_code]
        cache_key = (reporter, ser_family, product, "")
        series = series_cache.get(cache_key)
        if series is None:
            series = _ensure_series(auth_map[reporter], ser_family, product, description)
            series_cache[cache_key] = series
        return normalized, reporter, interval, series, model

    if family == "fuel":
        reporter = normalized.get("respondent")
        fuel_code = normalized.get("fueltype")
        if reporter not in auth_map:
            raise EIAInputError("payload_invalid", f"Unexpected respondent {reporter!r}.", locator)
        if fuel_code not in VALID_FUEL_CODES:
            raise EIAInputError("unsupported_fuel_code", f"Unmapped EIA fueltype {fuel_code!r}.", locator)
        product = f"FUEL_{fuel_code}"
        balance_field, _ = FUEL_GENERATION_SOURCE_FIELDS[product]
        description = f"EIA Form 930 reported {balance_field}, MW."
        cache_key = (reporter, SeriesDefinition.Family.FUEL_GENERATION, product, "")
        series = series_cache.get(cache_key)
        if series is None:
            series = _ensure_series(auth_map[reporter], SeriesDefinition.Family.FUEL_GENERATION, product, description)
            series_cache[cache_key] = series
        return normalized, reporter, interval, series, FuelGenerationObservation

    reporter = normalized.get("fromba")
    counterparty = normalized.get("toba")
    if reporter not in auth_map:
        raise EIAInputError("payload_invalid", f"Unexpected fromba {reporter!r}.", locator)
    if not isinstance(counterparty, str) or not _COUNTERPARTY_RE.fullmatch(counterparty) or counterparty == reporter:
        raise EIAInputError("payload_invalid", f"Invalid bilateral toba counterparty {counterparty!r}.", locator)
    cache_key = (reporter, SeriesDefinition.Family.BILATERAL_INTERCHANGE, "BI", counterparty)
    series = series_cache.get(cache_key)
    if series is None:
        series = _ensure_series(
            auth_map[reporter],
            SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            "BI",
            _BILATERAL_DESCRIPTION,
            counterparty=counterparty,
        )
        series_cache[cache_key] = series
    return normalized, reporter, interval, series, BilateralInterchangeObservation


def _import_family(bundle, family, *, base_dir):
    entry = bundle["families"][family]["entry"]
    pages = bundle["families"][family]["pages"]

    config = {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "manifest_sha256": bundle["manifest_identity"]["sha256"],
        "family": family,
        "window": bundle["manifest"]["window"],
        "authorities": list(bundle["authorities"]),
        "page_raw_sha256s": [page["raw"]["sha256"] for page, _, _ in pages],
        "contracts": bundle["manifest"]["contracts"],
    }
    _, config_sha = configuration_identity(config)
    parser_name = PARSERS[family]

    existing_manifest_art = SourceArtifact.objects.filter(sha256=bundle["manifest_identity"]["sha256"]).first()
    existing_run = (
        ImportRun.objects.filter(
            artifact=existing_manifest_art,
            parser_name=parser_name,
            parser_version=PARSER_VERSION,
            configuration_sha256=config_sha,
        ).first()
        if existing_manifest_art is not None
        else None
    )
    create_provenance = existing_run is None
    manifest_art = _ensure_artifact(
        bundle["manifest_identity"],
        bundle["directory"] / MANIFEST_NAME,
        base_dir,
        create=create_provenance,
    )

    for page, _raw_bytes, _rows in pages:
        raw_id = {"sha256": page["raw"]["sha256"], "byte_size": int(page["raw"]["byte_size"])}
        stored_id = {"sha256": page["stored"]["sha256"], "byte_size": int(page["stored"]["byte_size"])}
        _ensure_artifact(stored_id, bundle["directory"] / page["filename"], base_dir, create=create_provenance)
        page_art = _ensure_artifact(raw_id, None, base_dir, create=create_provenance)
        acq = page["acquisition"]
        _ensure_retrieval(
            page_art,
            source_url=acq["source_url"],
            retrieved_at=datetime.fromisoformat(acq["completed_at_utc"]),
            product=entry["product"],
            evidence={
                "final_url": acq["final_url"],
                "requested_at_utc": acq["requested_at_utc"],
                "completed_at_utc": acq["completed_at_utc"],
                "http_status": acq["http_status"],
                "http_headers": acq["http_headers"],
                "offset": page["offset"],
                "row_count": page["row_count"],
                "stored_gz_sha256": page["stored"]["sha256"],
            },
            create=create_provenance,
        )

    if existing_run is not None:
        if existing_run.status != ImportRun.Status.SUCCEEDED:
            raise EIAInputError("incomplete_import", f"Existing {parser_name} ImportRun is {existing_run.status}.")
        existing_run.full_clean()
        summary = dict(existing_run.validation_summary)
        actual_records = SourceRecord.objects.filter(import_run=existing_run).count()
        actual_issues = QualityIssue.objects.filter(source_record__import_run=existing_run).count()
        family_models = (
            (DemandObservation, PublishedForecastObservation, AggregateGenerationObservation, TotalInterchangeObservation)
            if family == "region"
            else (FuelGenerationObservation,)
            if family == "fuel"
            else (BilateralInterchangeObservation,)
        )
        actual_candidates = sum(
            model.objects.filter(source_record__import_run=existing_run).count()
            for model in family_models
        )
        expected_candidates = sum(summary.get("candidate_counts", {}).values())
        if (
            actual_records != existing_run.record_count
            or actual_records != summary.get("source_record_count")
            or actual_issues != summary.get("quality_issue_count")
            or actual_candidates != expected_candidates
        ):
            raise EIAInputError("reuse_corrupt", f"Retained {parser_name} counts disagree with ImportRun summary.")
        return dict(summary, reused=True)

    auth_map, hours_by_auth = _ensure_spine(bundle["authorities"], bundle["start_utc"], bundle["end_utc"])
    series_cache = {}
    parsed_items = []
    source_records = []

    run = _save(
        ImportRun(
            artifact=manifest_art,
            parser_name=parser_name,
            parser_version=PARSER_VERSION,
            configuration=config,
            configuration_sha256=config_sha,
            status=ImportRun.Status.PENDING,
            started_at=timezone.now(),
            record_count=0,
            validation_summary={},
        )
    )

    for page, _raw_bytes, rows in pages:
        page_idx = int(page["page_index"])
        page_sha = page["raw"]["sha256"]
        for row_idx, row in enumerate(rows):
            locator = f"{parser_name}:page:{page_idx}:row:{row_idx}"
            normalized, reporter, interval, series, model = _row_specs_for_family(
                family,
                row,
                auth_map=auth_map,
                start_dt=bundle["start_utc"],
                end_dt=bundle["end_utc"],
                series_cache=series_cache,
                locator=locator,
            )
            hour_id = hours_by_auth[reporter][interval]
            raw_row_sha = sha256(json_bytes(normalized))
            original_locator = {
                "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
                "family": family,
                "page_index": str(page_idx),
                "page_filename": page["filename"],
                "page_raw_sha256": page_sha,
                "row_index": str(row_idx),
                "raw_row_sha256": raw_row_sha,
            }
            record = SourceRecord(
                import_run=run,
                locator=locator,
                raw_payload=normalized,
                original_locator=original_locator,
            )
            source_records.append(record)
            parsed_items.append((record, normalized, series, hour_id, model))

    for batch in batched(source_records, BATCH_SIZE):
        SourceRecord.objects.bulk_create(batch)

    models_in_family = {item[4] for item in parsed_items}
    existing_values = defaultdict(set)
    for model in models_in_family:
        for sid, hid, val in model.objects.filter(
            source_record__import_run__status=ImportRun.Status.SUCCEEDED,
            authority_hour__interval_start_utc__gte=bundle["start_utc"],
            authority_hour__interval_start_utc__lt=bundle["end_utc"],
        ).values_list("series_id", "authority_hour_id", "value_mw"):
            existing_values[sid, hid].add(val)

    candidates_by_model = defaultdict(list)
    issues = []
    candidate_counts = Counter()
    issue_counts = Counter()
    conflict_count = 0
    now = timezone.now()

    for record, normalized, series, hour_id, model in parsed_items:
        try:
            mw = parse_whole_mw(normalized.get(EIA_API_VALUE_FIELD))
        except MWValueError as error:
            issues.append(
                QualityIssue(
                    series_id=series.pk,
                    authority_hour_id=hour_id,
                    source_record_id=record.pk,
                    code=error.code,
                    message=f"{EIA_API_VALUE_FIELD}: {error}",
                    created_at=now,
                )
            )
            issue_counts[error.code] += 1
            continue

        seen = existing_values[series.pk, hour_id]
        if seen and any(prev != mw for prev in seen):
            issues.append(
                QualityIssue(
                    series_id=series.pk,
                    authority_hour_id=hour_id,
                    source_record_id=record.pk,
                    code=QualityIssue.Code.CONFLICT,
                    message=CONFLICT_MESSAGE,
                    created_at=now,
                )
            )
            issue_counts[QualityIssue.Code.CONFLICT] += 1
            conflict_count += 1
        seen.add(mw)

        candidates_by_model[model].append(
            model(
                series_id=series.pk,
                authority_hour_id=hour_id,
                source_record_id=record.pk,
                source_value_field=EIA_API_VALUE_FIELD,
                value_mw=mw,
            )
        )
        candidate_counts[series.product] += 1

    for model, rows_to_insert in candidates_by_model.items():
        for batch in batched(rows_to_insert, BATCH_SIZE):
            model.objects.bulk_create(batch)

    if issues:
        for batch in batched(issues, BATCH_SIZE):
            QualityIssue.objects.bulk_create(batch)

    summary = {
        "family": family,
        "parser_name": parser_name,
        "parser_version": PARSER_VERSION,
        "manifest_sha256": bundle["manifest_identity"]["sha256"],
        "window": bundle["manifest"]["window"],
        "authorities": list(bundle["authorities"]),
        "source_record_count": len(source_records),
        "candidate_counts": dict(sorted(candidate_counts.items())),
        "quality_issue_count": len(issues),
        "quality_issues_by_code": dict(sorted(issue_counts.items())),
        "conflict_count": conflict_count,
        "selection_decisions_created": 0,
    }
    run.status = ImportRun.Status.SUCCEEDED
    run.finished_at = timezone.now()
    run.record_count = len(source_records)
    run.validation_summary = summary
    run.full_clean()
    run.save()
    return dict(summary, reused=False)


def import_eia_api_bundle(bundle_dir, *, base_dir=None, families=None):
    """Verify and deterministically import an offline EIA API v2 bundle without selecting."""
    bundle = verify_eia_api_bundle(bundle_dir)
    selected_families = _normalize_families(families) if families is not None else tuple(
        name for name in VALID_FAMILIES if name in bundle["families"]
    )
    missing_families = [name for name in selected_families if name not in bundle["families"]]
    if missing_families:
        raise EIAInputError("missing_family", f"Requested families absent from bundle manifest: {missing_families}")

    results = {}
    with transaction.atomic():
        _reject_incompatible_database()
        for family in selected_families:
            results[family] = _import_family(bundle, family, base_dir=base_dir)
    return {
        "bundle_dir": str(bundle["directory"]),
        "manifest_sha256": bundle["manifest_identity"]["sha256"],
        "families": results,
        "reused": all(item["reused"] for item in results.values()),
    }
