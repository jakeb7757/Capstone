"""Explicit two-step selection review and approval for API-ingested EIA and NOAA data (ADR-0066)."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import hashlib
from itertools import batched
import json
from pathlib import Path
import re

from django.db import transaction
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.ingestion import eia_api, noaa_http
from gridforecast.ingestion.eia_study import AUTHORITIES
from gridforecast.ingestion.eia_study_demand import DEVELOPMENT_PARSERS
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import LOCATOR, PROJECTED_FIELDS_13, point
from gridforecast.ingestion.noaa_study import STATIONS_13, STUDY_CONTRACTS
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    AggregateGenerationObservation,
    Authority,
    AuthorityHour,
    BilateralInterchangeObservation,
    DemandObservation,
    FuelGenerationObservation,
    ImportRun,
    PreparationState,
    PublishedForecastObservation,
    QualityIssue,
    SelectionDecision,
    SeriesDefinition,
    SourceArtifact,
    SourceRecord,
    TotalInterchangeObservation,
    WeatherObservation,
    WeatherSelectionDecision,
    WeatherStation,
)
from gridforecast.models.provenance import _raw_tree_valid
from gridforecast.models.revisions import CANDIDATE_FIELDS, _valid_evidence_snapshot
from gridforecast.models.weather_review import EVIDENCE_SCHEMA
from gridforecast.study_demand_selection import (
    ABSENT,
    ALL_POINTERS,
    APPROVAL_BATCH_SIZE,
    BLANK,
    DISPOSITIONS,
    REJECTED,
    SELECT,
    UNREVIEWED_BLOCKED,
    _append_compact_selections,
    _classify_key,
    _verify_compact_history,
)
from gridforecast.weather_selection import (
    POLICY as WEATHER_POLICY,
    STUDY_DISPOSITIONS as NOAA_DISPOSITIONS,
    quality_diagnostics,
    ranked_proposal,
)


API_APPROVAL_MANIFEST_SCHEMA = "gridforecast-api-selection-approval-v1"
API_EIA_POLICY = "api-single-verified-candidate-and-declared-blanks-v1"
API_EIA_PARSERS = tuple(eia_api.PARSERS.values())
API_EIA_REGION_PARSER = eia_api.PARSERS["region"]
API_NOAA_PARSER = noaa_http.PARSER_NAME
API_EIA_STREAM_DOMAIN = b"gridforecast-api-eia-selection-stream-v1\n"
API_NOAA_STREAM_DOMAIN = b"gridforecast-api-noaa-selection-stream-v1\n"

_ALL_EIA_MODELS = (
    DemandObservation,
    PublishedForecastObservation,
    AggregateGenerationObservation,
    FuelGenerationObservation,
    TotalInterchangeObservation,
    BilateralInterchangeObservation,
)
_CORE_REQUIRED_REGION_PRODUCTS = ("D", "DF")
_PROJECTED_FIELDS_13_SET = frozenset(PROJECTED_FIELDS_13)
_LOCATOR_KEYS = frozenset((
    "parent_sha256", "parent_record", "physical_start", "physical_end", "extract_record", "raw_sha256",
))
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_DECIMAL_RE = re.compile(r"\A[0-9]{1,18}\Z")
_ONE_HOUR = timedelta(hours=1)
_NOAA_CONFIG_KEYS = frozenset((
    "bundle_schema_version", "window", "authority", "role", "icao", "station",
    "ncdc_station_id", "year", "parent_sha256", "locator_sha256",
    "homr_sha256", "homr_stored_sha256", "contracts",
))


class APISelectionError(ValueError):
    """Raised when API-ingested evidence cannot be reviewed, verified, or selected."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, code, message):
    if not condition:
        raise APISelectionError(code, message)


def _iso_z(instant):
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _canonical_update(hasher, payload):
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _reject_incompatible_database():
    _require(
        not ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists(),
        "development_database",
        "Refusing API selection against a legacy development-slice database.",
    )
    _require(
        not PreparationState.objects.exists(),
        "prepared_study_database",
        "Refusing API selection against a prepared review_demo study database; use a separate database.",
    )


def _parse_bound(value, label):
    if isinstance(value, datetime):
        _require(not is_naive(value), "invalid_window", f"{label} must be a timezone-aware datetime.")
        utc_dt = value.astimezone(UTC)
        _require(
            utc_dt.minute == 0 and utc_dt.second == 0 and utc_dt.microsecond == 0,
            "invalid_window",
            f"{label} must align on an exact whole UTC hour.",
        )
        return utc_dt
    try:
        return eia_api.parse_utc_hour_bound(value)
    except Exception as error:
        raise APISelectionError("invalid_window", str(error)) from error


