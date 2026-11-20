"""Digest-bound initial review of annual EIA demand, forecast, and generation evidence."""

import hashlib
import io
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from gridforecast.ingestion.eia_study import AUTHORITIES, read_eia_study_demand, read_eia_study_generation
from gridforecast.ingestion.eia_study_demand import (
    GENERATION_PRODUCTS, PERIODS, PRODUCTS, STUDY_PRODUCTS, verify_study_demand_import, verify_study_generation_import,
)
from gridforecast.models import ImportRun, QualityIssue, SelectionDecision, SourceRecord
from gridforecast.models.revisions import CANDIDATE_FIELDS, _valid_evidence_snapshot


SCHEMA = "gridforecast-initial-study-demand-forecast-review-v1"
GENERATION_SCHEMA = "gridforecast-initial-study-aggregate-generation-review-v1"
SELECT = "proposed_selection"
BLANK = "reported_blank"
BLOCKED = "blocked"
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
    SelectionDecision.objects.bulk_create([
        SelectionDecision(
            series_id=series_id, authority_hour_id=hour_id, sequence=1,
            outcome=SelectionDecision.Outcome.SELECTED, reviewed_evidence=entry["evidence"],
            reviewer=reviewer, reason=reason, decided_at=decided_at,
            **{POINTERS[entry["product"]]: entry["candidates"][0]["id"]},
        )
        for (series_id, hour_id), entry in selected.items()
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
