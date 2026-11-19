"""Review the fixed electricity week before selection (ADRs 0028, 0040, 0043, 0046, and 0049).

Review files describe this local database, not portable approvals. Importers and
ordinary reads never call this service. Writes use the existing sole ledger.
"""

from collections import defaultdict
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import re

from django.db import transaction

from gridforecast.ingestion.eia_csv import (
    COUNTERPARTY_COLUMN, CSV_CONTRACT, END, INTERCHANGE_CONTRACT, INTERCHANGE_COUNTERPARTIES,
    SCOPE, START, TIME_CONTRACT, EIAInputError, interval_start,
)
from gridforecast.ingestion.eia_import import (
    BILATERAL_INTERCHANGE_PARSER_NAME, BILATERAL_INTERCHANGE_PARSER_VERSION,
    FUEL_NUMERIC_CONTRACT, FUEL_PARSER_NAME, FUEL_PARSER_VERSION, FUEL_SERIES,
    TOTAL_INTERCHANGE_FIELD, TOTAL_INTERCHANGE_NUMERIC_CONTRACT,
    TOTAL_INTERCHANGE_PARSER_NAME, TOTAL_INTERCHANGE_PARSER_VERSION,
)
from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw
from gridforecast.models import (
    Authority, AuthorityHour, ImportRun, QualityIssue, SelectionDecision,
    SeriesDefinition, SourceArtifact, SourceRecord,
)
from gridforecast.models.electricity import BILATERAL_INTERCHANGE_FIELD
from gridforecast.models.revisions import CANDIDATE_FIELDS
from gridforecast.selection import record_decision


SCHEMA = "gridforecast-initial-electricity-review-v1"
GENERATION_SCHEMA = "gridforecast-initial-aggregate-generation-review-v1"
FUEL_SCHEMA = "gridforecast-initial-fuel-generation-review-v1"
TOTAL_INTERCHANGE_SCHEMA = "gridforecast-initial-total-interchange-review-v1"
BILATERAL_INTERCHANGE_SCHEMA = "gridforecast-initial-bilateral-interchange-review-v1"
FUEL_BALANCE_FIELDS = {product: field for _, product, field, _, _, _ in FUEL_SERIES}
REVIEW_PRODUCTS = {
    SCHEMA: {"D": SeriesDefinition.Family.DEMAND, "DF": SeriesDefinition.Family.PUBLISHED_FORECAST},
    GENERATION_SCHEMA: {"NG": SeriesDefinition.Family.AGGREGATE_GENERATION},
    FUEL_SCHEMA: dict.fromkeys(FUEL_BALANCE_FIELDS, SeriesDefinition.Family.FUEL_GENERATION),
    TOTAL_INTERCHANGE_SCHEMA: {"TI": SeriesDefinition.Family.TOTAL_INTERCHANGE},
    BILATERAL_INTERCHANGE_SCHEMA: {"BI": SeriesDefinition.Family.BILATERAL_INTERCHANGE},
}
EXPECTED_HOURS = (END - START) // timedelta(hours=1)


class InitialSelectionError(ValueError):
    """An actionable review failure; never a request to repair the database."""


def _json(value):
    # JSON serialization keeps bool/int and nested value types distinct.
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":"))


def _instant(value):
    return value.isoformat().replace("+00:00", "Z")


def _decision(value, pointer_ids):
    if value is None:
        return None
    return {
        "id": value.pk, "sequence": value.sequence, "outcome": value.outcome,
        **{field: getattr(value, field) for field in pointer_ids},
        "reviewed_evidence": value.reviewed_evidence,
        "reviewer": value.reviewer, "reason": value.reason,
        "decided_at": _instant(value.decided_at),
    }


def _blockers(entry):
    result = []
    if entry["authority_hour_id"] is None:
        result.append("missing_hour")
    count = len(entry["candidates"])
    if count != 1:
        result.append("missing_candidate" if count == 0 else "multiple_candidates")
    if entry["quality_issues"]:
        result.append("quality_issues")
    if any(candidate["import_status"] != ImportRun.Status.SUCCEEDED
           for candidate in entry["candidates"]):
        result.append("import_not_succeeded")
    if entry["decision_count"]:
        result.append("prior_decision")
    return result