def parse_window_bounds(start_utc, end_utc):
    """Validate explicit half-open UTC whole-hour bounds [start_utc, end_utc)."""
    start_dt = _parse_bound(start_utc, "start_utc")
    end_dt = _parse_bound(end_utc, "end_utc")
    _require(start_dt < end_dt, "invalid_window", "start_utc must precede end_utc.")
    return start_dt, end_dt


def _normalize_authorities(authorities):
    if authorities is None or authorities == "all":
        return AUTHORITIES
    if isinstance(authorities, str):
        items = tuple(part.strip() for part in authorities.split(",") if part.strip())
    else:
        items = tuple(authorities)
    invalid = [code for code in items if code not in AUTHORITIES]
    _require(
        bool(items) and not invalid,
        "invalid_authority",
        f"Unsupported authorities {invalid or items}; choose from {AUTHORITIES}.",
    )
    return tuple(code for code in AUTHORITIES if code in set(items))


def _expected_hours(start_dt, end_dt):
    total = int((end_dt - start_dt).total_seconds() // 3600)
    _require(total > 0, "invalid_window", "Selection window must contain at least one UTC hour.")
    return tuple(start_dt + i * _ONE_HOUR for i in range(total))


def _years_for_window(start_dt, end_dt):
    last_instant = end_dt - timedelta(microseconds=1)
    return tuple(range(start_dt.year, last_instant.year + 1))


def _evaluate_api_eia(start_dt, end_dt, authorities):
    """Evaluate all API-ingested EIA series over [start_dt, end_dt) using 5-state classification."""
    non_succeeded = list(
        ImportRun.objects.filter(parser_name__in=API_EIA_PARSERS)
        .exclude(status=ImportRun.Status.SUCCEEDED)
        .values_list("parser_name", "status")
    )
    _require(
        not non_succeeded,
        "import_not_succeeded",
        f"All API EIA ImportRuns must have status='succeeded'; found {non_succeeded[0]}." if non_succeeded else "",
    )
    api_runs = list(
        ImportRun.objects.filter(parser_name__in=API_EIA_PARSERS, status=ImportRun.Status.SUCCEEDED)
        .select_related("artifact")
        .order_by("pk")
    )
    _require(
        any(r.parser_name == API_EIA_REGION_PARSER for r in api_runs),
        "missing_api_import",
        f"Missing succeeded {API_EIA_REGION_PARSER} ImportRun.",
    )
    run_ids = {r.pk for r in api_runs}
    for run in api_runs:
        run.full_clean()
        run.artifact.full_clean()

    hours_by_auth = {}
    auth_map = {}
    expected = _expected_hours(start_dt, end_dt)
    for code in authorities:
        auth = Authority.objects.filter(code=code).first()
        _require(auth is not None, "missing_authority", f"Missing Authority row for {code}.")
        auth.full_clean()
        auth_map[code] = auth
        rows = dict(
            AuthorityHour.objects.filter(
                authority=auth,
                interval_start_utc__gte=start_dt,
                interval_start_utc__lt=end_dt,
            ).values_list("interval_start_utc", "pk")
        )
        utc_map = {iv.astimezone(UTC): pk for iv, pk in rows.items()}
        _require(
            set(utc_map) == set(expected) and len(utc_map) == len(expected),
            "incomplete_spine",
            f"Incomplete {code} AuthorityHour spine over [{_iso_z(start_dt)}, {_iso_z(end_dt)}) "
            f"({len(utc_map)}/{len(expected)}).",
        )
        hours_by_auth[code] = utc_map

    # Discover all in-scope SeriesDefinitions for requested authorities.
    all_series = list(
        SeriesDefinition.objects.filter(authority_id__in=[a.pk for a in auth_map.values()])
        .select_related("authority")
        .order_by("authority__code", "family", "product", "counterparty_code")
    )
    ordered_series = defaultdict(list)
    by_auth_product = defaultdict(set)
    for s in all_series:
        s.full_clean()
        ordered_series[s.authority.code].append((s.pk, s.family, s.product, s.counterparty_code))
        if s.counterparty_code == "":
            by_auth_product[s.authority.code].add(s.product)

    for code in authorities:
        missing_core = [p for p in _CORE_REQUIRED_REGION_PRODUCTS if p not in by_auth_product[code]]
        _require(
            not missing_core,
            "missing_series",
            f"Missing core EIA SeriesDefinition(s) {missing_core} for {code}.",
        )

    series_ids = [sid for code in authorities for sid, _, _, _ in ordered_series[code]]
    scope = {
        "series_id__in": series_ids,
        "authority_hour__interval_start_utc__gte": start_dt,
        "authority_hour__interval_start_utc__lt": end_dt,
    }

    candidates = defaultdict(list)
    extra_run_ids = set()
    for model in _ALL_EIA_MODELS:
        rows = model.objects.filter(**scope).order_by("pk").values_list(
            "id", "series_id", "authority_hour_id", "value_mw", "source_value_field",
            "source_record_id", "source_record__import_run_id", "series__product",
        )
        for cid, sid, hid, val, field, sr_id, ir_id, prod in rows.iterator(chunk_size=APPROVAL_BATCH_SIZE):
            if ir_id not in run_ids:
                extra_run_ids.add(ir_id)
            candidates[sid, hid].append((cid, val, field, sr_id, ir_id, prod))

    issues = defaultdict(list)
    issue_rows = QualityIssue.objects.filter(**scope).order_by("pk").values_list(
        "id", "series_id", "authority_hour_id", "code", "message",
        "source_record_id", "source_record__import_run_id",
    )
    for qid, sid, hid, code, msg, sr_id, ir_id in issue_rows.iterator(chunk_size=APPROVAL_BATCH_SIZE):
        if ir_id is not None and ir_id not in run_ids:
            extra_run_ids.add(ir_id)
        issues[sid, hid].append((qid, code, msg, sr_id, ir_id))

    all_run_ids = run_ids | extra_run_ids
    run_meta = {
        r["id"]: (r["artifact__sha256"], r["parser_name"], r["parser_version"], r["configuration_sha256"])
        for r in ImportRun.objects.filter(pk__in=all_run_ids).values(
            "id", "artifact__sha256", "parser_name", "parser_version", "configuration_sha256",
        )
    }
    record_locators = dict(
        SourceRecord.objects.filter(import_run_id__in=all_run_ids)
        .values_list("pk", "locator")
        .iterator(chunk_size=APPROVAL_BATCH_SIZE)
    )

    hasher = hashlib.sha256(API_EIA_STREAM_DOMAIN)
    _canonical_update(hasher, {
        "policy_version": API_EIA_POLICY,
        "window": [_iso_z(start_dt), _iso_z(end_dt)],
        "authorities": list(authorities),
        "runs": sorted(run_meta[r.pk] for r in api_runs),
    })

    counts = {"expected": 0, **{d: 0 for d in DISPOSITIONS}}
    by_authority = {}
    absent_by_series = defaultdict(int)
    rejected_samples = []
    blocked_samples = []
    selected_rows = {}
    visited_keys = set()

    for code in authorities:
        auth_counts = {"expected": 0, **{d: 0 for d in DISPOSITIONS}}
        by_authority[code] = auth_counts
        sorted_hours = [(inst, hours_by_auth[code][inst], _iso_z(inst)) for inst in expected]
        for series_id, family, product, counterparty in ordered_series[code]:
            pointer_field = f"{CANDIDATE_FIELDS[family][0]}_id"
            series_key = f"{code}:{product}:{counterparty}"
            for _, hour_id, instant_iso in sorted_hours:
                key = (series_id, hour_id)
                visited_keys.add(key)
                key_candidates = candidates.get(key, ())
                key_issues = issues.get(key, ())
                disposition = _classify_key(
                    key_candidates,
                    key_issues,
                    run_ids,
                    expected_product=product,
                    allows_declared_absent=True,
                )
                counts["expected"] += 1
                counts[disposition] += 1
                auth_counts["expected"] += 1
                auth_counts[disposition] += 1

                if disposition == SELECT:
                    cid, val, field, sr_id, ir_id, _ = key_candidates[0]
                    art_sha, _, _, cfg_sha = run_meta[ir_id]
                    row_payload = [record_locators[sr_id], field, val, art_sha, cfg_sha]
                    selected_rows[key] = (pointer_field, cid)
                elif disposition in (BLANK, REJECTED):
                    _, qcode, msg, sr_id, ir_id = key_issues[0]
                    art_sha, _, _, cfg_sha = run_meta[ir_id]
                    row_payload = [record_locators[sr_id], qcode, msg, art_sha, cfg_sha]
                    if disposition == REJECTED and len(rejected_samples) < 20:
                        rejected_samples.append({
                            "authority": code, "product": product, "counterparty": counterparty,
                            "interval_start_utc": instant_iso, "code": qcode, "message": msg,
                            "locator": record_locators[sr_id],
                        })
                elif disposition == ABSENT:
                    row_payload = []
                    absent_by_series[series_key] += 1
                else:
                    row_payload = {
                        "candidates": sorted(
                            [record_locators.get(c[3], ""), c[2], c[1], *run_meta.get(c[4], ())]
                            for c in key_candidates
                        ),
                        "issues": sorted(
                            [record_locators.get(q[3], ""), q[1], q[2], *run_meta.get(q[4], ())]
                            for q in key_issues
                        ),
                    }
                    if len(blocked_samples) < 20:
                        blocked_samples.append({
                            "authority": code, "product": product, "counterparty": counterparty,
                            "interval_start_utc": instant_iso,
                            "candidate_count": len(key_candidates),
                            "issue_count": len(key_issues),
                        })

                _canonical_update(
                    hasher,
                    [code, family, product, counterparty, instant_iso, disposition, row_payload],
                )

    _require(
        not (candidates.keys() - visited_keys) and not (issues.keys() - visited_keys),
        "invalid_evidence",
        "Retained EIA evidence links an API series to an incompatible hour.",
    )
    decisions = SelectionDecision.objects.filter(**scope)
    summary = {
        "policy_version": API_EIA_POLICY,
        "evidence_sha256": hasher.hexdigest(),
        "parsers": sorted({r.parser_name for r in api_runs}),
        "counts": counts,
        "by_authority": by_authority,
        "absent_by_series": dict(sorted(absent_by_series.items())),
        "rejected_samples": rejected_samples,
        "blocked_samples": blocked_samples,
        "existing_decisions": decisions.count(),
    }
    return summary, selected_rows, decisions


def evaluate_api_weather(
    start_utc,
    end_utc,
    authorities=None,
    *,
    stations=None,
    include_slot_evidence=True,
    retain_reviewed_evidence=True,
):
    """Evaluate API-ingested NOAA GHCNh/HOMR observations over [start_utc, end_utc) (ADR-0008/0066)."""
    start_dt, end_dt = parse_window_bounds(start_utc, end_utc)
    target_authorities = _normalize_authorities(authorities)
    expected = _expected_hours(start_dt, end_dt)
    years = _years_for_window(start_dt, end_dt)

    if stations is None:
        target_specs = tuple(st for st in STATIONS_13 if st.authority in target_authorities)
    else:
        target_specs = tuple(stations)
    _require(bool(target_specs), "invalid_station", "Select at least one NOAA station.")

    non_succeeded = list(
        ImportRun.objects.filter(parser_name=API_NOAA_PARSER)
        .exclude(status=ImportRun.Status.SUCCEEDED)
        .values_list("id", "status")
    )
    _require(
        not non_succeeded,
        "import_not_succeeded",
        f"All {API_NOAA_PARSER} ImportRuns must have status='succeeded'; found {non_succeeded[0]}."
        if non_succeeded else "",
    )

    api_runs = list(
        ImportRun.objects.filter(parser_name=API_NOAA_PARSER, status=ImportRun.Status.SUCCEEDED)
        .select_related("artifact")
        .order_by("pk")
    )
    _require(bool(api_runs), "missing_api_import", f"Missing succeeded {API_NOAA_PARSER} ImportRun.")

    artifacts_by_sha = {
        a.sha256: a
        for a in SourceArtifact.objects.all()
    }
    for run in api_runs:
        run.full_clean()
        run.artifact.full_clean()

    # Verify each target station exists and has succeeded runs covering every year in [start_dt, end_dt).
    db_stations = {
        s.ghcnh_id: s
        for s in WeatherStation.objects.filter(ghcnh_id__in=[st.ghcnh_id for st in target_specs])
    }
    _require(
        set(db_stations) == {st.ghcnh_id for st in target_specs},
        "missing_station",
        "Import all required NOAA API stations before selection.",
    )
    for ws in db_stations.values():
        ws.full_clean()

    spec_by_station_pk = {db_stations[st.ghcnh_id].pk: st for st in target_specs}
    target_pks = set(spec_by_station_pk)
    runs_by_id = {r.pk: r for r in api_runs}
    runs_by_station_year = defaultdict(list)
    homr_by_icao = {}
    validated_run_configs = {}

    for run in api_runs:
        cfg = run.configuration
        _require(
            isinstance(cfg, dict) and set(cfg) == _NOAA_CONFIG_KEYS
            and cfg["bundle_schema_version"] == noaa_http.BUNDLE_SCHEMA_VERSION
            and cfg["contracts"] == STUDY_CONTRACTS,
            "invalid_evidence",
            f"Unsupported {API_NOAA_PARSER} configuration on ImportRun {run.pk}.",
        )
        for key in ("parent_sha256", "locator_sha256", "homr_sha256", "homr_stored_sha256"):
            _require(
                isinstance(cfg[key], str) and _SHA256_RE.fullmatch(cfg[key]) is not None
                and cfg[key] in artifacts_by_sha,
                "invalid_evidence",
                f"Missing NOAA artifact {key} referenced by ImportRun {run.pk}.",
            )
        runs_by_station_year[cfg["station"], cfg["year"]].append(run)
        validated_run_configs[run.pk] = cfg
        orig_art = artifacts_by_sha[cfg["homr_sha256"]]
        stored_art = artifacts_by_sha[cfg["homr_stored_sha256"]]
        homr_by_icao[cfg["icao"]] = {
            "icao": cfg["icao"],
            "ghcnh_id": cfg["station"],
            "ncdc_station_id": cfg["ncdc_station_id"],
            "original": {"sha256": orig_art.sha256, "byte_size": orig_art.byte_size},
            "stored": {"sha256": stored_art.sha256, "byte_size": stored_art.byte_size},
            "homr_artifact_id": orig_art.pk,
        }

    for st in target_specs:
        for yr in years:
            matching = runs_by_station_year.get((st.ghcnh_id, yr))
            _require(
                bool(matching),
                "missing_api_import",
                f"Missing succeeded {API_NOAA_PARSER} ImportRun for {st.icao} ({yr}).",
            )

    grouped = defaultdict(list)
    reason_counts = Counter()
    total_raw_reports = 0
    total_usable_reports = 0
    cand_run_ids = set()

    candidates_qs = (
        WeatherObservation.objects.filter(
            station_id__in=target_pks,
            observed_at_utc__gte=start_dt,
            observed_at_utc__lt=end_dt,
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
    ) in candidates_qs.iterator(chunk_size=APPROVAL_BATCH_SIZE):
        run = runs_by_id.get(run_id)
        if run is None:
            run = ImportRun.objects.select_related("artifact").get(pk=run_id)
            run.full_clean()
            run.artifact.full_clean()
            runs_by_id[run_id] = run
        cfg = validated_run_configs.get(run_id)
        _require(cfg is not None, "invalid_evidence", f"Unexpected non-API weather ImportRun {run_id} in selection window.")
        st_spec = spec_by_station_pk[station_id]
        obs_utc = observed_at_utc.astimezone(UTC)
        obs_year = obs_utc.year
        _require(
            obs_year == cfg["year"] and cfg["station"] == st_spec.ghcnh_id,
            "invalid_evidence",
            "Weather observation year or station disagrees with its ImportRun configuration.",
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
            "invalid_evidence",
            "Retained 13-field API weather payload differs from candidate row.",
        )
        _require(
            isinstance(loc, dict)
            and loc.keys() == _LOCATOR_KEYS
            and loc["parent_sha256"] == cfg["parent_sha256"]
            and isinstance(loc["raw_sha256"], str)
            and _SHA256_RE.fullmatch(loc["raw_sha256"]) is not None
            and _raw_tree_valid(loc),
            "invalid_evidence",
            "Malformed original API weather locator.",
        )
        nums = {}
        for name in ("parent_record", "physical_start", "physical_end", "extract_record"):
            token = loc[name]
            _require(
                isinstance(token, str) and _DECIMAL_RE.fullmatch(token) is not None,
                "invalid_evidence",
                "Malformed weather record ordinal.",
            )
            nums[name] = int(token)
        _require(
            nums["parent_record"] >= 2
            and nums["physical_start"] >= 2
            and nums["physical_end"] >= nums["physical_start"]
            and nums["extract_record"] >= 1
            and sr_locator == f"{LOCATOR}:{st_spec.ghcnh_id}:{obs_year}:extract-record:{nums['extract_record']}",
            "invalid_evidence",
            "API weather extract locator disagrees with original_locator ordinals.",
        )

        cand_run_ids.add(run_id)
        diagnostics = quality_diagnostics(raw)
        total_raw_reports += 1
        if diagnostics["reasons"]:
            for r in diagnostics["reasons"]:
                reason_counts[r] += 1
        else:
            total_usable_reports += 1

        hour_utc = obs_utc.replace(minute=0, second=0, microsecond=0)
        grouped[station_id, hour_utc].append({
            "id": cand_pk,
            "source_record_id": sr_id,
            "station_id": station_id,
            "observed_at_utc": _iso_z(obs_utc),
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
            "import": {
                "id": run.pk,
                "status": run.status,
                "configuration": cfg,
                "configuration_sha256": run.configuration_sha256,
            },
        })

    all_run_ids = {r.pk for r in api_runs} | cand_run_ids
    run_meta = {
        r.pk: [r.artifact.sha256, r.parser_name, r.parser_version, r.configuration_sha256, r.status]
        for r in runs_by_id.values()
        if r.pk in all_run_ids
    }

    hasher = hashlib.sha256(API_NOAA_STREAM_DOMAIN)
    _canonical_update(hasher, {
        "policy_version": WEATHER_POLICY,
        "window": [_iso_z(start_dt), _iso_z(end_dt)],
        "authorities": list(target_authorities),
        "stations": {st.icao: st.ghcnh_id for st in target_specs},
        "runs": sorted(run_meta.values()),
    })

    counts = {"expected_station_hours": 0, **{d: 0 for d in NOAA_DISPOSITIONS}}
    by_station = {}
    blocked_samples = []
    slots = {}
    hour_meta = [(inst, inst.year, _iso_z(inst)) for inst in expected]

    for st in target_specs:
        db_station = db_stations[st.ghcnh_id]
        st_counts = {
            "authority": st.authority,
            "role": st.role,
            "expected_station_hours": 0,
            **{d: 0 for d in NOAA_DISPOSITIONS},
        }
        by_station[st.icao] = st_counts
        for utc_hr, hr_year, instant_iso in hour_meta:
            req_run = runs_by_station_year[st.ghcnh_id, hr_year][0]
            cand_list = grouped.get((db_station.pk, utc_hr), ())
            conflicts, blockers, outcome, chosen_id = ranked_proposal(cand_list)
            if any(r.status != ImportRun.Status.SUCCEEDED for r in runs_by_station_year[st.ghcnh_id, hr_year]):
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
            _canonical_update(
                hasher,
                [
                    st.authority, st.role, st.icao, st.ghcnh_id, instant_iso,
                    disposition, chosen_cand["locator"] if chosen_cand else None,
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
                        "policy": WEATHER_POLICY,
                        "icao": st.icao,
                        "ghcnh_id": st.ghcnh_id,
                        "bundle_schema_version": noaa_http.BUNDLE_SCHEMA_VERSION,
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
                    "period": "target",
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
        station_id__in=target_pks,
        interval_start_utc__gte=start_dt,
        interval_start_utc__lt=end_dt,
    ).count()

    summary = {
        "policy_version": WEATHER_POLICY,
        "evidence_sha256": hasher.hexdigest(),
        "parser_name": API_NOAA_PARSER,
        "counts": counts,
        "by_station": by_station,
        "raw_report_count": total_raw_reports,
        "usable_report_count": total_usable_reports,
        "rejection_reasons": dict(sorted(reason_counts.items())),
        "blocked_samples": blocked_samples,
        "existing_decisions": existing_decisions,
    }
    return summary, slots, {
        "stations": db_stations,
        "station_specs": target_specs,
        "expected_hours": expected,
        "homr_by_icao": homr_by_icao,
    }


def _verify_noaa_history(target_pks, start_dt, end_dt, slots, reviewer, stored_reason, report_sha, *, expected_time=None):
    rows = (
        WeatherSelectionDecision.objects.filter(
            station_id__in=target_pks,
            interval_start_utc__gte=start_dt,
            interval_start_utc__lt=end_dt,
        )
        .values_list(
            "station_id", "interval_start_utc", "sequence", "outcome", "candidate_id",
            "evidence_sha256", "review_report_sha256", "reviewer", "reason", "decided_at",
        )
        .iterator(chunk_size=APPROVAL_BATCH_SIZE)
    )
    seen = set()
    batch_time = expected_time
    for st_id, iv_utc, seq, outcome, cand_id, ev_sha, rpt_sha, row_rev, row_reason, decided_at in rows:
        key = (st_id, iv_utc.astimezone(UTC))
        slot = slots.get(key)
        _require(slot is not None and key not in seen, "history_conflict", "Unrelated or intervening NOAA decision history.")
        seen.add(key)
        if batch_time is None:
            batch_time = decided_at
        _require(
            seq == 1
            and outcome == slot["proposed_outcome"]
            and cand_id == slot["proposed_candidate_id"]
            and ev_sha == slot["evidence_sha256"]
            and rpt_sha == report_sha
            and row_rev == reviewer
            and row_reason == stored_reason
            and decided_at is not None and not is_naive(decided_at)
            and decided_at == batch_time,
            "history_conflict",
            "Unrelated or intervening NOAA decision history.",
        )
    if not seen and expected_time is None:
        return False
    _require(seen == set(slots), "history_conflict", "Incomplete NOAA decision history; batch was not repaired.")
    return True


def _append_noaa_selections(slots, reviewer, stored_reason, report_sha, decided_at):
    for batch in batched(slots.values(), APPROVAL_BATCH_SIZE):
        WeatherSelectionDecision.objects.bulk_create([
            WeatherSelectionDecision(
                station_id=slot["station_id"],
                interval_start_utc=slot["interval_start_utc"],
                sequence=1,
                outcome=slot["proposed_outcome"],
                candidate_id=slot["proposed_candidate_id"],
                reviewed_evidence=slot["reviewed_evidence"],
                evidence_sha256=slot["evidence_sha256"],
                review_report_sha256=report_sha,
                reviewer=reviewer,
                reason=stored_reason,
                decided_at=decided_at,
            )
            for slot in batch
        ])


def inspect_api_selection(*, start_utc, end_utc, authorities=None):
    """Inspect API-ingested EIA and NOAA evidence over [start_utc, end_utc) with zero DB writes."""
    start_dt, end_dt = parse_window_bounds(start_utc, end_utc)
    target_authorities = _normalize_authorities(authorities)
    with transaction.atomic():
        _reject_incompatible_database()
        eia_summary, _, _ = _evaluate_api_eia(start_dt, end_dt, target_authorities)
        noaa_summary, _, _ = evaluate_api_weather(
            start_dt, end_dt, target_authorities, include_slot_evidence=False,
        )
    return {
        "schema_version": API_APPROVAL_MANIFEST_SCHEMA,
        "window": {"start_utc": _iso_z(start_dt), "end_utc": _iso_z(end_dt)},
        "authorities": list(target_authorities),
        "eia": eia_summary,
        "noaa": noaa_summary,
    }


def export_api_selection_manifest(path, *, start_utc, end_utc, authorities=None, overwrite=False):
    """Write a deterministic SHA-256 API selection review manifest with zero DB writes."""
    manifest = inspect_api_selection(start_utc=start_utc, end_utc=end_utc, authorities=authorities)
    data = (json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not overwrite:
        raise APISelectionError("output_exists", f"Refusing to overwrite existing manifest without --overwrite: {destination}")
    destination.write_bytes(data)
    return {
        "path": str(destination.resolve()),
        "sha256": hashlib.sha256(data).hexdigest(),
        "manifest": manifest,
    }


def _parse_api_manifest(approval_path):
    try:
        raw = Path(approval_path).read_bytes()
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise APISelectionError("invalid_manifest", "Cannot read a valid JSON API approval manifest.") from error
    required_top = {"schema_version", "window", "authorities", "eia", "noaa"}
    _require(
        isinstance(manifest, dict) and set(manifest) == required_top,
        "invalid_manifest",
        "API approval manifest fields do not match the required schema.",
    )
    _require(
        manifest["schema_version"] == API_APPROVAL_MANIFEST_SCHEMA,
        "invalid_manifest",
        "Unsupported API approval manifest schema_version.",
    )
    window = manifest["window"]
    _require(
        isinstance(window, dict) and set(window) == {"start_utc", "end_utc"},
        "invalid_manifest",
        "API approval manifest window must specify start_utc and end_utc.",
    )
    start_dt, end_dt = parse_window_bounds(window["start_utc"], window["end_utc"])
    authorities = _normalize_authorities(manifest["authorities"])
    for key in ("eia", "noaa"):
        entry = manifest[key]
        _require(
            isinstance(entry, dict)
            and isinstance(entry.get("evidence_sha256"), str)
            and _SHA256_RE.fullmatch(entry["evidence_sha256"]) is not None
            and isinstance(entry.get("counts"), dict),
            "invalid_manifest",
            f"API approval manifest {key} section is malformed.",
        )
    return manifest, hashlib.sha256(raw).hexdigest(), start_dt, end_dt, authorities


def apply_api_selection_approval(approval_path, *, reviewer, reason):
    """Verify live API evidence against manifest digests and atomically apply explicit selections."""
    _require(
        isinstance(reviewer, str) and bool(reviewer.strip()) and len(reviewer.strip()) <= 120,
        "invalid_reviewer",
        "Supply a nonblank reviewer of at most 120 characters.",
    )
    _require(
        isinstance(reason, str) and bool(reason.strip()),
        "invalid_reason",
        "Supply a nonblank review reason.",
    )
    reviewer_clean = reviewer.strip()
    reason_clean = reason.strip()

    manifest, manifest_sha, start_dt, end_dt, authorities = _parse_api_manifest(approval_path)

    with transaction.atomic():
        _reject_incompatible_database()
        eia_live, selected_rows, eia_decisions = _evaluate_api_eia(start_dt, end_dt, authorities)
        noaa_live, slots, noaa_meta = evaluate_api_weather(
            start_dt, end_dt, authorities, include_slot_evidence=True, retain_reviewed_evidence=True,
        )

        # Fail closed on any blocked or rejected evidence.
        _require(
            eia_live["counts"][UNREVIEWED_BLOCKED] == 0,
            "blocked_evidence",
            f"EIA API window has {eia_live['counts'][UNREVIEWED_BLOCKED]} unreviewed/blocked keys; selection halted.",
        )
        _require(
            eia_live["counts"][REJECTED] == 0,
            "rejected_evidence",
            f"EIA API window has {eia_live['counts'][REJECTED]} rejected candidate keys; explicit exclusion required.",
        )
        _require(
            noaa_live["counts"]["blocked"] == 0,
            "blocked_evidence",
            f"NOAA API window has {noaa_live['counts']['blocked']} blocked station-hours; selection halted.",
        )

        # Verify manifest digests and counts match live database evidence.
        _require(
            manifest["eia"]["evidence_sha256"] == eia_live["evidence_sha256"]
            and manifest["eia"]["counts"] == eia_live["counts"]
            and manifest["eia"].get("absent_by_series") == eia_live["absent_by_series"],
            "manifest_mismatch",
            "API approval manifest EIA digest/counts disagree with live verified evidence.",
        )
        _require(
            manifest["noaa"]["evidence_sha256"] == noaa_live["evidence_sha256"]
            and manifest["noaa"]["counts"] == noaa_live["counts"],
            "manifest_mismatch",
            "API approval manifest NOAA digest/counts disagree with live verified evidence.",
        )
        _require(bool(selected_rows), "no_selections", "EIA API window has no proposed selections to apply.")

        eia_reason = f"{reason_clean}\nApproval Evidence SHA-256: {eia_live['evidence_sha256']}"
        noaa_reason = f"{reason_clean}\nManifest SHA-256: {manifest_sha}"
        target_pks = {noaa_meta["stations"][st.ghcnh_id].pk for st in noaa_meta["station_specs"]}

        eia_reused = _verify_compact_history(
            eia_decisions, selected_rows, reviewer_clean, eia_reason, label="api_eia",
        )
        noaa_reused = _verify_noaa_history(
            target_pks, start_dt, end_dt, slots, reviewer_clean, noaa_reason, manifest_sha,
        )
        _require(
            eia_reused == noaa_reused,
            "history_conflict",
            "Partial EIA/NOAA API decision history detected; batch was not repaired.",
        )

        reused = eia_reused and noaa_reused
        if not reused:
            decided_at = timezone.now()
            _append_compact_selections(selected_rows, reviewer_clean, eia_reason, decided_at)
            _append_noaa_selections(slots, reviewer_clean, noaa_reason, manifest_sha, decided_at)

            # Re-verify live evidence and stored decisions before committing.
            after_eia, after_selected, after_decisions = _evaluate_api_eia(start_dt, end_dt, authorities)
            after_noaa, after_slots, _ = evaluate_api_weather(
                start_dt, end_dt, authorities, include_slot_evidence=True, retain_reviewed_evidence=False,
            )
            _require(
                after_eia["evidence_sha256"] == eia_live["evidence_sha256"]
                and after_noaa["evidence_sha256"] == noaa_live["evidence_sha256"],
                "changed_during_apply",
                "API evidence changed during approval application; transaction rolled back.",
            )
            _verify_compact_history(
                after_decisions, after_selected, reviewer_clean, eia_reason,
                label="api_eia", expected_time=decided_at,
            )
            _verify_noaa_history(
                target_pks, start_dt, end_dt, after_slots, reviewer_clean, noaa_reason,
                manifest_sha, expected_time=decided_at,
            )

    return {
        "manifest_sha256": manifest_sha,
        "window": {"start_utc": _iso_z(start_dt), "end_utc": _iso_z(end_dt)},
        "authorities": list(authorities),
        "eia": {
            "evidence_sha256": eia_live["evidence_sha256"],
            "selected_keys": len(selected_rows),
            "counts": eia_live["counts"],
            "absent_by_series": eia_live["absent_by_series"],
            "reused": reused,
        },
        "noaa": {
            "evidence_sha256": noaa_live["evidence_sha256"],
            "decision_slots": len(slots),
            "counts": noaa_live["counts"],
            "reused": reused,
        },
        "reused": reused,
    }
