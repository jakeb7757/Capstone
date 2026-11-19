"""Explicit review boundary, all-or-nothing writes and replay (ADRs 0028 and 0040).

Synthetic reviewers below exercise the workflow; they are not human approvals.
The authentic acceptance test uses the committed source in an isolated database.
"""

from contextlib import chdir
from copy import deepcopy
from datetime import timedelta
import hashlib
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from gridforecast import initial_selection
from gridforecast.ingestion.eia_csv import (
    COUNTERPARTY_COLUMN, CSV_CONTRACT, DEFAULT_DIRECTORY, INTERCHANGE_CONTRACT, INTERCHANGE_COUNTERPARTIES,
    INTERCHANGE_DIRECTORY, SCOPE, START, TIME_CONTRACT, package_rows, read_package,
)
from gridforecast.ingestion.eia_import import (
    BILATERAL_INTERCHANGE_PARSER_NAME, BILATERAL_INTERCHANGE_PARSER_VERSION,
    FUEL_NUMERIC_CONTRACT, FUEL_PARSER_NAME, FUEL_PARSER_VERSION,
    TOTAL_INTERCHANGE_FIELD, TOTAL_INTERCHANGE_NUMERIC_CONTRACT,
    TOTAL_INTERCHANGE_PARSER_NAME, TOTAL_INTERCHANGE_PARSER_VERSION, import_slice,
)
from gridforecast.ingestion.electricity import register_candidate
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, BilateralInterchangeObservation, DemandObservation,
    FuelGenerationObservation, ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision,
    SeriesDefinition, SourceArtifact, SourceRecord, TotalInterchangeObservation,
)
from gridforecast.models.electricity import BILATERAL_INTERCHANGE_FIELD
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command_summary(command, *arguments):
    output = io.StringIO()
    call_command(command, *arguments, stdout=output)
    return json.loads(output.getvalue())


class ReviewFiles:
    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory(prefix="gridforecast-selection-test-")
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.path = self.workspace / "review.json"

    def export(self):
        return initial_selection.export_review(self.path)

    def apply(self, **overrides):
        options = {"reviewed_sha256": digest(self.path),
                   "reviewer": "Synthetic workflow test", "reason": "Synthetic reviewed fixture"}
        options.update(overrides)
        return initial_selection.apply_review(self.path, **options)

    def report(self):
        return json.loads(self.path.read_bytes())

    def write(self, report):
        self.path.write_text(json.dumps(report), encoding="utf-8")

    def apply_generation(self, report_path):
        return command_summary(
            "review_eia_generation_selection", "--apply", str(report_path),
            "--reviewed-sha256", digest(report_path),
            "--reviewer", "Synthetic generation reviewer", "--reason", "Synthetic generation review",
        )

    def export_fuel(self, report_path=None):
        return command_summary("review_eia_fuel_generation_selection", "--export", str(report_path or self.path))

    def apply_fuel(self, reviewed_sha256=None):
        return command_summary(
            "review_eia_fuel_generation_selection", "--apply", str(self.path),
            "--reviewed-sha256", reviewed_sha256 or digest(self.path),
            "--reviewer", "Synthetic fuel reviewer", "--reason", "Synthetic fuel review",
        )

    def export_total_interchange(self, report_path=None):
        return command_summary("review_eia_total_interchange_selection", "--export", str(report_path or self.path))

    def apply_total_interchange(self, report_path=None, *, reviewed_sha256=None, reviewer="TI fixture reviewer",
                                reason="TI fixture review"):
        path = report_path or self.path
        return command_summary(
            "review_eia_total_interchange_selection", "--apply", str(path),
            "--reviewed-sha256", reviewed_sha256 or digest(path), "--reviewer", reviewer, "--reason", reason,
        )

    def export_bilateral_interchange(self, report_path=None):
        return command_summary("review_eia_bilateral_interchange_selection", "--export", str(report_path or self.path))

    def apply_bilateral_interchange(self, report_path=None, *, reviewed_sha256=None, reviewer="BI fixture reviewer"):
        path = report_path or self.path
        return command_summary(
            "review_eia_bilateral_interchange_selection", "--apply", str(path),
            "--reviewed-sha256", reviewed_sha256 or digest(path), "--reviewer", reviewer,
            "--reason", "BI fixture review",
        )


