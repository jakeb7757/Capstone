import io
import json
from datetime import timedelta
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TransactionTestCase

from gridforecast.ingestion import eia_study_demand as importer
from gridforecast.ingestion.eia_csv import BALANCE_CONTRACT, CSV_CONTRACT, EIAInputError
from gridforecast.ingestion.eia_study import (
    MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START, StudyDemandRow, StudyDemandSource,
    _verify_csv, read_eia_study_sources,
)
from gridforecast.models import (
    AuthorityHour, FuelGenerationObservation, ImportRun, QualityIssue, SelectionDecision,
    SeriesDefinition, SourceArtifact, SourceRecord, SourceRetrieval,
)


class StudyFuelSourceTests(SimpleTestCase):
    def test_frozen_sources_keep_exact_fuel_fields_and_original_locators(self):
        fields = importer.FUEL_IMPORT.source_fields
        _, sources = read_eia_study_sources(settings.BASE_DIR / STUDY_DIRECTORY, fields)
        self.assertEqual(len(sources), 5)
        self.assertEqual(sum(len(source.rows) for source in sources), 28512)
        balance = next(source for source in sources if source.parent == PARENTS[1])
        csv_row = next(row for row in balance.rows if row.authority == "SWPP"
                       and row.hour == TARGET_START.replace(month=7, day=7))
        workbook = next(source for source in sources if source.parent.authority == "SWPP")
        workbook_row = next(row for row in workbook.rows if row.hour == TARGET_START)
        for family, row in (("BALANCE", csv_row), ("WORKBOOK", workbook_row)):
            self.assertEqual(len(fields[family]), 16)
            self.assertLessEqual(set(fields[family].values()), row.payload.keys())
        self.assertEqual(csv_row.original_locator["parent_record"], "216567")
        self.assertEqual(csv_row.original_locator["parent_line_start"], "216567")
        self.assertEqual(csv_row.payload[fields["BALANCE"]["FUEL_NG"]], "17636")
        self.assertEqual(csv_row.payload[fields["BALANCE"]["FUEL_WND"]], "5766")
        self.assertEqual(csv_row.payload[fields["BALANCE"]["FUEL_WNB"]], "")
        self.assertEqual(workbook_row.original_locator["cells"]["UTC time"], "B83325")
        self.assertEqual(workbook_row.original_locator["cells"]["NG: NG"], "S83325")
        self.assertEqual(workbook_row.original_locator["cells"]["NG: WNB"], "AB83325")
        self.assertEqual(workbook_row.payload["NG: NG"], "10853")
        self.assertEqual(workbook_row.payload["cells"]["S"], "10853")
        self.assertIsNone(workbook_row.payload["NG: WNB"])

    def test_balance_header_requires_all_reported_fuel_fields(self):
        fields = importer.FUEL_IMPORT.source_fields["BALANCE"]
        missing = fields["FUEL_WNB"]
        header = sorted(BALANCE_CONTRACT.required_columns | (set(fields.values()) - {missing}))
        with self.assertRaisesRegex(EIAInputError, "Extract header is missing a reported study field") as failure:
            list(_verify_csv(
                PARENTS[0], {"contract": CSV_CONTRACT, "header": header},
                (",".join(header) + "\n").encode("ascii"), b"", source_fields=fields.values(),
            ))
        self.assertEqual(failure.exception.code, "csv_header")


