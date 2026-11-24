"""Digest-bound initial review and compact frozen-snapshot selection for annual EIA studies."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
import hashlib
import io
from itertools import batched
import json
from pathlib import Path
import re

from django.db import transaction
from django.utils import timezone

from gridforecast.ingestion.eia_study import (
    AUTHORITIES, BILATERAL_COUNTERPARTIES, read_eia_study_bilateral, read_eia_study_demand,
    read_eia_study_generation, read_eia_study_sources, read_eia_study_total_interchange,
)
from gridforecast.ingestion.eia_study_demand import (
    FUEL_IMPORT, FUEL_PRODUCTS, GENERATION_PRODUCTS, PERIODS, PRODUCTS, STUDY_PRODUCTS, TOTAL_INTERCHANGE_PRODUCTS,
    verify_study_bilateral_interchange_import, verify_study_demand_import, verify_study_fuel_generation_import,
    verify_study_generation_import, verify_study_total_interchange_import,
)
from gridforecast.models import (
    AggregateGenerationObservation, BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation,
    ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition, SourceRecord,
    TotalInterchangeObservation,
)
from gridforecast.models.revisions import CANDIDATE_FIELDS, _valid_evidence_snapshot


SCHEMA = "gridforecast-initial-study-demand-forecast-review-v1"
GENERATION_SCHEMA = "gridforecast-initial-study-aggregate-generation-review-v1"
APPROVAL_MANIFEST_SCHEMA = "gridforecast-study-selection-approval-v1"
APPROVAL_SUMMARY_SCHEMA = "gridforecast-study-selection-summary-v1"
APPROVAL_POLICY = "single-verified-candidate-and-declared-blanks-v1"
STREAM_DOMAIN = b"gridforecast-study-selection-stream-v1\n"
APPROVAL_BATCH_SIZE = 5000
SELECT = "proposed_selection"
BLANK = "reported_blank"
BLOCKED = "blocked"
ABSENT = "absent_source_hour"
REJECTED = "rejected_candidate"
UNREVIEWED_BLOCKED = "unreviewed_or_blocked"
DISPOSITIONS = (SELECT, BLANK, ABSENT, REJECTED, UNREVIEWED_BLOCKED)
COHORT_ORDER = (
    "demand_forecast",
    "aggregate_generation",
    "fuel_generation",
    "total_interchange",
    "bilateral_interchange",
)
POINTERS = {product: f"{CANDIDATE_FIELDS[family][0]}_id" for product, (family, _, _) in STUDY_PRODUCTS.items()}
ALL_POINTERS = tuple(f"{field}_id" for field, _ in CANDIDATE_FIELDS.values())


class StudyDemandSelectionError(ValueError):
    pass


@dataclass(frozen=True)
class StudyReview:
    schema: str
    label: str
    products: dict
    read_sources: Callable
    verify_import: Callable


def _demand_review():
    return StudyReview(SCHEMA, "study D/DF", PRODUCTS, read_eia_study_demand, verify_study_demand_import)


def _generation_review():
    return StudyReview(GENERATION_SCHEMA, "study NG", GENERATION_PRODUCTS,
                       read_eia_study_generation, verify_study_generation_import)


def _scope_filter(definitions):
    return {
        "series_id__in": definitions.values(),
        "authority_hour__interval_start_utc__gte": PERIODS["warmup"][0],
        "authority_hour__interval_start_utc__lt": PERIODS["target"][1],
    }


def _scoped_evidence(scope, run_ids, products):
    candidates, issues = defaultdict(list), defaultdict(list)
    extra_record_ids = set()
    for product, (_, model, _) in products.items():
        rows = model.objects.filter(**scope).order_by("pk").values(
            "id", "series_id", "authority_hour_id", "value_mw", "source_value_field", "source_record_id",
            "source_record__import_run_id",
        )
        for row in rows.iterator():
            key = (row.pop("series_id"), row.pop("authority_hour_id"))
            row["product"] = product
            row["import_run_id"] = row.pop("source_record__import_run_id")
            if row["import_run_id"] not in run_ids:
                extra_record_ids.add(row["source_record_id"])
            candidates[key].append(row)

    rows = QualityIssue.objects.filter(**scope).order_by("pk").values(
        "id", "series_id", "authority_hour_id", "code", "message", "source_record_id", "created_at",
        "source_record__import_run_id",
    )
    for row in rows.iterator():
        key = (row.pop("series_id"), row.pop("authority_hour_id"))
        row["import_run_id"] = row.pop("source_record__import_run_id")
        row["created_at"] = row["created_at"].isoformat()
        if row["source_record_id"] is not None and row["import_run_id"] not in run_ids:
            extra_record_ids.add(row["source_record_id"])
        issues[key].append(row)
    return candidates, issues, extra_record_ids


def _disposition(product, candidates, issues, run_ids):
    if len(candidates) == 1 and not issues:
        candidate = candidates[0]
        if candidate["product"] == product and candidate["import_run_id"] in run_ids:
            return SELECT
    if not candidates and len(issues) == 1:
        issue = issues[0]
        # Import replay already checked this diagnostic against the reported field and locator.
        if issue["code"] == QualityIssue.Code.MISSING and issue["import_run_id"] in run_ids:
            return BLANK
    return BLOCKED


def _entries_and_summary(hours, definitions, candidates, issues, run_ids, products):
    entries = []
    by_period = {}
    dispositions = {SELECT: 0, BLANK: 0, BLOCKED: 0}
    visited_keys = set()
    reports_pairs = len(products) > 1
    for period, (start, end) in PERIODS.items():
        by_period[period] = {}
        for authority in AUTHORITIES:
            counts = {"expected_hours": 0, "expected_keys": 0, "by_product": {
                product: {SELECT: 0, BLANK: 0, BLOCKED: 0} for product in products
            }}
            if reports_pairs:
                counts["pairable_hours"] = 0
            by_period[period][authority] = counts
            for instant, hour_id in sorted(hours[authority].items()):
                if not start <= instant < end:
                    continue
                counts["expected_hours"] += 1
                counts["expected_keys"] += len(products)
                pairable = True
                for product in products:
                    series_id = definitions[authority, product]
                    key = (series_id, hour_id)
                    visited_keys.add(key)
                    retained, diagnostics = candidates.get(key, []), issues.get(key, [])
                    disposition = _disposition(product, retained, diagnostics, run_ids)
                    counts["by_product"][product][disposition] += 1
                    dispositions[disposition] += 1
                    pairable &= disposition == SELECT
                    entries.append({
                        "period": period, "authority": authority, "interval_start_utc": instant.isoformat(),
                        "product": product, "series_id": series_id, "authority_hour_id": hour_id,
                        "disposition": disposition, "candidates": retained, "quality_issues": diagnostics,
                        "evidence": {"candidate_ids": sorted(row["id"] for row in retained),
                                     "quality_issue_ids": [row["id"] for row in diagnostics]},
                    })
                if reports_pairs:
                    counts["pairable_hours"] += pairable

    if candidates.keys() - visited_keys or issues.keys() - visited_keys:
        raise StudyDemandSelectionError("Retained evidence links a study series to an incompatible hour.")
    summary = {"expected_keys": len(entries), "by_period": by_period,
               **{f"{disposition}_keys": count for disposition, count in dispositions.items()}}
    return entries, summary


def _snapshot(package, sources, study, *, directory, base_dir):
    runs, hours, definitions = study.verify_import(sources, directory=directory, base_dir=base_dir)
    run_ids = {run.pk for run in runs}
    scope = _scope_filter(definitions)
    candidates, issues, extra_record_ids = _scoped_evidence(scope, run_ids, study.products)
    entries, summary = _entries_and_summary(hours, definitions, candidates, issues, run_ids, study.products)

    records = SourceRecord.objects.filter(import_run_id__in=run_ids)
    if extra_record_ids:
        records = records | SourceRecord.objects.filter(pk__in=extra_record_ids)
    source_records = list(records.order_by("pk").values(
        "id", "import_run_id", "locator", "original_locator", "raw_payload",
    ).iterator())
    imports = ImportRun.objects.filter(pk__in={row["import_run_id"] for row in source_records} | run_ids)
    report = {
        "schema_version": study.schema, "manifest_sha256": package["manifest_sha256"],
        "scope": {"authorities": AUTHORITIES, "products": tuple(study.products),
                  **{period: [bound.isoformat() for bound in bounds] for period, bounds in PERIODS.items()}},
        "summary": summary,
        "sources": {source.parent.name: {"import_run_id": run.pk, **source.entry}
                    for source, run in zip(sources, runs, strict=True)},
        "imports": list(imports.order_by("pk").values(
            "id", "status", "parser_name", "parser_version", "configuration", "configuration_sha256",
            "artifact_id", "artifact__sha256",
        )),
        "entries": entries, "source_records": source_records,
    }
    return report, SelectionDecision.objects.filter(**scope)


def _report_bytes(report):
    def encode(value, **options):
        return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, **options).encode("ascii")

    # Keep the summary near the top and one row per line in the large arrays.
    stream = io.BytesIO()
    stream.write(b"{\n")
    for index, (key, value) in enumerate(report.items()):
        if index:
            stream.write(b",\n")
        stream.write(b"  " + encode(key) + b": ")
        if key in ("entries", "source_records"):
            stream.write(b"[\n")
            for row_index, row in enumerate(value):
                if row_index:
                    stream.write(b",\n")
                stream.write(b"    " + encode(row, separators=(",", ":")))
            stream.write(b"\n  ]")
        else:
            stream.write(encode(value, indent=2).replace(b"\n", b"\n  "))
    stream.write(b"\n}\n")
    return stream.getvalue()


def export_review(path, *, directory, base_dir):
    return _export_review(path, _demand_review(), directory=directory, base_dir=base_dir)


def export_generation_review(path, *, directory, base_dir):
    return _export_review(path, _generation_review(), directory=directory, base_dir=base_dir)


def _export_review(path, study, *, directory, base_dir):
    package, sources = study.read_sources(directory)
    with transaction.atomic():
        report, decisions = _snapshot(package, sources, study, directory=directory, base_dir=base_dir)
        if decisions.exists():
            raise StudyDemandSelectionError(f"An initial review requires empty {study.label} decision history.")
    data = _report_bytes(report)
    destination = Path(path)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except OSError as error:
        raise StudyDemandSelectionError(f"Cannot create review file (no overwrite): {destination}") from error
    return {"path": str(destination.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "summary": report["summary"]}


def _selected_entries(report):
    selected = {}
    for entry in report["entries"]:
        if entry["disposition"] == BLOCKED:
            count = report["summary"]["blocked_keys"]
            raise StudyDemandSelectionError(
                f"Review has {count} blocked keys. Inspect {entry['authority']}/{entry['interval_start_utc']}/"
                f"{entry['product']} and other blocked entries before applying this report."
            )
        if entry["disposition"] == SELECT:
            selected[entry["series_id"], entry["authority_hour_id"]] = entry
    if not selected:
        raise StudyDemandSelectionError("The report has no proposed selections.")
    return selected


def _verify_history(decisions, selected, reviewer, reason, *, label, expected_time=None):
    rows = decisions.values(
        "series_id", "authority_hour_id", "sequence", "outcome", "reviewed_evidence",
        "reviewer", "reason", "decided_at", *ALL_POINTERS,
    )
    seen = set()
    batch_time = expected_time
    for row in rows.iterator():
        key = (row["series_id"], row["authority_hour_id"])
        entry = selected.get(key)
        if entry is None or key in seen:
            raise StudyDemandSelectionError(f"Unrelated or intervening {label} decision history.")
        seen.add(key)
        pointer = POINTERS[entry["product"]]
        candidate_id = entry["candidates"][0]["id"]
        if batch_time is None:
            batch_time = row["decided_at"]
        if (row["sequence"] != 1 or row["outcome"] != SelectionDecision.Outcome.SELECTED
                or row["reviewer"] != reviewer or row["reason"] != reason
                or not _valid_evidence_snapshot(row["reviewed_evidence"])
                or row["reviewed_evidence"] != entry["evidence"]
                or any(row[field] != (candidate_id if field == pointer else None) for field in ALL_POINTERS)
                or row["decided_at"] is None or timezone.is_naive(row["decided_at"])
                or row["decided_at"] != batch_time):
            raise StudyDemandSelectionError(f"Unrelated or intervening {label} decision history.")
    if not seen and expected_time is None:
        return False
    if seen != selected.keys():
        raise StudyDemandSelectionError(f"Incomplete {label} decision history. The batch was not repaired.")
    return True


def _append_selections(selected, reviewer, reason, decided_at):
    # The verified snapshot supplies the matching typed candidate, series/hour,
    # complete evidence, and succeeded import. SQLite also enforces ledger keys.
    for batch in batched(selected.items(), APPROVAL_BATCH_SIZE):
        SelectionDecision.objects.bulk_create([
            SelectionDecision(
                series_id=series_id, authority_hour_id=hour_id, sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED, reviewed_evidence=entry["evidence"],
                reviewer=reviewer, reason=reason, decided_at=decided_at,
                **{POINTERS[entry["product"]]: entry["candidates"][0]["id"]},
            )
            for (series_id, hour_id), entry in batch
        ])


def apply_review(path, *, directory, base_dir, reviewed_sha256, reviewer, reason):
    return _apply_review(path, _demand_review(), directory=directory, base_dir=base_dir,
                         reviewed_sha256=reviewed_sha256, reviewer=reviewer, reason=reason)


def apply_generation_review(path, *, directory, base_dir, reviewed_sha256, reviewer, reason):
    return _apply_review(path, _generation_review(), directory=directory, base_dir=base_dir,
                         reviewed_sha256=reviewed_sha256, reviewer=reviewer, reason=reason)


def _apply_review(path, study, *, directory, base_dir, reviewed_sha256, reviewer, reason):
    if not isinstance(reviewed_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", reviewed_sha256) is None:
        raise StudyDemandSelectionError("Supply the reviewed file's 64-character lowercase SHA-256.")
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 120:
        raise StudyDemandSelectionError("Supply a nonblank reviewer of at most 120 characters.")
    if not isinstance(reason, str) or not reason.strip():
        raise StudyDemandSelectionError("Supply a nonblank review reason.")
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise StudyDemandSelectionError("Cannot read the reviewed file.") from error
    if hashlib.sha256(data).hexdigest() != reviewed_sha256:
        raise StudyDemandSelectionError("Reviewed SHA-256 does not match the file bytes.")

    package, sources = study.read_sources(directory)
    stored_reason = f"{reason}\nReview SHA-256: {reviewed_sha256}"
    with transaction.atomic():
        report, decisions = _snapshot(package, sources, study, directory=directory, base_dir=base_dir)
        if _report_bytes(report) != data:
            raise StudyDemandSelectionError("Review no longer matches the exact study scope and live evidence.")
        selected = _selected_entries(report)
        count = len(selected)
        summary = report["summary"]
        reused = _verify_history(decisions, selected, reviewer, stored_reason, label=study.label)
        if not reused:
            decided_at = timezone.now()
            _append_selections(selected, reviewer, stored_reason, decided_at)
            del report, selected
            final_report, decisions = _snapshot(package, sources, study, directory=directory, base_dir=base_dir)
            if _report_bytes(final_report) != data:
                raise StudyDemandSelectionError("Study evidence changed during application. The batch was rolled back.")
            _verify_history(decisions, _selected_entries(final_report), reviewer, stored_reason,
                            label=study.label, expected_time=decided_at)
    return {"sha256": reviewed_sha256, "selected_keys": count, "reused": reused, "summary": summary}


@dataclass(frozen=True)
class CohortSpec:
    name: str
    read_sources: Callable
    verify_import: Callable
    models: tuple
    allows_declared_absent: bool
    bilateral: bool = False
    products: dict | None = None


COHORT_SPECS = {
    "demand_forecast": CohortSpec(
        "demand_forecast", read_eia_study_demand, verify_study_demand_import,
        (DemandObservation, PublishedForecastObservation), False, products=PRODUCTS,
    ),
    "aggregate_generation": CohortSpec(
        "aggregate_generation", read_eia_study_generation, verify_study_generation_import,
        (AggregateGenerationObservation,), False, products=GENERATION_PRODUCTS,
    ),
    "fuel_generation": CohortSpec(
        "fuel_generation", partial(read_eia_study_sources, fields=FUEL_IMPORT.source_fields),
        verify_study_fuel_generation_import, (FuelGenerationObservation,), False, products=FUEL_PRODUCTS,
    ),
    "total_interchange": CohortSpec(
        "total_interchange", read_eia_study_total_interchange, verify_study_total_interchange_import,
        (TotalInterchangeObservation,), False, products=TOTAL_INTERCHANGE_PRODUCTS,
    ),
    "bilateral_interchange": CohortSpec(
        "bilateral_interchange", read_eia_study_bilateral, verify_study_bilateral_interchange_import,
        (BilateralInterchangeObservation,), True, bilateral=True,
    ),
}


def _canonical_update(hasher, payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    hasher.update(encoded)
    hasher.update(b"\n")


def _ordered_series_by_authority(spec, definitions):
    ordered = {}
    for authority in AUTHORITIES:
        if spec.bilateral:
            ordered[authority] = [
                (definitions[authority, cp], SeriesDefinition.Family.BILATERAL_INTERCHANGE, "BI", cp)
                for cp in BILATERAL_COUNTERPARTIES[authority]
            ]
        else:
            ordered[authority] = [
                (definitions[authority, product], spec.products[product][0], product, "")
                for product in sorted(spec.products)
            ]
    return ordered


def _classify_key(key_candidates, key_issues, run_ids, *, expected_product, allows_declared_absent):
    if len(key_candidates) == 1 and not key_issues:
        _, _, _, _, ir_id, prod = key_candidates[0]
        if prod == expected_product and ir_id in run_ids:
            return SELECT
        return UNREVIEWED_BLOCKED
    if not key_candidates and len(key_issues) == 1:
        _, code, _, sr_id, ir_id = key_issues[0]
        if sr_id is not None and ir_id in run_ids:
            if code == QualityIssue.Code.MISSING:
                return BLANK
            if code in (QualityIssue.Code.INVALID_NUMERIC, QualityIssue.Code.UNSUPPORTED_PRECISION):
                return REJECTED
        return UNREVIEWED_BLOCKED
    if not key_candidates and not key_issues:
        return ABSENT if allows_declared_absent else UNREVIEWED_BLOCKED
    return UNREVIEWED_BLOCKED


def _verify_cached_import_runs(runs):
    run_ids = [run.pk for run in runs]
    live_runs = {
        row["pk"]: row
        for row in ImportRun.objects.filter(pk__in=run_ids).values(
            "pk", "status", "record_count", "configuration_sha256", "artifact__sha256",
        )
    }
    if len(live_runs) != len(runs):
        raise StudyDemandSelectionError("Study evidence changed during application. The batch was rolled back.")
    for run in runs:
        live = live_runs.get(run.pk)
        if (
            live is None
            or live["status"] != ImportRun.Status.SUCCEEDED
            or live["record_count"] != run.record_count
            or live["configuration_sha256"] != run.configuration_sha256
            or live["artifact__sha256"] != run.artifact.sha256
        ):
            raise StudyDemandSelectionError("Study evidence changed during application. The batch was rolled back.")


def _evaluate_cohort_with_runs(spec, package, sources, *, directory, base_dir, verified_import=None):
    if verified_import is None:
        runs, hours, definitions = spec.verify_import(sources, directory=directory, base_dir=base_dir)
    else:
        runs, hours, definitions = verified_import
        _verify_cached_import_runs(runs)
    run_ids = {run.pk for run in runs}
    ordered_series = _ordered_series_by_authority(spec, definitions)
    series_ids = [sid for entries in ordered_series.values() for sid, _, _, _ in entries]
    scope = {
        "series_id__in": series_ids,
        "authority_hour__interval_start_utc__gte": min(start for start, _ in PERIODS.values()),
        "authority_hour__interval_start_utc__lt": max(end for _, end in PERIODS.values()),
    }

    candidates = defaultdict(list)
    extra_run_ids = set()
    for model in spec.models:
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
        .values_list("pk", "locator").iterator(chunk_size=APPROVAL_BATCH_SIZE)
    )

    hasher = hashlib.sha256(STREAM_DOMAIN)
    _canonical_update(hasher, {
        "cohort": spec.name,
        "policy_version": APPROVAL_POLICY,
        "manifest_sha256": package["manifest_sha256"],
        "scope": {period: [bound.isoformat() for bound in bounds] for period, bounds in PERIODS.items()},
        "runs": sorted(run_meta[run.pk] for run in runs),
    })

    counts = {"expected": 0, **{d: 0 for d in DISPOSITIONS}}
    by_period = {}
    absent_by_series = {}
    selected_rows = {}
    rejected_samples, blocked_samples = [], []
    visited_keys = set()

    for period, (start, end) in PERIODS.items():
        period_counts = {"expected": 0, **{d: 0 for d in DISPOSITIONS}}
        by_period[period] = period_counts
        period_absent = defaultdict(int)
        for authority in AUTHORITIES:
            sorted_hours = sorted(
                ((instant, hid, instant.isoformat()) for instant, hid in hours[authority].items() if start <= instant < end),
                key=lambda item: item[0],
            )
            for series_id, family, product, counterparty in ordered_series[authority]:
                pointer_field = f"{CANDIDATE_FIELDS[family][0]}_id"
                series_key = f"{authority}:{product}:{counterparty}"
                for _, hour_id, instant_iso in sorted_hours:
                    key = (series_id, hour_id)
                    visited_keys.add(key)
                    key_candidates = candidates.get(key, ())
                    key_issues = issues.get(key, ())
                    disposition = _classify_key(
                        key_candidates, key_issues, run_ids,
                        expected_product=product, allows_declared_absent=spec.allows_declared_absent,
                    )
                    counts["expected"] += 1
                    counts[disposition] += 1
                    period_counts["expected"] += 1
                    period_counts[disposition] += 1

                    if disposition == SELECT:
                        cid, val, field, sr_id, ir_id, _ = key_candidates[0]
                        art_sha, _, _, cfg_sha = run_meta[ir_id]
                        row_payload = [record_locators[sr_id], field, val, art_sha, cfg_sha]
                        selected_rows[key] = (pointer_field, cid)
                    elif disposition in (BLANK, REJECTED):
                        _, code, msg, sr_id, ir_id = key_issues[0]
                        art_sha, _, _, cfg_sha = run_meta[ir_id]
                        row_payload = [record_locators[sr_id], code, msg, art_sha, cfg_sha]
                        if disposition == REJECTED and len(rejected_samples) < 20:
                            rejected_samples.append({
                                "period": period, "authority": authority, "product": product,
                                "counterparty": counterparty, "interval_start_utc": instant_iso,
                                "code": code, "message": msg, "locator": record_locators[sr_id],
                            })
                    elif disposition == ABSENT:
                        row_payload = []
                        period_absent[series_key] += 1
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
                                "period": period, "authority": authority, "product": product,
                                "counterparty": counterparty, "interval_start_utc": instant_iso,
                                "candidate_count": len(key_candidates), "issue_count": len(key_issues),
                            })

                    _canonical_update(
                        hasher,
                        [period, authority, family, product, counterparty, instant_iso, disposition, row_payload],
                    )
        if period_absent:
            absent_by_series[period] = dict(sorted(period_absent.items()))

    if candidates.keys() - visited_keys or issues.keys() - visited_keys:
        raise StudyDemandSelectionError("Retained evidence links a study series to an incompatible hour.")

    decisions = SelectionDecision.objects.filter(**scope)
    summary = {
        "cohort": spec.name,
        "policy_version": APPROVAL_POLICY,
        "evidence_sha256": hasher.hexdigest(),
        "counts": counts,
        "by_period": by_period,
        "absent_by_series": absent_by_series,
        "rejected_samples": rejected_samples,
        "blocked_samples": blocked_samples,
        "existing_decisions": decisions.count(),
    }
    return summary, selected_rows, decisions, (runs, hours, definitions)


def _evaluate_cohort(spec, package, sources, *, directory, base_dir):
    summary, selected_rows, decisions, _ = _evaluate_cohort_with_runs(
        spec, package, sources, directory=directory, base_dir=base_dir,
    )
    return summary, selected_rows, decisions


def _resolve_cohorts(cohorts):
    if cohorts is None:
        return COHORT_ORDER
    if isinstance(cohorts, str):
        cohorts = COHORT_ORDER if cohorts == "all" else (cohorts,)
    resolved = tuple(cohorts)
    unknown = [c for c in resolved if c not in COHORT_SPECS]
    if not resolved or unknown:
        raise StudyDemandSelectionError(f"Unsupported study selection cohort(s): {', '.join(unknown) or 'none'}.")
    return tuple(c for c in COHORT_ORDER if c in set(resolved))


def inspect_study_selection(*, cohorts=COHORT_ORDER, directory, base_dir):
    """Compute read-only streaming digests and 5-state disposition summaries."""
    target_cohorts = _resolve_cohorts(cohorts)
    manifest_sha = None
    cohort_summaries = {}
    with transaction.atomic():
        for name in target_cohorts:
            spec = COHORT_SPECS[name]
            package, sources = spec.read_sources(directory)
            if manifest_sha is None:
                manifest_sha = package["manifest_sha256"]
            summary, _, _ = _evaluate_cohort(spec, package, sources, directory=directory, base_dir=base_dir)
            cohort_summaries[name] = summary
    return {
        "schema_version": APPROVAL_SUMMARY_SCHEMA,
        "eia_manifest_sha256": manifest_sha,
        "cohorts": cohort_summaries,
    }


def export_study_selection_summary(path, *, cohorts=COHORT_ORDER, directory, base_dir):
    summary = inspect_study_selection(cohorts=cohorts, directory=directory, base_dir=base_dir)
    data = (json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    destination = Path(path)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except OSError as error:
        raise StudyDemandSelectionError(f"Cannot create summary file (no overwrite): {destination}") from error
    return {"path": str(destination.resolve()), "sha256": hashlib.sha256(data).hexdigest(), "summary": summary}


def _validate_approval_entry(name, entry):
    required_keys = {"policy_version", "evidence_sha256", "counts", "absent_by_series",
                     "reviewer", "reason", "approved_at_utc"}
    if not isinstance(entry, dict) or set(entry) != required_keys:
        raise StudyDemandSelectionError(f"Approval entry for {name} does not match the required schema.")
    if entry["policy_version"] != APPROVAL_POLICY:
        raise StudyDemandSelectionError(f"Unsupported approval policy_version for {name}.")
    if not isinstance(entry["evidence_sha256"], str) or re.fullmatch(r"[0-9a-f]{64}", entry["evidence_sha256"]) is None:
        raise StudyDemandSelectionError(f"Invalid evidence_sha256 for {name}.")
    counts = entry["counts"]
    expected_count_keys = {"expected", *DISPOSITIONS}
    if (not isinstance(counts, dict) or set(counts) != expected_count_keys
            or any(type(v) is not int or v < 0 for v in counts.values())):
        raise StudyDemandSelectionError(f"Invalid counts map in approval entry for {name}.")
    absent = entry["absent_by_series"]
    if not isinstance(absent, dict) or any(
        not isinstance(p, str) or not isinstance(m, dict)
        or any(not isinstance(k, str) or type(v) is not int or v <= 0 for k, v in m.items())
        for p, m in absent.items()
    ):
        raise StudyDemandSelectionError(f"Invalid absent_by_series declaration for {name}.")
    reviewer, reason, approved_at = entry["reviewer"], entry["reason"], entry["approved_at_utc"]
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 120:
        raise StudyDemandSelectionError(f"Supply a nonblank reviewer of at most 120 characters for {name}.")
    if not isinstance(reason, str) or not reason.strip():
        raise StudyDemandSelectionError(f"Supply a nonblank approval reason for {name}.")
    if not isinstance(approved_at, str):
        raise StudyDemandSelectionError(f"Supply a valid UTC ISO approved_at_utc timestamp for {name}.")
    try:
        parsed_time = datetime.fromisoformat(approved_at)
    except ValueError as error:
        raise StudyDemandSelectionError(f"Supply a valid ISO approved_at_utc timestamp for {name}.") from error
    if parsed_time.tzinfo is None or parsed_time.utcoffset() is None:
        raise StudyDemandSelectionError(f"approved_at_utc must be timezone-aware for {name}.")


def _parse_approval_manifest(approval_path, *, cohorts):
    try:
        raw = Path(approval_path).read_bytes()
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise StudyDemandSelectionError("Cannot read a valid JSON approval manifest.") from error
    required_top = {"schema_version", "eia_manifest_sha256", "cohorts"}
    allowed_top = required_top | {"noaa_weather"}
    if not isinstance(manifest, dict) or not required_top <= set(manifest) or not set(manifest) <= allowed_top:
        raise StudyDemandSelectionError("Approval manifest fields do not match the declared schema.")
    if manifest["schema_version"] != APPROVAL_MANIFEST_SCHEMA:
        raise StudyDemandSelectionError("Unsupported approval manifest schema_version.")
    eia_sha = manifest["eia_manifest_sha256"]
    if not isinstance(eia_sha, str) or re.fullmatch(r"[0-9a-f]{64}", eia_sha) is None:
        raise StudyDemandSelectionError("Approval manifest eia_manifest_sha256 must be a 64-character SHA-256.")
    entries = manifest["cohorts"]
    if not isinstance(entries, dict) or not entries:
        raise StudyDemandSelectionError("Approval manifest must contain at least one cohort entry.")
    unknown = set(entries) - set(COHORT_SPECS)
    if unknown:
        raise StudyDemandSelectionError(f"Approval manifest contains unsupported cohorts: {', '.join(sorted(unknown))}.")
    if cohorts is None or cohorts == "all":
        target_cohorts = tuple(c for c in COHORT_ORDER if c in entries)
    else:
        target_cohorts = _resolve_cohorts(cohorts)
        missing = [c for c in target_cohorts if c not in entries]
        if missing:
            raise StudyDemandSelectionError(f"Approval manifest omits requested cohort(s): {', '.join(missing)}.")
    for name in target_cohorts:
        _validate_approval_entry(name, entries[name])
    return manifest, target_cohorts


def _verify_compact_history(decisions, selected_rows, reviewer, stored_reason, *, label, expected_time=None):
    rows = decisions.values_list(
        "series_id", "authority_hour_id", "sequence", "outcome", "reviewed_evidence",
        "reviewer", "reason", "decided_at", *ALL_POINTERS,
    )
    pointer_index = {name: idx for idx, name in enumerate(ALL_POINTERS)}
    seen = set()
    batch_time = expected_time
    for row in rows.iterator(chunk_size=APPROVAL_BATCH_SIZE):
        series_id, hour_id, sequence, outcome, evidence, row_reviewer, row_reason, decided_at, *pointers = row
        key = (series_id, hour_id)
        expected = selected_rows.get(key)
        if expected is None or key in seen:
            raise StudyDemandSelectionError(f"Unrelated or intervening {label} decision history.")
        seen.add(key)
        pointer_name, candidate_id = expected
        expected_idx = pointer_index[pointer_name]
        if batch_time is None:
            batch_time = decided_at
        if (sequence != 1 or outcome != SelectionDecision.Outcome.SELECTED
                or row_reviewer != reviewer or row_reason != stored_reason
                or not _valid_evidence_snapshot(evidence)
                or evidence != {"candidate_ids": [candidate_id], "quality_issue_ids": []}
                or any(val != (candidate_id if idx == expected_idx else None) for idx, val in enumerate(pointers))
                or decided_at is None or timezone.is_naive(decided_at) or decided_at != batch_time):
            raise StudyDemandSelectionError(f"Unrelated or intervening {label} decision history.")
    if not seen and expected_time is None:
        return False
    if seen != selected_rows.keys():
        raise StudyDemandSelectionError(f"Incomplete {label} decision history. The batch was not repaired.")
    return True


def _append_compact_selections(selected_rows, reviewer, stored_reason, decided_at):
    for batch in batched(selected_rows.items(), APPROVAL_BATCH_SIZE):
        SelectionDecision.objects.bulk_create([
            SelectionDecision(
                series_id=series_id,
                authority_hour_id=hour_id,
                sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED,
                reviewed_evidence={"candidate_ids": [candidate_id], "quality_issue_ids": []},
                reviewer=reviewer,
                reason=stored_reason,
                decided_at=decided_at,
                **{pointer_field: candidate_id},
            )
            for (series_id, hour_id), (pointer_field, candidate_id) in batch
        ])


def apply_study_selection_approval(approval_path, *, cohorts=None, directory, base_dir):
    """Apply or verify replay of an explicit compact approval manifest across study cohorts."""
    manifest, target_cohorts = _parse_approval_manifest(approval_path, cohorts=cohorts)
    results = {}
    with transaction.atomic():
        for name in target_cohorts:
            spec = COHORT_SPECS[name]
            entry = manifest["cohorts"][name]
            package, sources = spec.read_sources(directory)
            if package["manifest_sha256"] != manifest["eia_manifest_sha256"]:
                raise StudyDemandSelectionError("Approval manifest eia_manifest_sha256 disagrees with verified study package.")
            live, selected_rows, decisions, verified_import = _evaluate_cohort_with_runs(
                spec, package, sources, directory=directory, base_dir=base_dir,
            )
            if live["counts"][UNREVIEWED_BLOCKED] > 0:
                raise StudyDemandSelectionError(
                    f"Cohort {name} has {live['counts'][UNREVIEWED_BLOCKED]} unreviewed or blocked keys; "
                    "unattended selection halted."
                )
            if live["counts"][REJECTED] > 0:
                raise StudyDemandSelectionError(
                    f"Cohort {name} has {live['counts'][REJECTED]} rejected candidate keys; "
                    "explicit review/exclusion is required."
                )
            if (entry["evidence_sha256"] != live["evidence_sha256"]
                    or entry["counts"] != live["counts"]
                    or entry["absent_by_series"] != live["absent_by_series"]):
                raise StudyDemandSelectionError(f"Approval manifest for {name} does not match live verified evidence.")
            selected_count = len(selected_rows)
            if not selected_count:
                raise StudyDemandSelectionError(f"Cohort {name} has no proposed selections.")
            reviewer = entry["reviewer"]
            stored_reason = f"{entry['reason']}\nApproval Evidence SHA-256: {live['evidence_sha256']}"
            reused = _verify_compact_history(decisions, selected_rows, reviewer, stored_reason, label=name)
            if not reused:
                decided_at = timezone.now()
                _append_compact_selections(selected_rows, reviewer, stored_reason, decided_at)
                del selected_rows
                after_live, after_selected, after_decisions, _ = _evaluate_cohort_with_runs(
                    spec, package, sources, directory=directory, base_dir=base_dir,
                    verified_import=verified_import,
                )
                if (after_live["evidence_sha256"] != live["evidence_sha256"]
                        or after_live["counts"] != live["counts"]
                        or after_live["absent_by_series"] != live["absent_by_series"]):
                    raise StudyDemandSelectionError("Study evidence changed during application. The batch was rolled back.")
                _verify_compact_history(
                    after_decisions, after_selected, reviewer, stored_reason,
                    label=name, expected_time=decided_at,
                )
            results[name] = {
                "evidence_sha256": live["evidence_sha256"],
                "selected_keys": selected_count,
                "reused": reused,
                "counts": live["counts"],
                "absent_by_series": live["absent_by_series"],
            }
    return {"eia_manifest_sha256": manifest["eia_manifest_sha256"], "cohorts": results}