def _is_bounded_fuel_run(run):
    configuration = run["configuration"]
    return (
        run["status"] == ImportRun.Status.SUCCEEDED
        and run["parser_name"] == FUEL_PARSER_NAME
        and run["parser_version"] == FUEL_PARSER_VERSION
        and isinstance(configuration, dict)
        and configuration.get("scope") == SCOPE
        and configuration.get("source_value_fields") == FUEL_BALANCE_FIELDS
        and configuration.get("numeric_contract") == FUEL_NUMERIC_CONTRACT
    )


def _is_bounded_total_interchange_run(run):
    configuration = run["configuration"]
    return (
        run["status"] == ImportRun.Status.SUCCEEDED
        and run["parser_name"] == TOTAL_INTERCHANGE_PARSER_NAME
        and run["parser_version"] == TOTAL_INTERCHANGE_PARSER_VERSION
        and isinstance(configuration, dict)
        and configuration.get("scope") == SCOPE
        and configuration.get("product") == "TI"
        and configuration.get("source_value_field") == TOTAL_INTERCHANGE_FIELD
        and configuration.get("numeric_contract") == TOTAL_INTERCHANGE_NUMERIC_CONTRACT
    )


def _mark_ineligible_total_interchange(report):
    eligible_runs = {run["id"] for run in report["imports"] if _is_bounded_total_interchange_run(run)}
    eligible_records = {record["id"] for record in report["source_records"]
                        if record["import_run_id"] in eligible_runs}
    for entry in report["entries"]:
        if any(candidate["import_status"] == ImportRun.Status.SUCCEEDED
               and (candidate["source_record_id"] not in eligible_records
                    or candidate["source_value_field"] != TOTAL_INTERCHANGE_FIELD)
               for candidate in entry["candidates"]):
            entry["blockers"].append("ineligible_total_interchange_source")


def _is_bounded_bilateral_run(run):
    configuration = run["configuration"]
    return (
        run["status"] == ImportRun.Status.SUCCEEDED
        and run["parser_name"] == BILATERAL_INTERCHANGE_PARSER_NAME
        and run["parser_version"] == BILATERAL_INTERCHANGE_PARSER_VERSION
        and isinstance(configuration, dict)
        and configuration.get("scope") == INTERCHANGE_CONTRACT.scope
        and configuration.get("csv_contract") == CSV_CONTRACT
        and configuration.get("locator_contract") == INTERCHANGE_CONTRACT.locator
        and configuration.get("time_contract") == TIME_CONTRACT
        and configuration.get("numeric_contract") == INTERCHANGE_CONTRACT.numeric_contract
        and configuration.get("product") == "BI"
        and configuration.get("source_value_field") == BILATERAL_INTERCHANGE_FIELD
    )


def _matches_bilateral_source(entry, candidate, record, parent_sha256):
    payload = record["raw_payload"]
    locator = record["original_locator"]
    if (
        candidate["source_value_field"] != BILATERAL_INTERCHANGE_FIELD
        or not isinstance(payload, dict)
        or payload.get("Balancing Authority") != entry["reporting_authority"]
        or payload.get(COUNTERPARTY_COLUMN) != entry["counterparty_code"]
        or not isinstance(locator, dict)
        or locator.get("namespace") != INTERCHANGE_CONTRACT.locator
        or locator.get("parent_sha256") != parent_sha256
    ):
        return False
    ordinal = locator.get("parent_record")
    if not isinstance(ordinal, str) or re.fullmatch(r"[1-9][0-9]*", ordinal) is None or ordinal == "1":
        return False
    if record["locator"] != f"{INTERCHANGE_CONTRACT.locator}:parent-record:{ordinal}":
        return False
    try:
        return (
            _instant(interval_start(payload.get("UTC Time at End of Hour"))) == entry["interval_start_utc"]
            and parse_whole_mw(payload.get(BILATERAL_INTERCHANGE_FIELD)) == candidate["value_mw"]
        )
    except (EIAInputError, MWValueError):
        return False