class StudyFuelImportTests(TransactionTestCase):
    def setUp(self):
        self.package_dir = settings.BASE_DIR / STUDY_DIRECTORY
        manifest = json.loads((self.package_dir / MANIFEST_NAME).read_bytes())
        self.sources = [StudyDemandSource(parent, manifest["sources"][parent.name], [])
                        for parent in PARENTS if parent.family != "INTERCHANGE"]
        self.fields = importer.FUEL_IMPORT.source_fields
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=2)
        self.sources[0].rows.extend((
            self.csv_row("SWPP", 2, FUEL_NG="-10", FUEL_WND="-0"),
            self.csv_row("SWPP", 3, FUEL_NG="-10", FUEL_WND="4"),
            self.csv_row("SWPP", 4, FUEL_NG="17", FUEL_OIL="9223372036854775808"),
            self.csv_row("ERCO", 5, FUEL_NG="bad", FUEL_WND="2.5"),
        ))
        workbook_fields = dict.fromkeys(self.fields["WORKBOOK"].values())
        workbook_fields["NG: NG"] = "25"
        self.sources[3].rows.append(StudyDemandRow(
            "MISO", self.warmup, "MISO.xlsx:Published Hourly Data:row:2",
            {"source_file": "MISO.xlsx", "worksheet": "Published Hourly Data", "row": "2",
             "cells": {"UTC time": "B2", "NG: NG": "S2", "NG: WNB": "AB2"}},
            {**workbook_fields, "UTC time": "45658", "cells": {"B": "45658", "S": "25", "AB": None}},
        ))
        self.brief = {"manifest_sha256": "fixture", "expected_authority_hours": {"target": 6, "warmup": 3}}
        self.enterContext(patch.multiple(
            importer, WARMUP_START=self.warmup, TARGET_END=self.end,
            PERIODS={"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)},
        ))

    def csv_row(self, authority, ordinal, **values):
        fields = self.fields["BALANCE"]
        payload = {field: values.get(product, "") for product, field in fields.items()}
        parent = self.sources[0].parent.name
        return StudyDemandRow(
            authority, TARGET_START, f"{parent}:extract-record:{ordinal}",
            {"source_file": parent, "extract_record": str(ordinal), "parent_record": str(100 + ordinal),
             "parent_line_start": str(100 + ordinal), "parent_line_end": str(100 + ordinal)},
            {**payload, "Balancing Authority": authority, "UTC Time at End of Hour": "2025-01-01T01:00:00Z"},
        )

    def command(self, directory):
        output = io.StringIO()
        call_command("import_eia_study_fuel_generation", f"--package-dir={directory}", stdout=output)
        return json.loads(output.getvalue())

    def load(self):
        with patch.object(importer, "read_eia_study_sources", return_value=(self.brief, self.sources)) as reader:
            output = self.command(self.package_dir)
        reader.assert_called_once_with(self.package_dir, fields=self.fields)
        return output

    def test_import_preserves_source_lineage_fuel_diagnostics_and_spine(self):
        report = self.load()
        self.assertFalse(report["reused"])
        self.assertEqual(report["expected_authority_hours"], {"target": 6, "warmup": 3})
        self.assertEqual(AuthorityHour.objects.count(), 9)
        self.assertEqual(SeriesDefinition.objects.filter(family="fuel_generation").count(), 48)
        self.assertEqual(ImportRun.objects.filter(status="succeeded").count(), 5)
        self.assertEqual(len(report["runs"]), 5)
        self.assertEqual(SourceArtifact.objects.count(), 12)
        self.assertEqual(SourceRetrieval.objects.count(), 5)
        self.assertEqual(SourceRecord.objects.count(), 5)
        swpp = report["by_period"]["target"]["SWPP"]
        self.assertEqual((swpp["source_rows"], swpp["represented_hours"], swpp["absent_hours"]), (3, 1, 1))
        self.assertEqual(swpp["conflicting_keys"], 2)
        self.assertEqual(swpp["candidates"], {
            **dict.fromkeys(self.fields["BALANCE"], 0), "FUEL_NG": 3, "FUEL_WND": 2,
        })
        self.assertEqual(swpp["numeric_issues"]["FUEL_OIL"], {"missing": 2, "invalid_numeric": 1})
        erco = report["by_period"]["target"]["ERCO"]
        self.assertEqual(erco["numeric_issues"]["FUEL_NG"], {"invalid_numeric": 1})
        self.assertEqual(erco["numeric_issues"]["FUEL_WND"], {"unsupported_precision": 1})

        record = SourceRecord.objects.get(original_locator__parent_record="102")
        self.assertEqual(record.import_run.configuration["source_fields"], self.fields["BALANCE"])
        self.assertEqual(record.import_run.configuration["numeric_contract"], "whole-mw-adr0041-v1")
        candidates = FuelGenerationObservation.objects.filter(source_record=record)
        self.assertEqual(dict(candidates.values_list("series__product", "value_mw")), {"FUEL_NG": -10, "FUEL_WND": 0})
        self.assertEqual(candidates.values("authority_hour_id").distinct().count(), 1)
        for candidate in candidates:
            candidate.full_clean()
        self.assertCountEqual(FuelGenerationObservation.objects.filter(
            series__authority__code="SWPP", series__product="FUEL_NG",
        ).values_list("value_mw", flat=True), [-10, -10, 17])
        conflicts = QualityIssue.objects.filter(code="conflict").values_list(
            "series__product", "source_record__original_locator",
        )
        self.assertCountEqual(
            [(product, locator["parent_record"]) for product, locator in conflicts],
            [("FUEL_WND", "103"), ("FUEL_NG", "104")],
        )
        workbook = FuelGenerationObservation.objects.get(series__authority__code="MISO")
        self.assertEqual((workbook.source_value_field, workbook.value_mw), ("NG: NG", 25))
        self.assertEqual(workbook.source_record.original_locator["cells"]["NG: NG"], "S2")
        blank = QualityIssue.objects.get(series__product="FUEL_WNB", source_record=workbook.source_record)
        self.assertEqual(blank.code, "missing")
        self.assertIn("NG: WNB", blank.message)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_exact_replay_preserves_evidence_ids_timestamps_and_summaries(self):
        first = self.load()
        models = (AuthorityHour, SeriesDefinition, ImportRun, SourceRecord, FuelGenerationObservation, QualityIssue)
        before = {model: list(model.objects.order_by("pk").values()) for model in models}
        self.assertEqual(self.load(), {**first, "reused": True})
        for model, expected in before.items():
            self.assertEqual(list(model.objects.order_by("pk").values()), expected)

    def test_replay_rejects_missing_extra_and_misassigned_candidates_in_the_same_model(self):
        self.load()
        candidate = FuelGenerationObservation.objects.get(source_record__original_locator__parent_record="102",
                                                          series__product="FUEL_NG")
        blank_series = SeriesDefinition.objects.get(authority=candidate.series.authority, product="FUEL_WNB")
        extra = FuelGenerationObservation.objects.create(
            authority_hour=candidate.authority_hour, source_record=candidate.source_record, series=blank_series,
            source_value_field=self.fields["BALANCE"]["FUEL_WNB"], value_mw=0,
        )
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()
        extra.delete()
        FuelGenerationObservation.objects.filter(pk=candidate.pk).update(series=blank_series)
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()
        candidate.delete()
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()

    def test_replay_rejects_changed_diagnostics(self):
        self.load()
        QualityIssue.objects.filter(series__product="FUEL_WNB", code="missing").update(message="Altered diagnostic")
        with self.assertRaisesMessage(CommandError, "Retained numeric or conflict diagnostics disagree"):
            self.load()

    def test_missing_workbook_header_stops_the_command_before_database_writes(self):
        directory = Path(self.enterContext(TemporaryDirectory())) / "eia"
        copytree(self.package_dir, directory)
        manifest_path = directory / MANIFEST_NAME
        manifest = json.loads(manifest_path.read_bytes())
        layout = manifest["sources"]["SWPP.xlsx"]["format"]
        layout["columns"] = [pair for pair in layout["columns"] if pair[1] != "NG: WNB"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "workbook_header: Worksheet header is missing a reported study field"):
            self.command(directory)
        for model in (ImportRun, SourceArtifact, SourceRecord, AuthorityHour):
            self.assertFalse(model.objects.exists())

    def test_failed_late_run_rolls_back_the_cohort_and_blocks_retry(self):
        persist = importer._persist_or_verify

        def inject_failure(run, *args, **kwargs):
            persist(run, *args, **kwargs)
            if run.configuration["parent_file"] == "MISO.xlsx":
                raise EIAInputError("fixture_failure", "Inject failure after writing fuel candidates.")

        with patch.object(importer, "_persist_or_verify", side_effect=inject_failure):
            with self.assertRaisesMessage(CommandError, "fixture_failure"):
                self.load()
        self.assertEqual(ImportRun.objects.filter(status="failed", record_count=0).count(), 5)
        for model in (AuthorityHour, SeriesDefinition, SourceRecord, FuelGenerationObservation, QualityIssue):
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
        for parser in (importer.DEVELOPMENT_PARSER, importer.DEVELOPMENT_GENERATION_PARSER, importer.DEVELOPMENT_FUEL_PARSER):
            with self.subTest(parser=parser):
                ImportRun.objects.filter(pk=run.pk).update(parser_name=parser)
                with self.assertRaisesMessage(CommandError, "Use the separate study database"):
                    self.load()
                self.assertEqual(ImportRun.objects.count(), 5)
