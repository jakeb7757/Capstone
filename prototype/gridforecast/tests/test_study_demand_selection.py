import hashlib
import io
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase
from django.utils import timezone

from gridforecast import study_demand_selection as review
from gridforecast.ingestion import eia_study_demand as importer
from gridforecast.ingestion.eia_study import (
    AUTHORITIES, MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START, StudyDemandRow, StudyDemandSource,
)
from gridforecast.models import (
    AuthorityHour, DemandObservation, ImportRun, PublishedForecastObservation, QualityIssue,
    SelectionDecision, SourceRecord,
)
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


class StudyDemandSelectionTests(TransactionTestCase):
    command = "review_eia_study_demand_selection"
    reviewer = "Isolated test reviewer"
    reason = "Review fixture evidence"

    def setUp(self):
        self.directory = settings.BASE_DIR / STUDY_DIRECTORY
        self.report_path = Path(self.enterContext(TemporaryDirectory())) / "review.json"
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=1)
        periods = {"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)}
        manifest = json.loads((self.directory / MANIFEST_NAME).read_bytes())
        package = {"manifest_sha256": hashlib.sha256(b"fixture").hexdigest(),
                   "expected_authority_hours": {"target": 3, "warmup": 3}}
        self.sources = [StudyDemandSource(parent, manifest["sources"][parent.name], [])
                        for parent in PARENTS if parent.family != "INTERCHANGE"]
        balance = self.sources[0]
        for index, authority in enumerate(AUTHORITIES, 2):
            blank = authority == "ERCO"
            balance.rows.append(StudyDemandRow(
                authority, TARGET_START, f"extract-record:{index}",
                {"source_file": balance.parent.name, "parent_record": str(index + 10)},
                {"Balancing Authority": authority, "UTC Time at End of Hour": self.end.isoformat(),
                 "Demand (MW)": "" if blank else "-10", "Demand Forecast (MW)": "0"},
            ))
        for source in self.sources[2:]:
            authority = source.parent.authority
            source.rows.append(StudyDemandRow(
                authority, self.warmup, f"{authority}.xlsx:Published Hourly Data:row:2",
                {"source_file": source.parent.name, "row": "2", "cells": {"UTC time": "B2", "Demand forecast": "F2"}},
                {"UTC time": "45658", "Demand": "25", "Demand forecast": None if authority == "MISO" else "20"},
            ))
        self.enterContext(patch.multiple(importer, WARMUP_START=self.warmup, TARGET_END=self.end, PERIODS=periods))
        self.enterContext(patch.object(review, "PERIODS", periods))
        self.enterContext(patch.object(importer, "read_eia_study_demand", return_value=(package, self.sources)))
        self.enterContext(patch.object(review, "read_eia_study_demand", return_value=(package, self.sources)))

    def load(self):
        return importer.import_study_demand(self.directory, base_dir=settings.BASE_DIR)

    def export(self, path=None):
        path = path or self.report_path
        stdout = io.StringIO()
        call_command(self.command, "--export", str(path), stdout=stdout)
        result = json.loads(stdout.getvalue())
        self.assertEqual(result["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        return result

    def apply(self, digest, *, reviewer=None, reason=None):
        stdout = io.StringIO()
        call_command(self.command, "--apply", str(self.report_path), "--reviewed-sha256", digest,
                     "--reviewer", reviewer if reviewer is not None else self.reviewer,
                     "--reason", reason if reason is not None else self.reason, stdout=stdout)
        return json.loads(stdout.getvalue())

    def target_demand(self):
        return DemandObservation.objects.get(series__authority__code="SWPP", authority_hour__interval_start_utc=TARGET_START)

    def add_issue(self, series_id, hour_id):
        return QualityIssue.objects.create(series_id=series_id, authority_hour_id=hour_id,
                                           code=QualityIssue.Code.ANOMALY, message="Added issue", created_at=timezone.now())

    def test_export_contains_verified_blanks_and_original_lineage_without_writes(self):
        self.load()
        result = self.export()
        other_path = self.report_path.with_name("other.json")
        self.assertEqual(self.export(other_path)["sha256"], result["sha256"])
        self.assertEqual(other_path.read_bytes(), self.report_path.read_bytes())
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            self.export()
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertEqual(ImportRun.objects.count(), 5)
        self.assertEqual(SourceRecord.objects.count(), 6)
        summary = result["summary"]
        self.assertEqual(summary["expected_keys"], 12)
        self.assertEqual(summary["proposed_selection_keys"], 10)
        self.assertEqual(summary["reported_blank_keys"], 2)
        self.assertEqual(summary["blocked_keys"], 0)
        self.assertEqual(summary["by_period"]["target"]["SWPP"]["pairable_hours"], 1)
        self.assertEqual(summary["by_period"]["target"]["ERCO"]["pairable_hours"], 0)
        report = json.loads(self.report_path.read_bytes())
        records = {record["id"]: record for record in report["source_records"]}
        blanks = {entry["product"]: entry for entry in report["entries"] if entry["disposition"] == review.BLANK}
        csv = records[blanks["D"]["quality_issues"][0]["source_record_id"]]
        workbook = records[blanks["DF"]["quality_issues"][0]["source_record_id"]]
        self.assertEqual(csv["raw_payload"]["Demand (MW)"], "")
        self.assertEqual(csv["original_locator"]["parent_record"], "14")
        self.assertIsNone(workbook["raw_payload"]["Demand forecast"])
        self.assertEqual(workbook["original_locator"]["cells"]["Demand forecast"], "F2")

    def test_apply_and_exact_replay_preserve_typed_decisions_and_blanks(self):
        initial_import = self.load()
        digest = self.export()["sha256"]
        first = self.apply(digest)
        self.assertFalse(first["reused"])
        self.assertEqual(first["selected_keys"], 10)
        history = list(SelectionDecision.objects.order_by("pk").values())
        self.assertEqual(len(history), 10)
        self.assertEqual(self.apply(digest), {**first, "reused": True})
        self.assertEqual(self.load(), {**initial_import, "reused": True})
        self.assertEqual(list(SelectionDecision.objects.order_by("pk").values()), history)
        self.assertEqual({row["sequence"] for row in history}, {1})
        self.assertEqual({row["reason"] for row in history}, {f"{self.reason}\nReview SHA-256: {digest}"})
        for model, value in ((DemandObservation, -10), (PublishedForecastObservation, 0)):
            candidate = model.objects.filter(series__authority__code="SWPP", value_mw=value).get()
            self.assertEqual(current_selection(series=candidate.series, authority_hour=candidate.authority_hour),
                             (candidate, "selected"))
        blank = QualityIssue.objects.get(series__authority__code="ERCO")
        self.assertEqual(current_selection(series=blank.series, authority_hour=blank.authority_hour), (None, "no_decision"))
        with self.assertRaisesMessage(CommandError, "empty study D/DF decision history"):
            self.export(self.report_path.with_name("after.json"))
        with self.assertRaisesMessage(CommandError, "intervening"):
            self.apply(digest, reviewer="Different reviewer")
        with self.assertRaisesMessage(CommandError, "intervening"):
            self.apply(digest, reason="Different reason")

    def test_changed_file_and_missing_confirmation_cannot_apply(self):
        self.load()
        digest = self.export()["sha256"]
        with self.assertRaisesMessage(CommandError, "lowercase SHA-256"):
            self.apply("bad digest")
        with self.assertRaisesMessage(CommandError, "nonblank reviewer"):
            self.apply(digest, reviewer=" ")
        with self.assertRaisesMessage(CommandError, "nonblank review reason"):
            self.apply(digest, reason=" ")
        changed = self.report_path.read_bytes() + b"\n"
        self.report_path.write_bytes(changed)
        with self.assertRaisesMessage(CommandError, "does not match the file bytes"):
            self.apply(digest)
        with self.assertRaisesMessage(CommandError, "exact study scope and live evidence"):
            self.apply(hashlib.sha256(changed).hexdigest())
        self.assertFalse(SelectionDecision.objects.exists())

    def test_added_issue_changes_blank_evidence_and_blocks_fresh_batch(self):
        self.load()
        digest = self.export()["sha256"]
        blank = QualityIssue.objects.get(series__authority__code="ERCO")
        self.add_issue(blank.series_id, blank.authority_hour_id)
        with self.assertRaisesMessage(CommandError, "live evidence"):
            self.apply(digest)
        self.report_path = self.report_path.with_name("blocked.json")
        fresh = self.export()
        self.assertEqual(fresh["summary"]["blocked_keys"], 1)
        with self.assertRaisesMessage(CommandError, "1 blocked keys"):
            self.apply(fresh["sha256"])
        self.assertFalse(SelectionDecision.objects.exists())

    def test_equal_revision_makes_existing_decision_stale_and_refuses_replay(self):
        self.load()
        digest = self.export()["sha256"]
        self.apply(digest)
        candidate = self.target_demand()
        original = candidate.source_record
        run = ImportRun.objects.create(
            artifact=original.import_run.artifact, parser_name="later-fixture", parser_version="1",
            configuration_sha256=original.import_run.configuration_sha256, status=ImportRun.Status.SUCCEEDED,
            started_at=timezone.now(), finished_at=timezone.now(), record_count=1,
        )
        raw = SourceRecord.objects.create(import_run=run, locator=original.locator,
                                          original_locator=original.original_locator, raw_payload=original.raw_payload)
        DemandObservation.objects.create(series=candidate.series, authority_hour=candidate.authority_hour,
                                         source_record=raw, source_value_field=candidate.source_value_field,
                                         value_mw=candidate.value_mw)
        self.assertEqual(current_selection(series=candidate.series, authority_hour=candidate.authority_hour),
                         (None, "stale_evidence"))
        with self.assertRaisesMessage(CommandError, "live evidence"):
            self.apply(digest)
        self.assertEqual(SelectionDecision.objects.count(), 10)

    def test_requires_succeeded_cohort_and_intact_spine_and_raw_evidence(self):
        with self.assertRaisesMessage(CommandError, "study_import_required"):
            self.export()
        self.assertFalse(ImportRun.objects.exists())
        self.load()
        run = ImportRun.objects.order_by("pk").first()
        ImportRun.objects.filter(pk=run.pk).update(status=ImportRun.Status.FAILED)
        with self.assertRaisesMessage(CommandError, "import_not_reusable"):
            self.export()
        ImportRun.objects.filter(pk=run.pk).update(status=ImportRun.Status.SUCCEEDED)
        AuthorityHour.objects.filter(authority__code="SWPP", interval_start_utc=TARGET_START).update(
            interval_start_utc=TARGET_START + timedelta(minutes=1),
        )
        with self.assertRaisesMessage(CommandError, "spine_mismatch"):
            self.export()
        AuthorityHour.objects.filter(authority__code="SWPP", interval_start_utc=TARGET_START + timedelta(minutes=1)).update(
            interval_start_utc=TARGET_START,
        )
        SourceRecord.objects.filter(pk=self.target_demand().source_record_id).update(original_locator={"parent_record": "wrong"})
        with self.assertRaisesMessage(CommandError, "Retained raw evidence or original locator disagrees"):
            self.export()
        self.assertFalse(self.report_path.exists())
        self.assertFalse(SelectionDecision.objects.exists())

    def test_missing_source_cell_diagnostic_and_invalid_value_block(self):
        source = self.sources[0]
        row = source.rows[0]
        source.rows[0] = StudyDemandRow(row.authority, row.hour, row.locator, row.original_locator,
                                       {**row.payload, "Demand (MW)": "malformed"})
        self.load()
        exported = self.export()
        self.assertEqual(exported["summary"]["blocked_keys"], 1)
        with self.assertRaisesMessage(CommandError, "blocked keys"):
            self.apply(exported["sha256"])
        QualityIssue.objects.filter(code=QualityIssue.Code.MISSING).first().delete()
        with self.assertRaisesMessage(CommandError, "Retained numeric or conflict diagnostics disagree"):
            self.apply(exported["sha256"])
        self.assertFalse(SelectionDecision.objects.exists())

    def test_mixed_and_intervening_history_is_not_repaired(self):
        self.load()
        digest = self.export()["sha256"]
        candidate = self.target_demand()
        actual_append = review._append_selections

        def write_part(selected, reviewer, reason, decided_at):
            key = (candidate.series_id, candidate.authority_hour_id)
            actual_append({key: selected[key]}, reviewer, reason, decided_at)

        with patch.object(review, "_append_selections", side_effect=write_part):
            with self.assertRaisesMessage(CommandError, "Incomplete study D/DF decision history"):
                self.apply(digest)
        self.assertFalse(SelectionDecision.objects.exists())
        self.apply(digest)
        decision = record_decision(
            series=candidate.series, authority_hour=candidate.authority_hour,
            outcome=SelectionDecision.Outcome.UNRESOLVED,
            reviewed_evidence=evidence_snapshot(series=candidate.series, authority_hour=candidate.authority_hour),
            reviewer=self.reviewer, reason="A later review",
        )
        self.assertEqual(decision.sequence, 2)
        with self.assertRaisesMessage(CommandError, "intervening"):
            self.apply(digest)
        self.assertEqual(SelectionDecision.objects.count(), 11)

    def test_evidence_change_inside_apply_rolls_back_entire_batch(self):
        self.load()
        digest = self.export()["sha256"]
        candidate = self.target_demand()
        actual_append = review._append_selections

        def change_after_write(*args):
            actual_append(*args)
            self.add_issue(candidate.series_id, candidate.authority_hour_id)

        with patch.object(review, "_append_selections", side_effect=change_after_write):
            with self.assertRaisesMessage(CommandError, "changed during application"):
                self.apply(digest)
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertFalse(QualityIssue.objects.filter(code=QualityIssue.Code.ANOMALY).exists())
        self.assertEqual(self.apply(digest)["selected_keys"], 10)