def _classify_bilateral_entries(report):
    records = {record["id"]: record for record in report["source_records"]}
    parent_by_run = {}
    for run in report["imports"]:
        if _is_bounded_bilateral_run(run):
            parent = run["configuration"].get("parent_sha256")
            if isinstance(parent, str) and re.fullmatch(r"[0-9a-f]{64}", parent):
                parent_by_run[run["id"]] = parent
    counts = {
        counterparty: {"expected_keys": 0, "represented_keys": 0, "bilateral_interchange_candidates": 0,
                       "missing_series_keys": 0, "blocked_keys": 0}
        for counterparty in INTERCHANGE_COUNTERPARTIES
    }
    for entry in report["entries"]:
        candidates = entry["candidates"]
        missing_series = entry["series_id"] is None
        if missing_series:
            entry["blockers"].append("missing_series")
        for candidate in candidates:
            if candidate["import_status"] != ImportRun.Status.SUCCEEDED:
                continue
            record = records[candidate["source_record_id"]]
            parent = parent_by_run.get(record["import_run_id"])
            if parent is None or not _matches_bilateral_source(entry, candidate, record, parent):
                entry["blockers"].append("ineligible_bilateral_interchange_source")
                break
        values = counts[entry["counterparty_code"]]
        values["expected_keys"] += 1
        values["represented_keys"] += bool(candidates)
        values["bilateral_interchange_candidates"] += len(candidates)
        values["missing_series_keys"] += missing_series
        values["blocked_keys"] += bool(entry["blockers"])
    return counts


def _is_reported_fuel_blank(entry, records, eligible_runs):
    if len(entry["quality_issues"]) != 1:
        return False
    issue = entry["quality_issues"][0]
    record = records.get(issue["source_record_id"])
    if (issue["code"] != QualityIssue.Code.MISSING or record is None
            or record["import_run_id"] not in eligible_runs):
        return False
    payload = record["raw_payload"]
    field = FUEL_BALANCE_FIELDS[entry["product"]]
    if (not isinstance(payload, dict) or payload.get("Balancing Authority") != SCOPE["authority"]
            or not isinstance(payload.get(field), str)):
        return False
    try:
        if _instant(interval_start(payload.get("UTC Time at End of Hour"))) != entry["interval_start_utc"]:
            return False
        parse_whole_mw(payload[field])
    except EIAInputError:
        return False
    except MWValueError as error:
        return error.code == QualityIssue.Code.MISSING and issue["message"] == f"{field}: {error}"
    return False


def _classify_fuel_entries(report):
    records = {record["id"]: record for record in report["source_records"]}
    eligible_runs = {run["id"] for run in report["imports"] if _is_bounded_fuel_run(run)}
    counts = {
        product: {"numeric_candidates": 0, "proposed_selections": 0,
                  "reported_blank_keys": 0, "blocked_keys": 0}
        for product in FUEL_BALANCE_FIELDS
    }
    for entry in report["entries"]:
        blockers = entry["blockers"]
        candidates = entry["candidates"]
        if any(records[candidate["source_record_id"]]["import_run_id"] not in eligible_runs
               for candidate in candidates):
            blockers.append("ineligible_fuel_import")
        if blockers == ["missing_candidate", "quality_issues"] and _is_reported_fuel_blank(
            entry, records, eligible_runs,
        ):
            blockers.clear()
            disposition, count_field = "reported_blank", "reported_blank_keys"
        elif blockers:
            disposition, count_field = "blocked", "blocked_keys"
        else:
            disposition, count_field = "proposed_selection", "proposed_selections"
        entry["disposition"] = disposition
        product_counts = counts[entry["product"]]
        product_counts["numeric_candidates"] += len(candidates)
        product_counts[count_field] += 1
    return counts