class InitialSelectionTests(ReviewFiles, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.authority = Authority.objects.create(
            code="SWPP", name="Synthetic SWPP", operating_clock="America/Chicago")
        cls.series = {}
        for product, family in (("D", "demand"), ("DF", "published_forecast")):
            cls.series[product] = SeriesDefinition.objects.create(
                authority=cls.authority, product=product, family=family,
                units="MW", description="Synthetic initial selection fixture")
        cls.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=123)
        config = {"kind": "synthetic-initial-selection"}
        now = timezone.now()
        cls.import_run = ImportRun.objects.create(
            artifact=cls.artifact, parser_name="synthetic", parser_version="1",
            configuration=config, configuration_sha256=configuration_identity(config)[1],
            status="succeeded", started_at=now, finished_at=now, record_count=168)
        cls.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=cls.authority, interval_start_utc=START + timedelta(hours=i))
            for i in range(168)])
        cls.records = SourceRecord.objects.bulk_create([
            SourceRecord(import_run=cls.import_run, locator=f"synthetic-row:{i}",
                         original_locator={"row": str(i)}, raw_payload={"D": str(100 + i), "DF": str(110 + i)})
            for i in range(168)])
        for product, model, offset in (("D", DemandObservation, 100), ("DF", PublishedForecastObservation, 110)):
            model.objects.bulk_create([
                model(series=cls.series[product], authority_hour=hour, source_record=record,
                      source_value_field=product, value_mw=offset + i)
                for i, (hour, record) in enumerate(zip(cls.hours, cls.records, strict=True))])

    def issue(self):
        return QualityIssue.objects.create(series=self.series["D"], authority_hour=self.hours[0],
                                           code="anomaly", message="Synthetic issue", created_at=timezone.now())

    def alternative(self, value="100"):
        record = SourceRecord.objects.create(import_run=self.import_run, locator="synthetic-alternative",
                                            raw_payload={"D": value}, original_locator={"row": "alternative"})
        return DemandObservation.objects.create(
            series=self.series["D"], authority_hour=self.hours[0], source_record=record,
            source_value_field="D", value_mw=int(value))

    def decide(self, candidate=None, outcome="selected"):
        return record_decision(
            series=self.series["D"], authority_hour=self.hours[0], outcome=outcome,
            reviewed_evidence=evidence_snapshot(series=self.series["D"], authority_hour=self.hours[0]),
            reviewer="Synthetic unrelated review", reason="Synthetic earlier decision",
            candidate=candidate)

    def assert_blocked(self, message=None):
        count = SelectionDecision.objects.count()
        with self.assertRaises(initial_selection.InitialSelectionError) as error:
            self.apply()
        if message:
            self.assertIn(message, str(error.exception))
        self.assertEqual(SelectionDecision.objects.count(), count)

    def test_export_is_read_only_complete_ordered_and_contains_shared_lineage(self):
        with CaptureQueriesContext(connection) as queries:
            summary = self.export()
        self.assertFalse(any(q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")) for q in queries))
        report = self.report()
        self.assertEqual(summary["sha256"], digest(self.path))
        self.assertEqual((report["summary"]["expected_keys"], report["summary"]["blocked_keys"]), (336, 0))
        self.assertEqual([(e["interval_start_utc"], e["product"]) for e in report["entries"]],
                         sorted((e["interval_start_utc"], e["product"]) for e in report["entries"]))
        entry = report["entries"][0]
        self.assertEqual(entry["candidates"][0]["value_mw"], 100)
        self.assertEqual(entry["evidence"]["candidate_ids"], [entry["candidates"][0]["id"]])
        self.assertEqual(report["source_records"][0]["raw_payload"], {"D": "100", "DF": "110"})
        self.assertEqual(report["imports"][0]["configuration"], self.import_run.configuration)
        self.assertEqual(report["artifacts"][0]["sha256"], "a" * 64)
        self.assertIsNone(entry["latest_decision"])
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_export_refuses_overwrite_and_unwritable_path(self):
        self.export()
        before = self.path.read_bytes()
        with self.assertRaises(initial_selection.InitialSelectionError):
            self.export()
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(initial_selection.InitialSelectionError):
            initial_selection.export_review(self.workspace / "absent-directory" / "review.json")

    def test_export_and_apply_commands_work_from_another_directory(self):
        output = io.StringIO()
        with chdir(self.workspace):
            call_command("review_eia_selection", "--export", str(self.path), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["sha256"], digest(self.path))
        output = io.StringIO()
        call_command("review_eia_selection", "--apply", str(self.path), "--reviewed-sha256", digest(self.path),
                     "--reviewer", "Synthetic CLI reviewer", "--reason", "Synthetic CLI review", stdout=output)
        self.assertEqual(json.loads(output.getvalue())["created_decisions"], 336)

    def test_apply_and_exact_replay_preserve_history_and_counts(self):
        self.export()
        result = self.apply()
        self.assertEqual((result["created_decisions"], result["reused"]), (336, False))
        before = list(SelectionDecision.objects.order_by("pk").values())
        reused = self.apply()
        self.assertEqual((reused["created_decisions"], reused["verified_decisions"], reused["reused"]), (0, 336, True))
        self.assertEqual(before, list(SelectionDecision.objects.order_by("pk").values()))
        self.assertTrue(all(d["reviewer"] == "Synthetic workflow test" and digest(self.path) in d["reason"] for d in before))

    def test_reviewer_reason_and_digest_are_required_before_writes(self):
        self.export()
        for overrides in ({"reviewer": None}, {"reviewer": " "}, {"reviewer": 1},
                          {"reviewer": "x" * 121}, {"reason": None}, {"reason": "\t"},
                          {"reason": True}, {"reviewed_sha256": None}, {"reviewed_sha256": "bad"},
                          {"reviewed_sha256": "0" * 64}):
            with self.subTest(overrides=overrides), self.assertRaises(initial_selection.InitialSelectionError):
                self.apply(**overrides)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_changed_bytes_fail_even_when_json_meaning_is_unchanged(self):
        original = self.export()["sha256"]
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaisesMessage(initial_selection.InitialSelectionError, "does not match"):
            self.apply(reviewed_sha256=original)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_invalid_json_duplicate_fields_nonfinite_unknown_schema_and_unreadable_file(self):
        for data in (b"{", b"\xff", b"[]", b'{"schema_version":"unknown"}',
                     b'{"schema_version":null,"schema_version":null}', b'{"x":NaN}', b'{"x":Infinity}'):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                self.assert_blocked()
        with self.assertRaises(initial_selection.InitialSelectionError):
            initial_selection.apply_review(self.workspace / "absent", reviewed_sha256="0" * 64,
                                           reviewer="Synthetic", reason="Synthetic")

    def test_edited_report_subsets_duplicates_foreign_keys_and_types_are_rejected(self):
        self.export()
        original = self.report()
        variants = []
        for field, value in (("entries", original["entries"][:-1]), ("entries", []),
                             ("scope", {"authority": "ERCO"}), ("unknown", "extra"),
                             ("schema_version", True), ("source_records", []), ("artifacts", [])):
            report = deepcopy(original)
            report[field] = value
            variants.append(report)
        for field, value in (("series_id", 999999), ("authority_hour_id", True),
                             ("interval_start_utc", "2025-07-14T00:00:00Z"), ("decision_count", False),
                             ("candidates", []), ("unknown", "extra")):
            report = deepcopy(original)
            report["entries"][0][field] = value
            variants.append(report)
        report = deepcopy(original)
        report["entries"][1] = deepcopy(report["entries"][0])
        variants.append(report)
        for index, report in enumerate(variants):
            with self.subTest(index=index):
                self.write(report)
                self.assert_blocked()

    def test_missing_candidates_are_visible_and_block_the_whole_batch(self):
        DemandObservation.objects.filter(authority_hour=self.hours[0]).delete()  # Isolated fixture only.
        self.export()
        self.assertEqual(self.report()["summary"]["missing_candidate_keys"], 1)
        self.assert_blocked("missing_candidate")

    def test_missing_spine_hours_are_reported_without_inventing_rows(self):
        # Deliberate isolated fixture removal; never a supported repair operation.
        DemandObservation.objects.filter(authority_hour=self.hours[0]).delete()
        PublishedForecastObservation.objects.filter(authority_hour=self.hours[0]).delete()
        self.hours[0].delete()
        self.export()
        self.assertEqual(self.report()["summary"]["missing_hour_keys"], 2)
        self.assert_blocked("missing_hour")
        self.assertEqual(AuthorityHour.objects.count(), 167)

    def test_quality_issue_is_visible_with_details_and_blocks(self):
        issue = self.issue()
        self.export()
        self.assertEqual(self.report()["entries"][0]["quality_issues"][0]["id"], issue.pk)
        self.assert_blocked("quality_issues")

    def test_equal_valued_alternative_is_not_automatically_selected(self):
        self.alternative()
        self.export()
        self.assertEqual(self.report()["summary"]["multiple_candidate_keys"], 1)
        self.assertEqual(self.report()["summary"]["conflicting_value_keys"], 0)
        self.assert_blocked("multiple_candidates")

    def test_different_valued_alternative_blocks_without_requiring_an_issue(self):
        self.alternative("999")
        self.export()
        self.assertEqual(self.report()["summary"]["conflicting_value_keys"], 1)
        self.assert_blocked("multiple_candidates")

    def test_pending_import_blocks_without_selection(self):
        ImportRun.objects.filter(pk=self.import_run.pk).update(status="pending", finished_at=None)
        self.export()
        self.assert_blocked("import_not_succeeded")

    def test_failed_import_blocks_without_selection(self):
        ImportRun.objects.filter(pk=self.import_run.pk).update(status="failed")
        self.export()
        self.assert_blocked("import_not_succeeded")

    def test_existing_decision_is_exported_but_report_is_not_an_initial_approval(self):
        self.decide(outcome="excluded")
        self.export()
        entry = self.report()["entries"][0]
        self.assertEqual(entry["latest_decision"]["outcome"], "excluded")
        self.assertIn("prior_decision", entry["blockers"])
        self.assert_blocked()

    def test_evidence_added_after_export_is_stale(self):
        self.export()
        self.alternative()
        self.assert_blocked("stale")

    def test_issue_added_after_export_is_stale(self):
        self.export()
        self.issue()
        self.assert_blocked("stale")

    def test_payload_changed_with_unchanged_candidate_ids_is_stale(self):
        self.export()
        SourceRecord.objects.filter(pk=self.records[0].pk).update(raw_payload={"D": "100", "DF": "110", "new": "evidence"})
        self.assert_blocked("stale")

    def test_import_identity_and_status_changes_are_stale(self):
        self.export()
        ImportRun.objects.filter(pk=self.import_run.pk).update(parser_version="changed")
        self.assert_blocked("stale")
        ImportRun.objects.filter(pk=self.import_run.pk).update(parser_version="1", status="failed")
        self.assert_blocked("stale")

    def test_intervening_review_does_not_get_overwritten(self):
        self.export()
        self.decide(DemandObservation.objects.get(authority_hour=self.hours[0]))
        self.assert_blocked("Unrelated")

    def test_injected_mid_batch_database_error_rolls_back_all_new_decisions(self):
        self.export()
        calls = 0

        def fail_after_first(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise IntegrityError("Synthetic write failure")
            return record_decision(*args, **kwargs)

        with patch.object(initial_selection, "record_decision", side_effect=fail_after_first):
            with self.assertRaises(IntegrityError):
                self.apply()
        self.assertEqual(calls, 3)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_new_evidence_during_application_rolls_back_decisions_and_new_issue(self):
        self.export()
        calls = 0

        def add_late_evidence(*args, **kwargs):
            nonlocal calls
            calls += 1
            result = record_decision(*args, **kwargs)
            if calls == 336:
                self.issue()  # Change a key already processed, exercising final batch verification.
            return result

        with patch.object(initial_selection, "record_decision", side_effect=add_late_evidence):
            self.assert_blocked("stale")
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_changed_payload_during_batch_is_detected_by_final_comparison(self):
        self.export()
        calls = 0

        def change_late_payload(*args, **kwargs):
            nonlocal calls
            calls += 1
            result = record_decision(*args, **kwargs)
            if calls == 336:
                SourceRecord.objects.filter(pk=self.records[0].pk).update(raw_payload={"D": "100", "DF": "110", "note": "changed"})
            return result

        with patch.object(initial_selection, "record_decision", side_effect=change_late_payload):
            self.assert_blocked("stale")
        self.records[0].refresh_from_db()
        self.assertNotIn("note", self.records[0].raw_payload)

    def test_replay_rejects_different_reviewer_reason_mixed_state_and_intervening_history(self):
        self.export()
        self.apply()
        original = list(SelectionDecision.objects.values())
        for overrides in ({"reviewer": "Another synthetic reviewer"}, {"reason": "Different reason"}):
            with self.subTest(overrides=overrides), self.assertRaises(initial_selection.InitialSelectionError):
                self.apply(**overrides)
        self.assertEqual(original, list(SelectionDecision.objects.values()))
        self.decide(DemandObservation.objects.get(authority_hour=self.hours[0]))
        self.assert_blocked("intervening")
        # Deliberately simulate isolated partial/corrupt state; no supported deletion API.
        SelectionDecision.objects.filter(series=self.series["D"], authority_hour=self.hours[0]).delete()
        self.assert_blocked("Mixed")

    def test_post_application_export_shows_history_and_cannot_replace_original_for_replay(self):
        self.export()
        self.apply()
        later = self.workspace / "after.json"
        result = initial_selection.export_review(later)
        self.assertEqual(result["summary"]["prior_decision_keys"], 336)
        with self.assertRaises(initial_selection.InitialSelectionError):
            initial_selection.apply_review(later, reviewed_sha256=digest(later), reviewer="Synthetic workflow test",
                                           reason="Synthetic reviewed fixture")
        self.assertEqual(SelectionDecision.objects.count(), 336)

    def test_commands_reject_wrong_options_and_translate_failures(self):
        with self.assertRaises(CommandError):
            call_command("review_eia_selection", "--export", str(self.path), "--reviewer", "Synthetic", stdout=io.StringIO())
        self.assertFalse(self.path.exists())
        self.export()
        with self.assertRaises(CommandError):
            call_command("review_eia_selection", "--apply", str(self.path), stdout=io.StringIO())
        with patch.object(initial_selection, "record_decision", side_effect=IntegrityError("Synthetic SQL failure")):
            with self.assertRaisesMessage(CommandError, "No retry"):
                call_command("review_eia_selection", "--apply", str(self.path), "--reviewed-sha256", digest(self.path),
                             "--reviewer", "Synthetic", "--reason", "Synthetic", stdout=io.StringIO())
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def generation_fixture(self):
        series = SeriesDefinition.objects.create(
            authority=self.authority, product="NG", family="aggregate_generation", units="MW",
            description="Synthetic aggregate generation",
        )
        field = "Net Generation (MW)"
        records = SourceRecord.objects.bulk_create([
            SourceRecord(import_run=self.import_run, locator=f"synthetic-generation:{i}",
                         original_locator={"row": str(i)}, raw_payload={field: str(140 + i)})
            for i in range(168)
        ])
        AggregateGenerationObservation.objects.bulk_create([
            AggregateGenerationObservation(series=series, authority_hour=hour, source_record=record,
                                           source_value_field=field, value_mw=140 + i)
            for i, (hour, record) in enumerate(zip(self.hours, records, strict=True))
        ])
        return series

    def test_generation_reports_are_read_only_complete_and_cannot_cross_workflows(self):
        self.generation_fixture()
        self.export()
        path = self.workspace / "generation.json"
        with CaptureQueriesContext(connection) as queries:
            result = command_summary("review_eia_generation_selection", "--export", str(path))
        self.assertFalse(any(q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
                             for q in queries))
        self.assertEqual(result["sha256"], digest(path))
        report = json.loads(path.read_bytes())
        self.assertEqual(report["schema_version"], initial_selection.GENERATION_SCHEMA)
        self.assertEqual(report["summary"], result["summary"])
        self.assertEqual((result["summary"]["expected_keys"], result["summary"]["blocked_keys"],
                          result["summary"]["aggregate_generation_candidates"]), (168, 0, 168))
        self.assertEqual([(entry["product"], entry["interval_start_utc"]) for entry in report["entries"]],
                         [("NG", hour.interval_start_utc.isoformat().replace("+00:00", "Z")) for hour in self.hours])
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            command_summary("review_eia_generation_selection", "--export", str(path))
        self.assertEqual(result["sha256"], digest(path))
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            self.apply_generation(self.path)
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            command_summary("review_eia_selection", "--apply", str(path), "--reviewed-sha256", digest(path),
                            "--reviewer", "Synthetic workflow test", "--reason", "Synthetic reviewed fixture")
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_generation_blocks_changed_digest_stale_evidence_and_quality_issues(self):
        series = self.generation_fixture()
        result = command_summary("review_eia_generation_selection", "--export", str(self.path))
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaisesMessage(CommandError, "does not match"):
            command_summary("review_eia_generation_selection", "--apply", str(self.path),
                            "--reviewed-sha256", result["sha256"],
                            "--reviewer", "Synthetic generation reviewer", "--reason", "Synthetic generation review")
        QualityIssue.objects.create(series=series, authority_hour=self.hours[0], code="anomaly",
                                    message="Synthetic later NG issue", created_at=timezone.now())
        with self.assertRaisesMessage(CommandError, "stale"):
            self.apply_generation(self.path)
        blocked_report = self.workspace / "blocked.json"
        summary = command_summary("review_eia_generation_selection", "--export", str(blocked_report))["summary"]
        self.assertEqual((summary["blocked_keys"], summary["quality_issue_keys"]), (1, 1))
        with self.assertRaisesMessage(CommandError, "/NG:quality_issues"):
            self.apply_generation(blocked_report)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_generation_batch_rolls_back_on_failure_and_refuses_mixed_history(self):
        series = self.generation_fixture()
        command_summary("review_eia_generation_selection", "--export", str(self.path))
        hour = self.hours[0]
        candidate = AggregateGenerationObservation.objects.get(series=series, authority_hour=hour)
        calls = 0

        def fail_after_first(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise IntegrityError("Synthetic generation write failure")
            return record_decision(*args, **kwargs)

        with patch.object(initial_selection, "record_decision", side_effect=fail_after_first):
            with self.assertRaisesMessage(CommandError, "no partial selection batch"):
                self.apply_generation(self.path)
        self.assertEqual((calls, SelectionDecision.objects.count()), (2, 0))
        event = record_decision(
            series=series, authority_hour=hour, candidate=candidate, outcome="selected",
            reviewed_evidence=evidence_snapshot(series=series, authority_hour=hour),
            reviewer="Synthetic generation reviewer",
            reason=f"Synthetic generation review\nReview SHA-256: {digest(self.path)}",
        )
        with self.assertRaisesMessage(CommandError, "Mixed applied/unapplied batch"):
            self.apply_generation(self.path)
        self.assertEqual(list(SelectionDecision.objects.all()), [event])


class FuelInitialSelectionTests(ReviewFiles, TestCase):
    @classmethod
    def setUpTestData(cls):
        fields = initial_selection.FUEL_BALANCE_FIELDS
        authority = Authority.objects.create(code="SWPP", name="Synthetic SWPP", operating_clock="America/Chicago")
        cls.series = {
            product: SeriesDefinition.objects.create(
                authority=authority, product=product, family="fuel_generation", units="MW",
                description="Synthetic fuel review fixture",
            )
            for product in fields
        }
        cls.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=authority, interval_start_utc=START + timedelta(hours=index))
            for index in range(168)
        ])
        config = {"scope": SCOPE, "source_value_fields": fields, "numeric_contract": FUEL_NUMERIC_CONTRACT}
        now = timezone.now()
        cls.import_run = ImportRun.objects.create(
            artifact=SourceArtifact.objects.create(sha256="f" * 64, byte_size=123),
            parser_name=FUEL_PARSER_NAME, parser_version=FUEL_PARSER_VERSION,
            configuration=config, configuration_sha256=configuration_identity(config)[1],
            status="succeeded", started_at=now, finished_at=now, record_count=168,
        )
        records = []
        for index, hour in enumerate(cls.hours):
            ending = hour.interval_start_utc + timedelta(hours=1)
            label = f"{ending:%m/%d/%Y} {ending.hour % 12 or 12}:00:00 {'AM' if ending.hour < 12 else 'PM'}"
            payload = dict.fromkeys(fields.values(), "")
            payload.update({"Balancing Authority": "SWPP", "UTC Time at End of Hour": label})
            if index == 0:
                payload.update({fields["FUEL_NG"]: "0", fields["FUEL_WND"]: "-5"})
            records.append(SourceRecord(import_run=cls.import_run, locator=f"synthetic-fuel:{index}",
                                        original_locator={"row": str(index)}, raw_payload=payload))
        cls.records = SourceRecord.objects.bulk_create(records)
        for product in ("FUEL_NG", "FUEL_WND"):
            register_candidate(series=cls.series[product], authority_hour=cls.hours[0],
                               source_record=cls.records[0], source_value_field=fields[product])
        QualityIssue.objects.bulk_create([
            QualityIssue(series=cls.series[product], authority_hour=hour, source_record=record,
                         code="missing", message=f"{field}: The source value is missing; no numeric candidate is created.",
                         created_at=now)
            for hour, record in zip(cls.hours, cls.records, strict=True)
            for product, field in fields.items() if record.raw_payload[field] == ""
        ])

    def entry(self, product, *, index=0):
        return next(entry for entry in self.report()["entries"]
                    if entry["product"] == product and entry["authority_hour_id"] == self.hours[index].pk)

    def test_fuel_report_is_read_only_complete_and_bound_to_its_schema(self):
        with CaptureQueriesContext(connection) as queries:
            result = self.export_fuel()
        self.assertFalse(any(q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")) for q in queries))
        summary = result["summary"]
        self.assertEqual(result["sha256"], digest(self.path))
        self.assertEqual((summary["expected_keys"], summary["fuel_generation_candidates"],
                          summary["proposed_selections"], summary["reported_blank_keys"], summary["blocked_keys"]),
                         (2688, 2, 2, 2686, 0))
        self.assertEqual(summary["by_product"]["FUEL_NG"], {
            "numeric_candidates": 1, "proposed_selections": 1, "reported_blank_keys": 167, "blocked_keys": 0,
        })
        entries = self.report()["entries"]
        self.assertEqual([e["product"] for e in entries[:16]], list(initial_selection.FUEL_BALANCE_FIELDS))
        self.assertEqual([e["interval_start_utc"] for e in entries], sorted(e["interval_start_utc"] for e in entries))
        blank = self.entry("FUEL_WNB")
        self.assertEqual((blank["disposition"], blank["blockers"], blank["candidates"]), ("reported_blank", [], []))
        self.assertEqual(blank["quality_issues"][0]["source_record_id"], self.records[0].pk)
        self.assertEqual(self.entry("FUEL_NG")["disposition"], "proposed_selection")
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            self.export_fuel()
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            self.apply_generation(self.path)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_numeric_values_apply_and_replay_and_blank_history_remains_empty(self):
        exported = self.export_fuel()
        with self.path.open("ab") as report:
            report.write(b"\n")
        with self.assertRaisesMessage(CommandError, "SHA-256 does not match"):
            self.apply_fuel(exported["sha256"])
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertEqual(self.apply_fuel()["created_decisions"], 2)
        decisions = list(SelectionDecision.objects.order_by("id").values())
        self.assertEqual(self.apply_fuel()["verified_decisions"], 2)
        self.assertEqual(list(SelectionDecision.objects.order_by("id").values()), decisions)
        self.assertCountEqual(SelectionDecision.objects.values_list("fuel_generation_candidate__value_mw", flat=True), [0, -5])
        key = {"series": self.series["FUEL_WNB"], "authority_hour": self.hours[0]}
        self.assertEqual(current_selection(**key), (None, "no_decision"))
        record_decision(**key, outcome="unresolved", reviewed_evidence=evidence_snapshot(**key),
                        reviewer="Synthetic intervening reviewer", reason="Exercise blank replay rejection")
        with self.assertRaisesMessage(CommandError, "Intervening decision at reported blank"):
            self.apply_fuel()
        self.assertEqual(SelectionDecision.objects.count(), 3)

    def test_only_source_verified_blanks_are_accepted(self):
        fuel_field = initial_selection.FUEL_BALANCE_FIELDS["FUEL_WNB"]
        mutations = ({fuel_field: "0"}, {fuel_field: "NaN"}, {fuel_field: None},
                     {"UTC Time at End of Hour": "07/07/2025 2:00:00 AM"}, {"Balancing Authority": "MISO"})
        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=mutation), transaction.atomic():
                SourceRecord.objects.filter(pk=self.records[0].pk).update(raw_payload=self.records[0].raw_payload | mutation)
                self.path = self.workspace / f"contradiction-{index}.json"
                self.export_fuel()
                self.assertEqual(self.entry("FUEL_WNB")["disposition"], "blocked")
                with self.assertRaisesMessage(CommandError, "Initial batch blocked"):
                    self.apply_fuel()
                self.assertFalse(SelectionDecision.objects.exists())
                transaction.set_rollback(True)

    def test_unexplained_and_missing_keys_and_ineligible_runs_block_the_batch(self):
        QualityIssue.objects.filter(authority_hour=self.hours[-1]).delete()
        AuthorityHour.objects.filter(pk=self.hours[-1].pk).delete()
        QualityIssue.objects.filter(series=self.series["FUEL_WNB"], authority_hour=self.hours[0]).delete()
        for status in ("pending", "failed"):
            with self.subTest(status=status):
                ImportRun.objects.filter(pk=self.import_run.pk).update(status=status)
                self.path = self.workspace / f"{status}.json"
                report = self.export_fuel()
                self.assertEqual(report["summary"]["missing_hour_keys"], 16)
                self.assertEqual(report["summary"]["blocked_keys"], 2688)
                self.assertEqual(self.entry("FUEL_WNB")["blockers"], ["missing_candidate"])
                self.assertIn("ineligible_fuel_import", self.entry("FUEL_NG")["blockers"])
                with self.assertRaisesMessage(CommandError, "Initial batch blocked"):
                    self.apply_fuel()
                self.assertFalse(SelectionDecision.objects.exists())

    def test_stale_numeric_or_blank_evidence_is_rejected_and_revisions_block_fresh_report(self):
        self.export_fuel()
        field = initial_selection.FUEL_BALANCE_FIELDS["FUEL_NG"]
        for value in ("0", "1"):
            with self.subTest(value=value), transaction.atomic():
                record = SourceRecord.objects.create(
                    import_run=self.import_run, locator="synthetic-fuel-alternative", original_locator={"row": "999"},
                    raw_payload=self.records[0].raw_payload | {field: value},
                )
                register_candidate(series=self.series["FUEL_NG"], authority_hour=self.hours[0],
                                   source_record=record, source_value_field=field)
                with self.assertRaisesMessage(CommandError, "stale"):
                    self.apply_fuel()
                changed = self.workspace / f"alternative-{value}.json"
                self.export_fuel(changed)
                summary = json.loads(changed.read_bytes())["summary"]
                self.assertEqual((summary["multiple_candidate_keys"], summary["blocked_keys"],
                                  summary["conflicting_value_keys"]), (1, 1, int(value != "0")))
                transaction.set_rollback(True)
        QualityIssue.objects.filter(series=self.series["FUEL_WNB"], authority_hour=self.hours[0]).update(message="Altered blank diagnostic")
        with self.assertRaisesMessage(CommandError, "stale"):
            self.apply_fuel()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_all_reported_blanks_leave_no_selections_to_apply(self):
        fields = initial_selection.FUEL_BALANCE_FIELDS
        numeric_products = ("FUEL_NG", "FUEL_WND")
        record = self.records[0]
        SourceRecord.objects.filter(pk=record.pk).update(
            raw_payload=record.raw_payload | {fields[product]: "" for product in numeric_products},
        )
        FuelGenerationObservation.objects.filter(source_record=record).delete()
        for product in numeric_products:
            register_candidate(series=self.series[product], authority_hour=self.hours[0],
                               source_record=record, source_value_field=fields[product])
        summary = self.export_fuel()["summary"]
        self.assertEqual((summary["proposed_selections"], summary["reported_blank_keys"], summary["blocked_keys"]),
                         (0, 2688, 0))
        with self.assertRaisesMessage(CommandError, "no proposed selections"):
            self.apply_fuel()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_fuel_batch_rolls_back_and_refuses_mixed_history(self):
        self.export_fuel()
        calls = 0

        def fail_after_first(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise IntegrityError("Synthetic fuel partial write failure")
            return record_decision(**kwargs)

        with patch.object(initial_selection, "record_decision", side_effect=fail_after_first):
            with self.assertRaisesMessage(CommandError, "no partial selection batch"):
                self.apply_fuel()
        self.assertEqual((calls, SelectionDecision.objects.count()), (2, 0))
        candidate = FuelGenerationObservation.objects.get(series=self.series["FUEL_NG"])
        key = {"series": candidate.series, "authority_hour": candidate.authority_hour}
        event = record_decision(**key, outcome="selected", candidate=candidate,
                                reviewed_evidence=evidence_snapshot(**key), reviewer="Synthetic fuel reviewer",
                                reason=f"Synthetic fuel review\nReview SHA-256: {digest(self.path)}")
        with self.assertRaisesMessage(CommandError, "Mixed applied/unapplied batch"):
            self.apply_fuel()
        self.assertEqual(list(SelectionDecision.objects.all()), [event])


class TotalInterchangeInitialSelectionTests(ReviewFiles, TestCase):
    @classmethod
    def setUpTestData(cls):
        authority = Authority.objects.create(code="SWPP", name="Synthetic SWPP", operating_clock="America/Chicago")
        cls.series = SeriesDefinition.objects.create(
            authority=authority, product="TI", family="total_interchange", units="MW",
            description="Synthetic total interchange review fixture",
        )
        cls.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=authority, interval_start_utc=START + timedelta(hours=index))
            for index in range(168)
        ])
        configuration = {"scope": SCOPE, "product": "TI", "source_value_field": TOTAL_INTERCHANGE_FIELD,
                         "numeric_contract": TOTAL_INTERCHANGE_NUMERIC_CONTRACT}
        now = timezone.now()
        cls.import_run = ImportRun.objects.create(
            artifact=SourceArtifact.objects.create(sha256="c" * 64, byte_size=123),
            parser_name=TOTAL_INTERCHANGE_PARSER_NAME, parser_version=TOTAL_INTERCHANGE_PARSER_VERSION,
            configuration=configuration, configuration_sha256=configuration_identity(configuration)[1],
            status="succeeded", started_at=now, finished_at=now, record_count=168,
        )
        records = SourceRecord.objects.bulk_create([
            SourceRecord(import_run=cls.import_run, locator=f"synthetic-ti:{index}",
                         original_locator={"row": str(index)}, raw_payload={TOTAL_INTERCHANGE_FIELD: str(index - 1)})
            for index in range(168)
        ])
        cls.candidates = TotalInterchangeObservation.objects.bulk_create([
            TotalInterchangeObservation(series=cls.series, authority_hour=hour, source_record=record,
                                        source_value_field=TOTAL_INTERCHANGE_FIELD, value_mw=index - 1)
            for index, (hour, record) in enumerate(zip(cls.hours, records, strict=True))
        ])

    def alternative(self, index, value, *, field=TOTAL_INTERCHANGE_FIELD):
        record = SourceRecord.objects.create(
            import_run=self.import_run, locator=f"synthetic-ti:alternative:{index}",
            original_locator={"row": f"alternative-{index}"}, raw_payload={field: value},
        )
        return register_candidate(series=self.series, authority_hour=self.hours[index],
                                  source_record=record, source_value_field=field)

    def test_export_is_read_only_complete_and_schema_bound(self):
        with CaptureQueriesContext(connection) as queries:
            result = self.export_total_interchange()
        self.assertFalse(any(query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
                             for query in queries))
        report = self.report()
        self.assertEqual(result["sha256"], digest(self.path))
        self.assertEqual(report["schema_version"], initial_selection.TOTAL_INTERCHANGE_SCHEMA)
        self.assertEqual(report["summary"], result["summary"])
        self.assertEqual((report["summary"]["expected_keys"], report["summary"]["total_interchange_candidates"],
                          report["summary"]["blocked_keys"]), (168, 168, 0))
        self.assertEqual([(entry["product"], entry["interval_start_utc"]) for entry in report["entries"]],
                         [("TI", hour.interval_start_utc.isoformat().replace("+00:00", "Z")) for hour in self.hours])
        self.assertEqual([entry["candidates"][0]["value_mw"] for entry in report["entries"][:2]], [-1, 0])
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            self.export_total_interchange()
        for legacy in ("review_eia_selection", "review_eia_generation_selection", "review_eia_fuel_generation_selection"):
            with self.subTest(legacy=legacy), self.assertRaisesMessage(CommandError, "Unknown review schema"):
                command_summary(legacy, "--apply", str(self.path), "--reviewed-sha256", result["sha256"],
                                "--reviewer", "Wrong workflow", "--reason", "Wrong workflow")
        report["schema_version"] = initial_selection.GENERATION_SCHEMA
        self.write(report)
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            self.apply_total_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_missing_hours_blanks_and_additional_candidates_block_the_batch(self):
        self.candidates[0].delete()
        self.hours[0].delete()
        self.candidates[1].delete()
        self.alternative(1, "")
        self.alternative(2, "+1.00")
        self.alternative(3, "-9")
        summary = self.export_total_interchange()["summary"]
        self.assertEqual((summary["missing_hour_keys"], summary["missing_candidate_keys"],
                          summary["multiple_candidate_keys"], summary["conflicting_value_keys"],
                          summary["quality_issue_keys"], summary["blocked_keys"]), (1, 2, 2, 1, 2, 4))
        missing_hour, blank, equal, conflict = self.report()["entries"][:4]
        self.assertEqual(missing_hour["blockers"], ["missing_hour", "missing_candidate"])
        self.assertEqual(blank["quality_issues"][0]["code"], "missing")
        self.assertEqual(equal["blockers"], ["multiple_candidates"])
        self.assertEqual(conflict["blockers"], ["multiple_candidates", "quality_issues"])
        with self.assertRaisesMessage(CommandError, "Initial batch blocked at 4 keys"):
            self.apply_total_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_unsucceeded_or_wrong_bounded_run_blocks_even_when_candidates_exist(self):
        runs = ImportRun.objects.filter(pk=self.import_run.pk)
        variants = (
            ({"status": "pending", "finished_at": None}, "import_not_succeeded"),
            ({"status": "failed"}, "import_not_succeeded"),
            ({"parser_name": "wrong-parser"}, "ineligible_total_interchange_source"),
            ({"parser_version": "2"}, "ineligible_total_interchange_source"),
        ) + tuple(
            ({"configuration": dict(self.import_run.configuration, **{key: value})}, "ineligible_total_interchange_source")
            for key, value in (("scope", {}), ("product", "NG"), ("source_value_field", "Total interchange"),
                               ("numeric_contract", "whole-mw-other-v1"))
        )
        for index, (changes, blocker) in enumerate(variants):
            with self.subTest(changes=changes):
                runs.update(**{
                    "status": "succeeded", "finished_at": self.import_run.finished_at,
                    "parser_name": TOTAL_INTERCHANGE_PARSER_NAME, "parser_version": TOTAL_INTERCHANGE_PARSER_VERSION,
                    "configuration": self.import_run.configuration, **changes,
                })
                path = self.workspace / f"ineligible-{index}.json"
                summary = self.export_total_interchange(path)["summary"]
                self.assertEqual((summary["represented_keys"], summary["blocked_keys"]), (168, 168))
                with self.assertRaisesMessage(CommandError, f"/TI:{blocker}"):
                    self.apply_total_interchange(path)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_workbook_field_blocks_the_bounded_report(self):
        self.candidates[0].delete()
        self.alternative(0, "-1", field="Total interchange")
        self.assertEqual(self.export_total_interchange()["summary"]["blocked_keys"], 1)
        entry = self.report()["entries"][0]
        self.assertEqual(entry["candidates"][0]["source_value_field"], "Total interchange")
        self.assertEqual(entry["blockers"], ["ineligible_total_interchange_source"])
        with self.assertRaisesMessage(CommandError, "ineligible_total_interchange_source"):
            self.apply_total_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_changed_digest_or_later_evidence_refuses_application(self):
        exported = self.export_total_interchange()
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaisesMessage(CommandError, "does not match"):
            self.apply_total_interchange(reviewed_sha256=exported["sha256"])
        QualityIssue.objects.create(series=self.series, authority_hour=self.hours[0], code="anomaly",
                                    message="Synthetic later issue", created_at=timezone.now())
        with self.assertRaisesMessage(CommandError, "stale"):
            self.apply_total_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_mid_batch_failure_rolls_back_and_unrelated_or_mixed_history_blocks(self):
        self.export_total_interchange()
        count = 0

        def fail_after_first(**kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise IntegrityError("Synthetic total interchange write failure")
            return record_decision(**kwargs)

        with patch.object(initial_selection, "record_decision", side_effect=fail_after_first):
            with self.assertRaisesMessage(CommandError, "no partial selection batch"):
                self.apply_total_interchange()
        self.assertEqual((count, SelectionDecision.objects.count()), (2, 0))
        event = record_decision(
            series=self.series, authority_hour=self.hours[0], candidate=self.candidates[0], outcome="selected",
            reviewed_evidence=evidence_snapshot(series=self.series, authority_hour=self.hours[0]),
            reviewer="TI fixture reviewer", reason=f"TI fixture review\nReview SHA-256: {digest(self.path)}",
        )
        with self.assertRaisesMessage(CommandError, "Mixed applied/unapplied batch"):
            self.apply_total_interchange()
        with self.assertRaisesMessage(CommandError, "Unrelated or intervening decision"):
            self.apply_total_interchange(reviewer="Different fixture reviewer")
        self.assertEqual(list(SelectionDecision.objects.all()), [event])


class BilateralInterchangeInitialSelectionTests(ReviewFiles, TestCase):
    @classmethod
    def setUpTestData(cls):
        authority = Authority.objects.create(code="SWPP", name="Synthetic SWPP", operating_clock="America/Chicago")
        cls.series = SeriesDefinition.objects.bulk_create([
            SeriesDefinition(authority=authority, product="BI", family="bilateral_interchange", units="MW",
                             counterparty_code=code, description="Synthetic bilateral review fixture")
            for code in INTERCHANGE_COUNTERPARTIES
        ])
        cls.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=authority, interval_start_utc=START + timedelta(hours=index))
            for index in range(168)
        ])
        configuration = {
            "scope": INTERCHANGE_CONTRACT.scope, "product": "BI", "source_value_field": BILATERAL_INTERCHANGE_FIELD,
            "csv_contract": CSV_CONTRACT, "locator_contract": INTERCHANGE_CONTRACT.locator,
            "time_contract": TIME_CONTRACT, "numeric_contract": INTERCHANGE_CONTRACT.numeric_contract,
            "parent_sha256": "a" * 64,
        }
        now = timezone.now()
        cls.import_run = ImportRun.objects.create(
            artifact=SourceArtifact.objects.create(sha256="c" * 64, byte_size=123),
            parser_name=BILATERAL_INTERCHANGE_PARSER_NAME, parser_version=BILATERAL_INTERCHANGE_PARSER_VERSION,
            configuration=configuration, configuration_sha256=configuration_identity(configuration)[1],
            status="succeeded", started_at=now, finished_at=now, record_count=1848,
        )
        keys = [(hour, series) for hour in cls.hours for series in cls.series]
        records = []
        for index, (hour, series) in enumerate(keys):
            ending = hour.interval_start_utc + timedelta(hours=1)
            meridiem = "AM" if ending.hour < 12 else "PM"
            ordinal = str(index + 2)
            records.append(SourceRecord(
                import_run=cls.import_run, locator=f"{INTERCHANGE_CONTRACT.locator}:parent-record:{ordinal}",
                original_locator={"namespace": INTERCHANGE_CONTRACT.locator, "parent_sha256": "a" * 64,
                                  "parent_record": ordinal, "parent_line_start": ordinal, "parent_line_end": ordinal},
                raw_payload={"Balancing Authority": "SWPP", COUNTERPARTY_COLUMN: series.counterparty_code,
                             "UTC Time at End of Hour": f"{ending:%m/%d/%Y} {ending.hour % 12 or 12}:00:00 {meridiem}",
                             BILATERAL_INTERCHANGE_FIELD: str(index - 1)},
            ))
        cls.records = SourceRecord.objects.bulk_create(records)
        cls.candidates = BilateralInterchangeObservation.objects.bulk_create([
            BilateralInterchangeObservation(series=series, authority_hour=hour, source_record=record,
                                            source_value_field=BILATERAL_INTERCHANGE_FIELD, value_mw=index - 1)
            for index, ((hour, series), record) in enumerate(zip(keys, cls.records, strict=True))
        ])

    def test_export_is_read_only_deterministic_and_uses_distinct_counterparty_keys(self):
        with CaptureQueriesContext(connection) as queries:
            result = self.export_bilateral_interchange()
        self.assertFalse(any(query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
                             for query in queries))
        report = self.report()
        self.assertEqual(report["schema_version"], initial_selection.BILATERAL_INTERCHANGE_SCHEMA)
        self.assertEqual(result["sha256"], digest(self.path))
        self.assertEqual(result["summary"], report["summary"])
        summary = result["summary"]
        self.assertEqual((summary["expected_hours"], summary["expected_keys"], summary["represented_keys"],
                          summary["bilateral_interchange_candidates"], summary["blocked_keys"]), (168, 1848, 1848, 1848, 0))
        self.assertEqual(report["scope"], INTERCHANGE_CONTRACT.scope)
        self.assertEqual(
            [(entry["reporting_authority"], entry["interval_start_utc"], entry["counterparty_code"])
             for entry in report["entries"]],
            [("SWPP", hour.interval_start_utc.isoformat().replace("+00:00", "Z"), code)
             for hour in self.hours for code in INTERCHANGE_COUNTERPARTIES],
        )
        self.assertEqual([entry["candidates"][0]["value_mw"] for entry in report["entries"][:2]], [-1, 0])
        for code in INTERCHANGE_COUNTERPARTIES:
            self.assertEqual(summary["by_counterparty"][code], {
                "expected_keys": 168, "represented_keys": 168, "bilateral_interchange_candidates": 168,
                "missing_series_keys": 0, "blocked_keys": 0,
            })
        second_path = self.workspace / "second.json"
        again = self.export_bilateral_interchange(second_path)
        self.assertEqual(again["sha256"], result["sha256"])
        self.assertEqual(second_path.read_bytes(), self.path.read_bytes())
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            self.export_bilateral_interchange()
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            self.apply_total_interchange()
        report["schema_version"] = initial_selection.TOTAL_INTERCHANGE_SCHEMA
        self.write(report)
        with self.assertRaisesMessage(CommandError, "Unknown review schema"):
            self.apply_bilateral_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_missing_series_hours_and_reported_blank_remain_visible_and_block(self):
        missing = self.series[-1]
        BilateralInterchangeObservation.objects.filter(series=missing).delete()
        missing.delete()
        blank = self.records[0]
        blank.raw_payload[BILATERAL_INTERCHANGE_FIELD] = ""
        SourceRecord.objects.filter(pk=blank.pk).update(raw_payload=blank.raw_payload)
        self.candidates[0].delete()
        register_candidate(series=self.series[0], authority_hour=self.hours[0], source_record=blank,
                           source_value_field=BILATERAL_INTERCHANGE_FIELD)
        BilateralInterchangeObservation.objects.filter(authority_hour=self.hours[-1]).delete()
        self.hours[-1].delete()

        summary = self.export_bilateral_interchange()["summary"]
        self.assertEqual((summary["missing_series_keys"], summary["missing_hour_keys"], summary["blocked_keys"]),
                         (168, 11, 179))
        self.assertEqual(summary["by_counterparty"]["WAUW"]["represented_keys"], 0)
        first = self.report()["entries"][:11]
        self.assertEqual(first[0]["quality_issues"][0]["code"], "missing")
        self.assertEqual(first[0]["blockers"], ["missing_candidate", "quality_issues"])
        self.assertIsNone(first[-1]["series_id"])
        self.assertEqual(first[-1]["blockers"], ["missing_candidate", "missing_series"])
        with self.assertRaisesMessage(CommandError, "/BI/AECI:missing_candidate/quality_issues"):
            self.apply_bilateral_interchange()
        self.assertFalse(SelectionDecision.objects.exists())

    def test_wrong_import_contract_or_ineligible_source_row_blocks_application(self):
        runs = ImportRun.objects.filter(pk=self.import_run.pk)
        runs.update(configuration=dict(self.import_run.configuration, locator_contract="wrong-locator"))
        self.assertEqual(self.export_bilateral_interchange()["summary"]["blocked_keys"], 1848)
        with self.assertRaisesMessage(CommandError, "ineligible_bilateral_interchange_source"):
            self.apply_bilateral_interchange()
        runs.update(configuration=self.import_run.configuration)
        record = self.records[0]
        rows = SourceRecord.objects.filter(pk=record.pk)
        wrong_fields = (
            (COUNTERPARTY_COLUMN, "MISO"), (BILATERAL_INTERCHANGE_FIELD, "9"),
            ("Balancing Authority", "MISO"), ("UTC Time at End of Hour", "07/07/2025 2:00:00 AM"),
        )
        for index, (key, value) in enumerate(wrong_fields):
            with self.subTest(key=key):
                rows.update(raw_payload=dict(record.raw_payload, **{key: value}))
                path = self.workspace / f"wrong-field-{index}.json"
                self.assertEqual(self.export_bilateral_interchange(path)["summary"]["blocked_keys"], 1)
                with self.assertRaisesMessage(CommandError, "/BI/AECI:ineligible_bilateral_interchange_source"):
                    self.apply_bilateral_interchange(path)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_changed_digest_and_added_equal_valued_candidate_require_fresh_review(self):
        exported = self.export_bilateral_interchange()
        original = self.path.read_bytes()
        self.path.write_bytes(original + b"\n")
        with self.assertRaisesMessage(CommandError, "does not match"):
            self.apply_bilateral_interchange(reviewed_sha256=exported["sha256"])
        self.path.write_bytes(original)
        first = self.records[0]
        record = SourceRecord.objects.create(
            import_run=self.import_run, locator=f"{INTERCHANGE_CONTRACT.locator}:parent-record:9999",
            original_locator=dict(first.original_locator, parent_record="9999"), raw_payload=first.raw_payload,
        )
        register_candidate(series=self.series[0], authority_hour=self.hours[0], source_record=record,
                           source_value_field=BILATERAL_INTERCHANGE_FIELD)
        with self.assertRaisesMessage(CommandError, "stale"):
            self.apply_bilateral_interchange()
        updated = self.workspace / "updated.json"
        self.export_bilateral_interchange(updated)
        with self.assertRaisesMessage(CommandError, "/BI/AECI:multiple_candidates"):
            self.apply_bilateral_interchange(updated)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_mid_batch_failure_rolls_back_and_mixed_or_intervening_history_stops_apply(self):
        self.export_bilateral_interchange()
        records = []

        def fail_after_first(**kwargs):
            if records:
                raise IntegrityError("Synthetic bilateral write failure")
            record = record_decision(**kwargs)
            records.append(record)
            return record

        with patch.object(initial_selection, "record_decision", side_effect=fail_after_first):
            with self.assertRaisesMessage(CommandError, "no partial selection batch"):
                self.apply_bilateral_interchange()
        self.assertEqual(len(records), 1)
        self.assertFalse(SelectionDecision.objects.exists())
        event = record_decision(
            series=self.series[0], authority_hour=self.hours[0], candidate=self.candidates[0], outcome="selected",
            reviewed_evidence=evidence_snapshot(series=self.series[0], authority_hour=self.hours[0]),
            reviewer="BI fixture reviewer", reason=f"BI fixture review\nReview SHA-256: {digest(self.path)}",
        )
        with self.assertRaisesMessage(CommandError, "Mixed applied/unapplied batch"):
            self.apply_bilateral_interchange()
        with self.assertRaisesMessage(CommandError, "Unrelated or intervening decision"):
            self.apply_bilateral_interchange(reviewer="Different reviewer")
        self.assertEqual(list(SelectionDecision.objects.all()), [event])


