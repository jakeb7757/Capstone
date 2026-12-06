import io
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TransactionTestCase

from gridforecast.ingestion import eia_study_demand as importer
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study_demand import DEVELOPMENT_D_PARSER as DEVELOPMENT_PARSER
from gridforecast.ingestion.eia_study import (
    MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START, StudyDemandRow, StudyDemandSource, read_eia_study_demand,
)
from gridforecast.models import (
    Authority, AuthorityHour, DemandObservation, ImportRun, PublishedForecastObservation, QualityIssue,
    SelectionDecision, SourceArtifact, SourceRecord, SourceRetrieval,
)
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


class StudyDemandSourceTests(SimpleTestCase):
    def test_frozen_rows_keep_csv_and_workbook_reported_fields_and_locators(self):
        _, sources = read_eia_study_demand(settings.BASE_DIR / STUDY_DIRECTORY)
        self.assertEqual(len(sources), 5)
        balance = next(source for source in sources if source.parent == PARENTS[1])
        csv_row = next(row for row in balance.rows if row.authority == "SWPP"
                       and row.hour == TARGET_START.replace(month=7, day=7))
        self.assertEqual(csv_row.original_locator["parent_record"], "216567")
        self.assertEqual(csv_row.original_locator["parent_line_start"], "216567")
        self.assertEqual(csv_row.payload["Demand (MW)"], "43926")
        self.assertEqual(csv_row.payload["Demand Forecast (MW)"], "46798")
        workbook = next(source for source in sources if source.parent.authority == "SWPP")
        first = next(row for row in workbook.rows if row.hour == TARGET_START)
        self.assertEqual(first.original_locator["cells"]["UTC time"], "B83325")
        self.assertEqual(first.payload["cells"]["B"], "45658.041666666664")
        self.assertEqual(first.payload["Demand"], "34048")
        self.assertEqual(first.payload["Demand forecast"], "33869")