def _finish_report(report):
    entries = report["entries"]
    for entry in entries:
        entry["blockers"] = _blockers(entry)
    if report["schema_version"] == TOTAL_INTERCHANGE_SCHEMA:
        _mark_ineligible_total_interchange(report)
    bilateral_counts = None
    if report["schema_version"] == BILATERAL_INTERCHANGE_SCHEMA:
        bilateral_counts = _classify_bilateral_entries(report)
    fuel_counts = _classify_fuel_entries(report) if report["schema_version"] == FUEL_SCHEMA else None
    report["summary"] = {
        "expected_hours": EXPECTED_HOURS, "expected_keys": len(entries),
        "represented_hours": len({e["interval_start_utc"] for e in entries if e["candidates"]}),
        "represented_keys": sum(bool(e["candidates"]) for e in entries),
        "missing_hour_keys": sum(e["authority_hour_id"] is None for e in entries),
        "missing_candidate_keys": sum(not e["candidates"] for e in entries),
        "multiple_candidate_keys": sum(len(e["candidates"]) > 1 for e in entries),
        "conflicting_value_keys": sum(len({c["value_mw"] for c in e["candidates"]}) > 1 for e in entries),
        "quality_issue_keys": sum(bool(e["quality_issues"]) for e in entries),
        "prior_decision_keys": sum(bool(e["decision_count"]) for e in entries),
        "blocked_keys": sum(bool(e["blockers"]) for e in entries),
    }
    if bilateral_counts is not None:
        report["summary"].update(
            bilateral_interchange_candidates=sum(count["bilateral_interchange_candidates"]
                                                for count in bilateral_counts.values()),
            missing_series_keys=sum(count["missing_series_keys"] for count in bilateral_counts.values()),
            by_counterparty=bilateral_counts,
        )
    elif fuel_counts is not None:
        report["summary"].update(
            fuel_generation_candidates=sum(count["numeric_candidates"] for count in fuel_counts.values()),
            proposed_selections=sum(count["proposed_selections"] for count in fuel_counts.values()),
            reported_blank_keys=sum(count["reported_blank_keys"] for count in fuel_counts.values()),
            by_product=fuel_counts,
        )
    else:
        for product, family in REVIEW_PRODUCTS[report["schema_version"]].items():
            field, _ = CANDIDATE_FIELDS[family]
            report["summary"][f"{field}s"] = sum(len(e["candidates"]) for e in entries if e["product"] == product)
    return report