class AuthenticInitialSelectionTests(ReviewFiles, TransactionTestCase):
    def test_authentic_week_selected_pairs_replay_import_reuse_and_later_staleness(self):
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        paths = (directory / "balance.csv.gz", directory / "records.json", directory / "retrieval.json")
        summary = import_slice(*paths, base_dir=settings.BASE_DIR)
        self.assertEqual(SelectionDecision.objects.count(), 0)
        report_summary = self.export()
        self.assertEqual(report_summary["summary"]["blocked_keys"], 0)
        self.apply()
        before = list(SelectionDecision.objects.order_by("pk").values())
        self.apply()
        self.assertEqual(before, list(SelectionDecision.objects.order_by("pk").values()))
        pairs = []
        definitions = {s.product: s for s in SeriesDefinition.objects.all()}
        for hour in AuthorityHour.objects.order_by("interval_start_utc"):
            demand, d_reason = current_selection(series=definitions["D"], authority_hour=hour)
            forecast, f_reason = current_selection(series=definitions["DF"], authority_hour=hour)
            self.assertEqual((d_reason, f_reason), ("selected", "selected"))
            pairs.append((hour, demand, forecast))
        self.assertEqual(len(pairs), 168)
        hour, demand, forecast = pairs[0]
        self.assertEqual((hour.interval_start_utc, demand.value_mw, forecast.value_mw), (START, 43926, 46798))
        self.assertEqual(demand.source_record.locator, "eia930-balance-csv-v1:parent-record:216567")
        self.assertEqual(demand.source_record_id, forecast.source_record_id)
        self.assertEqual(demand.source_record.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        reused = import_slice(*paths, base_dir=settings.BASE_DIR)
        self.assertEqual(reused["run_id"], summary["run_id"])
        self.assertTrue(reused["reused"])
        self.assertEqual(before, list(SelectionDecision.objects.order_by("pk").values()))
        self.assertEqual(current_selection(series=definitions["D"], authority_hour=hour)[1], "selected")
        QualityIssue.objects.create(series=definitions["D"], authority_hour=hour,
                                    code="anomaly", message="Synthetic later review evidence", created_at=timezone.now())
        self.assertEqual(current_selection(series=definitions["D"], authority_hour=hour), (None, "stale_evidence"))
        with self.assertRaises(initial_selection.InitialSelectionError):
            self.apply()
        self.assertEqual(SelectionDecision.objects.count(), 336)

    def test_export_without_import_stops_without_creating_data_or_file(self):
        with self.assertRaises(initial_selection.InitialSelectionError):
            self.export()
        self.assertFalse(self.path.exists())
        self.assertEqual(Authority.objects.count(), 0)

    def test_authentic_generation_selection_and_replay_preserve_all_168_decisions(self):
        imported = command_summary("import_eia_generation_slice")
        self.assertEqual(SelectionDecision.objects.count(), 0)
        with chdir(self.workspace):
            result = command_summary("review_eia_generation_selection", "--export", str(self.path))
        self.assertEqual((result["summary"]["expected_keys"], result["summary"]["blocked_keys"]), (168, 0))
        report = self.report()
        anchor = report["entries"][0]
        raw = next(row for row in report["source_records"] if row["id"] == anchor["candidates"][0]["source_record_id"])
        self.assertEqual(raw["locator"], "eia930-balance-csv-v1:parent-record:216567")
        self.assertEqual(raw["raw_payload"]["Net Generation (MW)"], "43941")
        self.assertEqual(self.apply_generation(self.path), {
            "sha256": result["sha256"], "reused": False, "created_decisions": 168, "verified_decisions": 168,
        })
        series = SeriesDefinition.objects.get(product="NG")
        for hour in AuthorityHour.objects.order_by("interval_start_utc"):
            candidate, reason = current_selection(series=series, authority_hour=hour)
            self.assertEqual(reason, "selected")
            self.assertEqual(candidate.authority_hour_id, hour.pk)
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        selected, _ = current_selection(series=series, authority_hour=hour)
        self.assertEqual((selected.value_mw, selected.source_record_id), (43941, raw["id"]))
        before = list(SelectionDecision.objects.order_by("pk").values())
        self.assertEqual(command_summary("import_eia_generation_slice"), dict(imported, reused=True))
        self.assertEqual(self.apply_generation(self.path), {
            "sha256": result["sha256"], "reused": True, "created_decisions": 0, "verified_decisions": 168,
        })
        self.assertEqual(list(SelectionDecision.objects.order_by("pk").values()), before)
        latest_report = self.workspace / "after.json"
        result = command_summary("review_eia_generation_selection", "--export", str(latest_report))
        self.assertEqual(result["summary"]["prior_decision_keys"], 168)
        latest = json.loads(latest_report.read_bytes())["entries"][0]["latest_decision"]
        self.assertEqual(latest["aggregate_generation_candidate_id"], selected.pk)

    def test_authentic_fuel_selection_and_replay_preserve_reported_blanks(self):
        imported = command_summary("import_eia_fuel_generation_slice")
        result = self.export_fuel()
        summary = result["summary"]
        self.assertEqual((summary["expected_keys"], summary["proposed_selections"],
                          summary["reported_blank_keys"], summary["blocked_keys"]), (2688, 1344, 1344, 0))
        self.assertEqual(self.apply_fuel(), {
            "sha256": result["sha256"], "created_decisions": 1344, "verified_decisions": 1344, "reused": False,
        })
        decisions = SelectionDecision.objects.order_by("pk")
        self.assertEqual(decisions.filter(fuel_generation_candidate__value_mw=0).count(), 204)
        self.assertEqual(decisions.count(), 1344)
        selected_products = set(decisions.values_list("series__product", flat=True))
        self.assertEqual(selected_products, {product for product, counts in summary["by_product"].items()
                                             if counts["proposed_selections"] == 168})
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        products = {value.product: value for value in SeriesDefinition.objects.all()}
        gas, gas_status = current_selection(series=products["FUEL_NG"], authority_hour=hour)
        wind, wind_status = current_selection(series=products["FUEL_WND"], authority_hour=hour)
        self.assertEqual((gas.value_mw, wind.value_mw, gas_status, wind_status), (17636, 5766, "selected", "selected"))
        self.assertEqual(gas.source_record_id, wind.source_record_id)
        self.assertEqual(gas.source_record.locator, "eia930-balance-csv-v1:parent-record:216567")
        blank_key = {"series": products["FUEL_WNB"], "authority_hour": hour}
        self.assertEqual(current_selection(**blank_key), (None, "no_decision"))
        self.assertEqual(QualityIssue.objects.get(**blank_key).source_record_id, gas.source_record_id)
        self.assertEqual(gas.source_record.raw_payload[initial_selection.FUEL_BALANCE_FIELDS["FUEL_WNB"]], "")
        before = list(decisions.values())
        original_issues = list(QualityIssue.objects.order_by("pk").values())
        original_candidates = list(FuelGenerationObservation.objects.order_by("pk").values())
        self.assertEqual(command_summary("import_eia_fuel_generation_slice"), dict(imported, reused=True))
        self.assertEqual(self.apply_fuel(), {
            "sha256": result["sha256"], "created_decisions": 0, "verified_decisions": 1344, "reused": True,
        })
        self.assertEqual(list(decisions.values()), before)
        self.assertEqual(list(QualityIssue.objects.order_by("pk").values()), original_issues)
        self.assertEqual(list(FuelGenerationObservation.objects.order_by("pk").values()), original_candidates)

    def test_authentic_total_interchange_selection_preserves_signed_values_and_replay_history(self):
        imported = command_summary("import_eia_total_interchange_slice")
        self.assertFalse(SelectionDecision.objects.exists())
        exported = self.export_total_interchange()
        summary = exported["summary"]
        self.assertEqual((summary["expected_keys"], summary["total_interchange_candidates"],
                          summary["blocked_keys"]), (168, 168, 0))
        self.assertEqual(self.apply_total_interchange(), {
            "sha256": exported["sha256"], "created_decisions": 168, "verified_decisions": 168, "reused": False,
        })
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        package = read_package(*(directory / name for name in ("balance.csv.gz", "records.json", "retrieval.json")))
        expected = [(hour, int(payload[TOTAL_INTERCHANGE_FIELD]), locator)
                    for hour, payload, locator, _ in package_rows(package)]
        decisions = SelectionDecision.objects.order_by("authority_hour__interval_start_utc")
        self.assertEqual(list(decisions.values_list(
            "authority_hour__interval_start_utc", "total_interchange_candidate__value_mw",
            "total_interchange_candidate__source_record__locator",
        )), expected)
        self.assertEqual(decisions.filter(total_interchange_candidate__value_mw__lt=0).count(), 59)
        series = SeriesDefinition.objects.get(product="TI")
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        candidate, status = current_selection(series=series, authority_hour=hour)
        self.assertEqual((status, candidate.value_mw), ("selected", 15))
        self.assertEqual(candidate.source_record.locator, "eia930-balance-csv-v1:parent-record:216567")
        self.assertEqual(candidate.source_record.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        before = list(decisions.values())
        self.assertEqual(command_summary("import_eia_total_interchange_slice"), dict(imported, reused=True))
        self.assertEqual(self.apply_total_interchange(), {
            "sha256": exported["sha256"], "created_decisions": 0, "verified_decisions": 168, "reused": True,
        })
        with self.assertRaisesMessage(CommandError, "Unrelated or intervening decision"):
            self.apply_total_interchange(reason="Different fixture reason")
        self.assertEqual(list(decisions.values()), before)

    def test_authentic_bilateral_selection_preserves_all_counterparties_signed_values_and_replay(self):
        imported = command_summary("import_eia_bilateral_interchange_slice")
        self.assertFalse(SelectionDecision.objects.exists())
        report = self.export_bilateral_interchange()
        summary = report["summary"]
        self.assertEqual((summary["expected_keys"], summary["represented_hours"], summary["blocked_keys"]),
                         (1848, 168, 0))
        self.assertEqual(self.apply_bilateral_interchange(), {
            "sha256": report["sha256"], "created_decisions": 1848, "verified_decisions": 1848, "reused": False,
        })
        directory = settings.BASE_DIR / INTERCHANGE_DIRECTORY
        package = read_package(
            *(directory / name for name in ("interchange.csv.gz", "records.json", "retrieval.json")),
            contract=INTERCHANGE_CONTRACT,
        )
        expected = sorted((hour, payload[COUNTERPARTY_COLUMN], int(payload[BILATERAL_INTERCHANGE_FIELD]), locator)
                          for hour, payload, locator, _ in package_rows(package))
        decisions = SelectionDecision.objects.order_by("authority_hour__interval_start_utc", "series__counterparty_code")
        self.assertEqual(list(decisions.values_list(
            "authority_hour__interval_start_utc", "series__counterparty_code", "bilateral_interchange_candidate__value_mw",
            "bilateral_interchange_candidate__source_record__locator",
        )), expected)
        self.assertEqual(decisions.filter(bilateral_interchange_candidate__value_mw__lt=0).count(), 583)
        self.assertEqual(decisions.filter(bilateral_interchange_candidate__value_mw=0).count(), 200)
        series = SeriesDefinition.objects.get(authority__code="SWPP", product="BI", counterparty_code="MISO")
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        candidate, status = current_selection(series=series, authority_hour=hour)
        self.assertEqual((status, candidate.value_mw), ("selected", -157))
        self.assertEqual(candidate.source_record.original_locator["parent_record"], "1085892")
        self.assertEqual(candidate.source_record.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        before = list(decisions.values())
        self.assertEqual(command_summary("import_eia_bilateral_interchange_slice"), dict(imported, reused=True))
        self.assertEqual(self.apply_bilateral_interchange(), {
            "sha256": report["sha256"], "created_decisions": 0, "verified_decisions": 1848, "reused": True,
        })
        self.assertEqual(list(decisions.values()), before)