class StudyDemandImportTests(TransactionTestCase):
    def setUp(self):
        self.directory = settings.BASE_DIR / STUDY_DIRECTORY
        manifest = json.loads((self.directory / MANIFEST_NAME).read_bytes())
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=3)
        self.brief = {"manifest_sha256": "fixture", "expected_authority_hours": {"target": 9, "warmup": 3}}
        self.sources = [
            StudyDemandSource(parent, manifest["sources"][parent.name], [])
            for parent in PARENTS if parent.family != "INTERCHANGE"
        ]
        self.sources[0].rows.extend((
            self.csv_row("SWPP", 2, "-10", "0"),
            self.csv_row("SWPP", 3, "17", "bad"),
            self.csv_row("SWPP", 4, "17", "2.5"),
        ))
        self.sources[1].rows.append(self.csv_row("ERCO", 2, "", "12", offset=2))
        self.sources[3].rows.append(StudyDemandRow(
            "MISO", self.warmup, "MISO.xlsx:Published Hourly Data:row:2",
            {"source_file": "MISO.xlsx", "worksheet": "Published Hourly Data", "row": "2",
             "cells": {"UTC time": "B2", "Demand": "G2", "Demand forecast": "F2"}},
            {"UTC time": "45658", "Demand": None, "Demand forecast": "20", "cells": {"B": "45658", "F": "20"}},
        ))
        self.enterContext(patch.multiple(
            importer, WARMUP_START=self.warmup, TARGET_END=self.end,
            PERIODS={"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)},
        ))

    def csv_row(self, authority, ordinal, demand, forecast, *, offset=0):
        instant = TARGET_START + timedelta(hours=offset)
        parent = PARENTS[1 if offset else 0].name
        return StudyDemandRow(
            authority, instant, f"{parent}:extract-record:{ordinal}",
            {"source_file": parent, "extract_record": str(ordinal), "parent_record": str(100 + ordinal),
             "parent_line_start": str(200 + ordinal), "parent_line_end": str(200 + ordinal)},
            {"Balancing Authority": authority, "UTC Time at End of Hour": (instant + timedelta(hours=1)).isoformat(),
             "Demand (MW)": demand, "Demand Forecast (MW)": forecast, "Demand (MW) (Adjusted)": "999"},
        )

    def load(self):
        with patch.object(importer, "read_eia_study_demand", return_value=(self.brief, self.sources)):
            return importer.import_study_demand(self.directory, base_dir=settings.BASE_DIR)

    def test_spine_candidates_and_source_linked_issues(self):
        report = self.load()
        self.assertFalse(report["reused"])
        self.assertEqual(report["expected_authority_hours"], {"target": 9, "warmup": 3})
        self.assertEqual(report["by_period"]["target"]["SWPP"], {
            "absent_hours": 2, "expected_hours": 3, "source_rows": 3, "represented_hours": 1,
            "candidates": {"D": 3, "DF": 1}, "conflicting_keys": 1,
            "numeric_issues": {"D": {}, "DF": {"invalid_numeric": 1, "unsupported_precision": 1}},
        })
        self.assertEqual(report["by_period"]["warmup"]["MISO"]["numeric_issues"], {"D": {"missing": 1}, "DF": {}})
        self.assertEqual(report["by_period"]["target"]["ERCO"]["numeric_issues"], {"D": {"missing": 1}, "DF": {}})
        self.assertEqual(AuthorityHour.objects.count(), 12)
        self.assertEqual(AuthorityHour.objects.filter(interval_start_utc=TARGET_START).count(), 3)
        self.assertEqual(Authority.objects.get(code="MISO").operating_clock, "UTC-05:00")
        self.assertEqual(Authority.objects.get(code="ERCO").operating_clock, "America/Chicago")
        self.assertEqual(ImportRun.objects.filter(status="succeeded").count(), 5)
        self.assertEqual(SourceArtifact.objects.count(), 12)
        self.assertEqual(SourceRetrieval.objects.count(), 5)
        self.assertCountEqual(DemandObservation.objects.values_list("value_mw", flat=True), [-10, 17, 17])
        self.assertCountEqual(PublishedForecastObservation.objects.values_list("value_mw", flat=True), [0, 12, 20])
        self.assertCountEqual(QualityIssue.objects.values_list("code", flat=True),
                              ["missing", "missing", "invalid_numeric", "unsupported_precision", "conflict", "conflict"])
        self.assertFalse(SelectionDecision.objects.exists())

    def test_replay_preserves_ids_timestamps_and_later_review(self):
        first = self.load()
        candidate = PublishedForecastObservation.objects.get(value_mw=0)
        series, hour = candidate.series, candidate.authority_hour
        decision = record_decision(series=series, authority_hour=hour, outcome=SelectionDecision.Outcome.SELECTED,
                                   reviewed_evidence=evidence_snapshot(series=series, authority_hour=hour),
                                   reviewer="Test reviewer", reason="Reviewed raw evidence", candidate=candidate)
        before = list(ImportRun.objects.order_by("pk").values())
        source_ids = list(SourceRecord.objects.order_by("pk").values_list("pk", flat=True))
        self.assertEqual(self.load(), {**first, "reused": True})
        self.assertEqual(list(ImportRun.objects.order_by("pk").values()), before)
        self.assertEqual(list(SourceRecord.objects.order_by("pk").values_list("pk", flat=True)), source_ids)
        self.assertEqual(SelectionDecision.objects.get(), decision)
        self.assertEqual(current_selection(series=series, authority_hour=hour), (candidate, "selected"))

    def test_load_rolls_back_all_five_runs_and_retains_failure(self):
        original = importer._persist_or_verify

        def fail_after_later_source(run, *args, **kwargs):
            original(run, *args, **kwargs)
            if run.configuration["parent_file"] == "MISO.xlsx":
                raise EIAInputError("injected_failure", "test failure", "workbook")

        with patch.object(importer, "_persist_or_verify", side_effect=fail_after_later_source):
            with self.assertRaisesRegex(EIAInputError, "Study load rolled back") as failure:
                self.load()
        self.assertEqual(failure.exception.code, "injected_failure")
        for model in (Authority, AuthorityHour, SourceRecord, DemandObservation, PublishedForecastObservation, QualityIssue):
            self.assertFalse(model.objects.exists())
        self.assertEqual(SourceRetrieval.objects.count(), 5)
        self.assertEqual(ImportRun.objects.filter(status="failed", record_count=0).count(), 5)
        self.assertTrue(all(run.validation_summary["error_locator"] == "workbook" for run in ImportRun.objects.all()))
        with self.assertRaisesRegex(EIAInputError, "is failed"):
            self.load()

    def test_partial_identities_stop_without_restoring_them(self):
        self.load()
        ImportRun.objects.filter(configuration__parent_file__in=["SWPP.xlsx", "ERCO.xlsx"]).delete()
        with self.assertRaisesRegex(EIAInputError, "Only some study import identities"):
            self.load()
        self.assertEqual(ImportRun.objects.count(), 3)

    def test_pending_study_cohort_stops_different_transformation(self):
        self.load()
        ImportRun.objects.update(status=ImportRun.Status.PENDING, finished_at=None)
        with patch.object(importer, "PARSER_VERSION", "another-version"):
            with self.assertRaisesRegex(EIAInputError, "A study demand import is pending"):
                self.load()
        self.assertEqual(ImportRun.objects.count(), 5)

    def test_reuse_rejects_changed_typed_candidate(self):
        self.load()
        DemandObservation.objects.filter(value_mw=-10).update(value_mw=40)
        with self.assertRaisesRegex(EIAInputError, "Retained candidate evidence disagrees"):
            self.load()

    def test_reuse_rejects_missing_diagnostics_even_when_counts_and_run_status_match(self):
        self.load()
        QualityIssue.objects.filter(code="missing").delete()
        with self.assertRaisesRegex(EIAInputError, "Retained numeric or conflict diagnostics disagree"):
            self.load()

    def test_reuse_rejects_missing_acquisition_without_repair(self):
        self.load()
        SourceRetrieval.objects.filter(product__contains="workbook").delete()
        with self.assertRaisesRegex(EIAInputError, "Retained acquisition evidence is absent"):
            self.load()
        self.assertEqual(SourceRetrieval.objects.count(), 2)

    def test_development_database_is_rejected_before_study_writes(self):
        self.load()
        ImportRun.objects.filter(configuration__parent_file="SWPP.xlsx").update(parser_name=DEVELOPMENT_PARSER)
        with self.assertRaisesRegex(EIAInputError, "Use the separate study database"):
            self.load()
        self.assertEqual(ImportRun.objects.count(), 5)
        self.assertEqual(SourceArtifact.objects.count(), 12)

    def test_invalid_package_command_stops_before_database_writes(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(CommandError, "input_unreadable"):
                call_command("import_eia_study_demand", package_dir=str(Path(directory)), stdout=io.StringIO())
        self.assertFalse(SourceArtifact.objects.exists())
        self.assertFalse(ImportRun.objects.exists())