def _snapshot(schema):
    """Gather all retained alternatives and shared lineage without DB writes."""
    products = REVIEW_PRODUCTS[schema]
    pointer_ids = tuple(f"{CANDIDATE_FIELDS[family][0]}_id" for family in dict.fromkeys(products.values()))
    bilateral = schema == BILATERAL_INTERCHANGE_SCHEMA
    scope = INTERCHANGE_CONTRACT.scope if bilateral else SCOPE
    counterparties = INTERCHANGE_COUNTERPARTIES if bilateral else ("",)
    authority = Authority.objects.filter(code=scope["authority"]).first()
    if authority is None:
        raise InitialSelectionError("SWPP is absent; import the bounded EIA package first.")
    authority.full_clean()
    definitions = {
        (definition.product, definition.counterparty_code): definition
        for definition in SeriesDefinition.objects.filter(
            authority=authority, product__in=products, units="MW", counterparty_code__in=counterparties,
        )
        if definition.family == products[definition.product]
    }
    series = {}
    for product in products:
        for counterparty in counterparties:
            key = (product, counterparty)
            definition = definitions.get(key)
            if definition is None:
                if not bilateral:
                    raise InitialSelectionError(f"SWPP {product} series is absent; import the bounded EIA package first.")
            else:
                definition.full_clean()
            series[key] = definition
    hours = {hour.interval_start_utc: hour for hour in AuthorityHour.objects.filter(
        authority=authority, interval_start_utc__gte=START, interval_start_utc__lt=END,
    )}
    expected = [START + timedelta(hours=index) for index in range(EXPECTED_HOURS)]
    if set(hours) - set(expected):
        raise InitialSelectionError("Unexpected non-hour spine records in the fixed review window.")
    series_ids = [definition.pk for definition in series.values() if definition is not None]
    candidates = defaultdict(list)
    record_ids = set()
    for family in dict.fromkeys(products.values()):
        _, model = CANDIDATE_FIELDS[family]
        family_series_ids = [definition.pk for definition in series.values()
                             if definition is not None and definition.family == family]
        for candidate in model.objects.filter(
            series_id__in=family_series_ids, authority_hour__in=hours.values(),
        ).select_related("source_record__import_run").order_by("pk"):
            record_ids.add(candidate.source_record_id)
            candidates[(candidate.series_id, candidate.authority_hour_id)].append({
                "id": candidate.pk, "value_mw": candidate.value_mw,
                "source_value_field": candidate.source_value_field,
                "source_record_id": candidate.source_record_id,
                "import_status": candidate.source_record.import_run.status,
            })
    issues = defaultdict(list)
    for issue in QualityIssue.objects.filter(
        series_id__in=series_ids, authority_hour__in=hours.values(),
    ).order_by("pk"):
        if issue.source_record_id is not None:
            record_ids.add(issue.source_record_id)
        issues[(issue.series_id, issue.authority_hour_id)].append({
            "id": issue.pk, "code": issue.code, "message": issue.message,
            "source_record_id": issue.source_record_id, "created_at": _instant(issue.created_at),
        })
    decisions = defaultdict(list)
    for decision in SelectionDecision.objects.filter(
        series_id__in=series_ids, authority_hour__in=hours.values(),
    ).order_by("-sequence"):
        decisions[(decision.series_id, decision.authority_hour_id)].append(decision)
    records = list(SourceRecord.objects.filter(pk__in=record_ids).order_by("pk"))
    runs = list(ImportRun.objects.filter(pk__in={record.import_run_id for record in records}).order_by("pk"))
    parent_hashes = [run.configuration.get("parent_sha256") for run in runs
                     if isinstance(run.configuration, dict)]
    artifacts = SourceArtifact.objects.filter(
        pk__in={run.artifact_id for run in runs},
    ) | SourceArtifact.objects.filter(sha256__in=[v for v in parent_hashes if isinstance(v, str)])
    entries = []
    for instant in expected:
        hour = hours.get(instant)
        for (product, counterparty), definition in series.items():
            key = (definition.pk if definition else None, hour.pk if hour else None)
            retained = candidates[key]
            quality = issues[key]
            history = decisions[key]
            entry = {
                "interval_start_utc": _instant(instant), "product": product,
                "series_id": key[0], "authority_hour_id": key[1],
                "evidence": {"candidate_ids": [v["id"] for v in retained],
                             "quality_issue_ids": [v["id"] for v in quality]},
                "candidates": retained, "quality_issues": quality,
                "decision_count": len(history),
                "latest_decision": _decision(history[0] if history else None, pointer_ids),
            }
            if bilateral:
                entry.update(reporting_authority=authority.code, counterparty_code=counterparty)
            entries.append(entry)
    series_rows = []
    for definition in series.values():
        if definition is None:
            continue
        row = {"id": definition.pk, "family": definition.family, "product": definition.product,
               "units": definition.units, "description": definition.description}
        if bilateral:
            row["counterparty_code"] = definition.counterparty_code
        series_rows.append(row)
    return _finish_report({
        "schema_version": schema, "scope": dict(scope),
        "authority": {"id": authority.pk, "code": authority.code, "name": authority.name,
                      "operating_clock": authority.operating_clock},
        "series": series_rows,
        "entries": entries,
        "source_records": [{"id": r.pk, "import_run_id": r.import_run_id,
                            "locator": r.locator, "original_locator": r.original_locator,
                            "raw_payload": r.raw_payload} for r in records],
        "imports": [{"id": r.pk, "artifact_id": r.artifact_id, "status": r.status,
                     "parser_name": r.parser_name, "parser_version": r.parser_version,
                     "configuration": r.configuration,
                     "configuration_sha256": r.configuration_sha256} for r in runs],
        "artifacts": [{"id": a.pk, "sha256": a.sha256, "byte_size": a.byte_size}
                      for a in artifacts.order_by("pk")],
    })


def export_review(path, *, schema=SCHEMA):
    """Write a new review file; taking this snapshot approves nothing."""
    with transaction.atomic():
        report = _snapshot(schema)
    data = (json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")
    destination = Path(path)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except OSError as error:
        raise InitialSelectionError(f"Cannot create review file (no overwrite): {destination}") from error
    return {"path": str(destination.resolve()), "sha256": hashlib.sha256(data).hexdigest(),
            "summary": report["summary"]}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InitialSelectionError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise InitialSelectionError(f"Invalid JSON constant: {value}")


def _read_review(path, digest, schema):
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise InitialSelectionError("Supply the reviewed file's 64-character lowercase SHA-256.")
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise InitialSelectionError("Cannot read the reviewed file.") from error
    if hashlib.sha256(data).hexdigest() != digest:
        raise InitialSelectionError("Reviewed SHA-256 does not match the file bytes; inspect the file again.")
    try:
        report = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object,
                            parse_constant=_invalid_constant)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise InitialSelectionError(f"Invalid review JSON: {error}") from error
    if not isinstance(report, dict) or report.get("schema_version") != schema:
        raise InitialSelectionError("Unknown review schema; export a supported report.")
    return report


