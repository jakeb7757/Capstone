import hashlib
import io
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone

from gridforecast import study_demand_selection as review
from gridforecast.ingestion import eia_study_demand as importer
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import (
    AUTHORITIES, MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START,
    StudyDemandRow, StudyDemandSource, read_eia_study_generation,
)
from gridforecast.models import (
    AggregateGenerationObservation, AuthorityHour, ImportRun, QualityIssue,
    SelectionDecision, SourceRecord,
)
from gridforecast.selection import current_selection


class StudyGenerationSourceTests(SimpleTestCase):
    def test_verified_sources_project_reported_generation_and_original_locators(self):
        _, sources = read_eia_study_generation(settings.BASE_DIR / STUDY_DIRECTORY)
        self.assertEqual(sum(len(source.rows) for source in sources), 28_512)
        self.assertEqual([source.parent.family for source in sources], ["BALANCE"] * 2 + ["WORKBOOK"] * 3)
        swpp = next(source for source in sources if source.parent.authority == "SWPP")
        first = next(row for row in swpp.rows if row.hour == TARGET_START)
        self.assertEqual(first.payload["Net generation"], "33660")
        self.assertEqual(first.payload["cells"]["B"], "45658.041666666664")
        self.assertEqual(first.original_locator["cells"], {"UTC time": "B83325", "Net generation": "J83325"})
        july = next(row for row in sources[1].rows if row.authority == "SWPP"
                    and row.hour == TARGET_START.replace(month=7, day=7))
        self.assertEqual(july.payload["Net Generation (MW)"], "43941")
        self.assertEqual(july.original_locator["parent_record"], "216567")