def _entry_label(entry):
    label = f"{entry['interval_start_utc']}/{entry['product']}"
    if "counterparty_code" in entry:
        label += f"/{entry['counterparty_code']}"
    return label


def _check_live(report, reviewer, reason):
    """Compare the complete typed tree; only exact original history may replay."""
    schema = report["schema_version"]
    products = REVIEW_PRODUCTS[schema]
    pointer_ids = {product: f"{CANDIDATE_FIELDS[family][0]}_id" for product, family in products.items()}
    live = _snapshot(schema)
    initial = deepcopy(live)
    for entry in initial["entries"]:
        entry["decision_count"] = 0
        entry["latest_decision"] = None
    _finish_report(initial)
    if _json(report) != _json(initial):
        raise InitialSelectionError(
            "Review is incomplete, malformed or stale (scope, evidence, lineage or history differs); "
            "export and inspect current evidence. No decisions applied.")
    blocked = [e for e in initial["entries"] if e["blockers"]]
    if blocked:
        keys = ", ".join(f"{_entry_label(e)}:{'/'.join(e['blockers'])}" for e in blocked[:8])
        raise InitialSelectionError(f"Initial batch blocked at {len(blocked)} keys: {keys}. See full review report.")
    selected_entries, states = [], []
    for entry, reviewed in zip(live["entries"], initial["entries"], strict=True):
        if reviewed.get("disposition") == "reported_blank":
            if entry["decision_count"]:
                raise InitialSelectionError(
                    f"Intervening decision at reported blank {entry['interval_start_utc']}/{entry['product']}."
                )
            continue
        selected_entries.append(entry)
        decision = entry["latest_decision"]
        if entry["decision_count"] == 0:
            states.append("new")
            continue
        field = pointer_ids[entry["product"]]
        expected_pointers = {key: None for key in pointer_ids.values()}
        expected_pointers[field] = entry["candidates"][0]["id"]
        if (entry["decision_count"] != 1 or decision["sequence"] != 1
                or decision["outcome"] != "selected"
                or any(decision[key] != value for key, value in expected_pointers.items())
                or _json(decision["reviewed_evidence"]) != _json(entry["evidence"])
                or decision["reviewer"] != reviewer or decision["reason"] != reason):
            raise InitialSelectionError(
                f"Unrelated or intervening decision at {_entry_label(entry)}; no repair performed.")
        states.append("reused")
    if not states:
        raise InitialSelectionError("Initial batch has no proposed selections.")
    if len(set(states)) != 1:
        raise InitialSelectionError("Mixed applied/unapplied batch; no partial repair performed.")
    return live, selected_entries, states[0]


def apply_review(path, *, reviewed_sha256, reviewer, reason, schema=SCHEMA):
    """Apply only explicitly reviewed bytes, or verify an exact original replay."""
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 120:
        raise InitialSelectionError("Supply a nonblank reviewer of at most 120 characters.")
    if not isinstance(reason, str) or not reason.strip():
        raise InitialSelectionError("Supply a nonblank review reason.")
    report = _read_review(path, reviewed_sha256, schema)
    stored_reason = f"{reason}\nReview SHA-256: {reviewed_sha256}"
    with transaction.atomic():
        live, selected_entries, state = _check_live(report, reviewer, stored_reason)
        if state == "new":
            definitions = {s.pk: s for s in SeriesDefinition.objects.filter(
                pk__in=[s["id"] for s in live["series"]])}
            hours = {h.pk: h for h in AuthorityHour.objects.filter(
                pk__in={e["authority_hour_id"] for e in selected_entries})}
            for entry in selected_entries:
                series = definitions[entry["series_id"]]
                _, model = CANDIDATE_FIELDS[series.family]
                record_decision(
                    series=series,
                    authority_hour=hours[entry["authority_hour_id"]], outcome="selected",
                    reviewed_evidence=entry["evidence"], reason=stored_reason, reviewer=reviewer,
                    candidate=model.objects.get(pk=entry["candidates"][0]["id"]),
                )
            # Also detect changed payload/status/evidence or history during the batch.
            _, _, final_state = _check_live(report, reviewer, stored_reason)
            if final_state != "reused":
                raise InitialSelectionError("Batch verification failed; all new decisions rolled back.")
    count = len(selected_entries)
    return {"sha256": reviewed_sha256, "reused": state == "reused",
            "created_decisions": count if state == "new" else 0, "verified_decisions": count}