class StudyGenerationWorkflowTests(TransactionTestCase):
    def setUp(self):
        self.package_dir = settings.BASE_DIR / STUDY_DIRECTORY
        self.report_path = Path(self.enterContext(TemporaryDirectory())) / "generation.json"
        warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=1)
        periods = {"target": (TARGET_START, self.end), "warmup": (warmup, TARGET_START)}
        manifest = json.loads((self.package_dir / MANIFEST_NAME).read_bytes())
        self.sources = [StudyDemandSource(parent, manifest["sources"][parent.name], [])
                        for parent in PARENTS if parent.family != "INTERCHANGE"]
        for index, (authority, value) in enumerate(zip(AUTHORITIES, ("-10", "0", ""), strict=True), 2):
            self.sources[0].rows.append(self.csv_row(self.sources[0], authority, index, value))
        for source in self.sources[2:]:
            source.rows.append(StudyDemandRow(
                source.parent.authority, warmup, f"{source.parent.name}:row:2",
                {"source_file": source.parent.name, "row": "2", "cells": {"UTC time": "B2", "Net generation": "J2"}},
                {"UTC time": "45658", "Net generation": "25", "cells": {"B": "45658", "J": "25"}},
            ))
        package = {"manifest_sha256": "fixture", "expected_authority_hours": {"target": 3, "warmup": 3}}
        self.enterContext(patch.multiple(importer, WARMUP_START=warmup, TARGET_END=self.end, PERIODS=periods))
        self.enterContext(patch.object(review, "PERIODS", periods))
        for module in (importer, review):
            self.enterContext(patch.object(module, "read_eia_study_generation", return_value=(package, self.sources)))

    def csv_row(self, source, authority, ordinal, value):
        return StudyDemandRow(
            authority, TARGET_START, f"{source.parent.name}:extract-record:{ordinal}",
            {"source_file": source.parent.name, "parent_record": str(100 + ordinal)},
            {"Balancing Authority": authority, "UTC Time at End of Hour": self.end.isoformat(),
             "Net Generation (MW)": value, "Net Generation (MW) (Adjusted)": "500"},
        )

    def command(self, name, *args):
        output = io.StringIO()
        call_command(name, *args, stdout=output)
        return json.loads(output.getvalue())

    def load(self):
        return self.command("import_eia_study_generation", f"--package-dir={self.package_dir}")

    def export(self):
        return self.command("review_eia_study_generation_selection", "--export", str(self.report_path))

    def apply(self, digest):
        return self.command("review_eia_study_generation_selection", "--apply", str(self.report_path),
                            "--reviewed-sha256", digest, "--reviewer", "Isolated test reviewer",
                            "--reason", "Review NG fixture evidence")

    def test_import_review_and_replay_keep_a_verified_blank_unselected(self):
        with self.assertRaisesMessage(CommandError, "study_import_required"):
            self.export()
        loaded = self.load()
        self.assertFalse(loaded["reused"])
        self.assertEqual(loaded["by_period"]["target"]["ERCO"]["numeric_issues"], {"NG": {"missing": 1}})
        self.assertEqual(AuthorityHour.objects.count(), 6)
        self.assertEqual(SourceRecord.objects.count(), 6)
        self.assertEqual(ImportRun.objects.count(), 5)
        self.assertEqual(set(ImportRun.objects.values_list("configuration__numeric_contract", flat=True)),
                         {"whole-mw-adr0038-v1"})
        self.assertFalse(SelectionDecision.objects.exists())

        exported = self.export()
        digest = exported["sha256"]
        self.assertEqual(digest, hashlib.sha256(self.report_path.read_bytes()).hexdigest())
        self.assertEqual(exported["summary"]["expected_keys"], 6)
        self.assertEqual(exported["summary"]["reported_blank_keys"], 1)
        self.assertFalse(SelectionDecision.objects.exists())
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            self.export()
        report = json.loads(self.report_path.read_bytes())
        self.assertEqual(report["schema_version"], review.GENERATION_SCHEMA)
        self.assertEqual(report["scope"]["products"], ["NG"])
        blank = next(entry for entry in report["entries"] if entry["disposition"] == "reported_blank")
        records = {row["id"]: row for row in report["source_records"]}
        self.assertEqual(records[blank["quality_issues"][0]["source_record_id"]]["original_locator"]["parent_record"], "104")
        with self.assertRaisesMessage(CommandError, "does not match the file"):
            self.apply("0" * 64)

        applied = self.apply(digest)
        self.assertEqual(applied["selected_keys"], 5)
        self.assertFalse(applied["reused"])
        self.assertFalse(SelectionDecision.objects.filter(
            series_id=blank["series_id"], authority_hour_id=blank["authority_hour_id"],
        ).exists())
        candidate = AggregateGenerationObservation.objects.get(value_mw=-10)
        selected, status = current_selection(series=candidate.series, authority_hour=candidate.authority_hour)
        self.assertEqual((selected, status), (candidate, "selected"))
        self.assertTrue(SelectionDecision.objects.filter(aggregate_generation_candidate__value_mw=0).exists())
        selection_ids = list(SelectionDecision.objects.order_by("pk").values_list("pk", "decided_at"))
        self.assertTrue(self.apply(digest)["reused"])
        self.assertEqual(self.load(), dict(loaded, reused=True))
        self.assertEqual(list(SelectionDecision.objects.order_by("pk").values_list("pk", "decided_at")), selection_ids)

    def test_conflicts_and_invalid_numbers_are_retained_and_block_review(self):
        source = self.sources[1]
        source.rows.extend((self.csv_row(source, "SWPP", 2, "45"), self.csv_row(source, "MISO", 3, "invalid"),
                            self.csv_row(source, "ERCO", 4, "1.5")))
        loaded = self.load()["by_period"]["target"]
        self.assertEqual(loaded["SWPP"]["conflicting_keys"], 1)
        self.assertEqual(loaded["MISO"]["numeric_issues"], {"NG": {"invalid_numeric": 1}})
        self.assertEqual(loaded["ERCO"]["numeric_issues"], {"NG": {"missing": 1, "unsupported_precision": 1}})
        exported = self.export()
        self.assertEqual(exported["summary"]["blocked_keys"], 3)
        with self.assertRaisesMessage(CommandError, "3 blocked keys"):
            self.apply(exported["sha256"])
        self.assertFalse(SelectionDecision.objects.exists())

    def test_changed_candidate_invalidates_reuse_and_review(self):
        self.load()
        digest = self.export()["sha256"]
        AggregateGenerationObservation.objects.filter(value_mw=-10).update(value_mw=10)
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.apply(digest)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_apply_rolls_back_on_evidence_change_then_refuses_intervening_history(self):
        self.load()
        digest = self.export()["sha256"]
        append = review._append_selections
        candidate = AggregateGenerationObservation.objects.get(value_mw=-10)

        def add_issue_after_append(*args):
            append(*args)
            QualityIssue.objects.create(
                series=candidate.series, authority_hour=candidate.authority_hour,
                code=QualityIssue.Code.ANOMALY, message="New evidence", created_at=timezone.now(),
            )

        with patch.object(review, "_append_selections", side_effect=add_issue_after_append):
            with self.assertRaisesMessage(CommandError, "Study evidence changed during application"):
                self.apply(digest)
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertFalse(QualityIssue.objects.filter(code=QualityIssue.Code.ANOMALY).exists())

        self.apply(digest)
        SelectionDecision.objects.filter(aggregate_generation_candidate=candidate).update(reason="Changed reason")
        with self.assertRaisesMessage(CommandError, "Unrelated or intervening study NG decision history"):
            self.apply(digest)
        self.assertEqual(SelectionDecision.objects.count(), 5)

    def test_import_rollback_retains_failure_and_prevents_retry(self):
        persist = importer._persist_or_verify

        def inject_failure(run, *args, **kwargs):
            persist(run, *args, **kwargs)
            if run.configuration["parent_file"] == "MISO.xlsx":
                raise EIAInputError("fixture_failure", "Inject a failure in a later NG run.")

        with patch.object(importer, "_persist_or_verify", side_effect=inject_failure):
            with self.assertRaisesMessage(CommandError, "fixture_failure"):
                self.load()
        self.assertEqual(ImportRun.objects.filter(status=ImportRun.Status.FAILED, record_count=0).count(), 5)
        for model in (AuthorityHour, SourceRecord, AggregateGenerationObservation, QualityIssue):
            self.assertFalse(model.objects.exists())
        with self.assertRaisesMessage(CommandError, "is failed"):
            self.load()

    def test_partial_cohort_stops_without_creating_missing_run(self):
        self.load()
        ImportRun.objects.get(configuration__parent_file=self.sources[1].parent.name).delete()
        with self.assertRaisesMessage(CommandError, "Only some study import identities"):
            self.load()
        self.assertEqual(ImportRun.objects.count(), 4)

    def test_bounded_imports_are_rejected_before_annual_writes(self):
        self.load()
        run = ImportRun.objects.get(configuration__parent_file=self.sources[1].parent.name)
        for parser in (importer.DEVELOPMENT_PARSER, importer.DEVELOPMENT_GENERATION_PARSER):
            with self.subTest(parser=parser):
                ImportRun.objects.filter(pk=run.pk).update(parser_name=parser)
                with self.assertRaisesMessage(CommandError, "Use the separate study database"):
                    self.load()
                self.assertEqual(ImportRun.objects.count(), 5)
