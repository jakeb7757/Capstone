"""Bilateral source, load, and replay contracts from ADR-0048."""

import json
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import SimpleTestCase, TransactionTestCase

from gridforecast.ingestion import eia_import
from gridforecast.ingestion.eia_csv import (
    COUNTERPARTY_COLUMN, INTERCHANGE_CONTRACT, INTERCHANGE_COUNTERPARTIES, INTERCHANGE_DIRECTORY, START,
    EIAInputError, build_slice, json_bytes, package_rows, read_package, sha256,
)
from gridforecast.ingestion.electricity import register_candidate
from gridforecast.models import (
    Authority, AuthorityHour, BilateralInterchangeObservation, DemandObservation, ImportRun, QualityIssue,
    SelectionDecision, SeriesDefinition, SourceArtifact, SourceRecord, SourceRetrieval,
)
from gridforecast.models.electricity import BILATERAL_INTERCHANGE_FIELD
from gridforecast.tests.test_eia_import import PackageFixtures, csv_bytes


UTC_LABEL = "07/07/2025 1:00:00 AM"
HEADER = ["Balancing Authority", COUNTERPARTY_COLUMN, "UTC Time at End of Hour", BILATERAL_INTERCHANGE_FIELD, "Note"]
SOURCE_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_INTERCHANGE_2025_Jul_Dec.csv"


class BilateralPackageFixtures(PackageFixtures):
    def make_package(self, rows=None, *, raw=None):
        self.package_count += 1
        directory = self.workspace / str(self.package_count)
        directory.mkdir()
        parent = directory / "synthetic-parent.csv"
        parent.write_bytes(raw if raw is not None else csv_bytes(
            rows if rows is not None else [["SWPP", "MISO", UTC_LABEL, "-157", "synthetic"]], header=HEADER,
        ))
        digest = sha256(parent.read_bytes())
        metadata = directory / "synthetic-acquisition.json"
        metadata.write_bytes(json_bytes({
            "url": SOURCE_URL, "retrieved_at_utc": "2026-10-27T12:00:00+00:00", "http_status": 200,
            "bytes": parent.stat().st_size, "sha256": digest, "headers": {},
        }))
        output = directory / "bundle"
        build_slice(parent, metadata, digest, output, contract=INTERCHANGE_CONTRACT)
        return {
            "directory": output, "parent": parent, "metadata": metadata, "source": output / "interchange.csv.gz",
            "manifest": output / "records.json", "retrieval": output / "retrieval.json",
        }

    def read(self, package):
        return read_package(
            package["source"], package["manifest"], package["retrieval"], contract=INTERCHANGE_CONTRACT,
        )

    def load(self, package):
        return eia_import.import_bilateral_interchange_slice(
            package["source"], package["manifest"], package["retrieval"], base_dir=self.workspace,
        )


class BilateralSourceTests(BilateralPackageFixtures, SimpleTestCase):
    def test_preserves_bytes_and_logical_locators_for_blank_and_duplicate_rows(self):
        selected = [
            ["SWPP", "MISO", UTC_LABEL, "", "first line\r\nsecond line"],
            ["SWPP", "MISO", UTC_LABEL, "0", 'reported "zero"'],
        ]
        rows = [
            ["MISO", "SWPP", UTC_LABEL, "157", "reverse perspective"],
            *selected,
            ["SWPP", "EPE", "07/14/2025 1:00:00 AM", "42", "outside week"],
        ]
        package = self.make_package(raw=csv_bytes(rows, header=HEADER, bom=True))
        decoded = self.read(package)
        self.assertEqual(decoded.csv_bytes, csv_bytes(selected, header=HEADER, bom=True))
        first, second = list(package_rows(decoded))
        self.assertEqual(first[0], START)
        self.assertEqual(first[1][BILATERAL_INTERCHANGE_FIELD], "")
        self.assertEqual(first[2], "eia930-interchange-csv-v1:parent-record:3")
        self.assertEqual(first[3]["parent_line_end"], "4")
        self.assertEqual(second[3]["parent_record"], "4")
        self.assertEqual(second[3]["parent_line_start"], "5")

    def test_rebuild_matches_and_rejects_wrong_parent_and_different_output(self):
        package = self.make_package()
        digest = sha256(package["parent"].read_bytes())
        rebuilt = self.workspace / "rebuilt"
        output = StringIO()
        call_command(
            "build_eia_bilateral_interchange_slice", parent_csv=package["parent"],
            retrieval_metadata=package["metadata"], expected_parent_sha256=digest, output_dir=rebuilt, stdout=output,
        )
        for key in ("source", "manifest", "retrieval"):
            self.assertEqual((rebuilt / package[key].name).read_bytes(), package[key].read_bytes())
        self.assertEqual(json.loads(output.getvalue())["source_records"], 1)

        with self.assertRaisesRegex(EIAInputError, "Parent bytes changed"):
            build_slice(package["parent"], package["metadata"], "0" * 64, rebuilt, contract=INTERCHANGE_CONTRACT)
        rebuilt_manifest = rebuilt / "records.json"
        rebuilt_manifest.write_bytes(b"retain this different content")
        with self.assertRaisesRegex(EIAInputError, "nothing overwritten"):
            build_slice(package["parent"], package["metadata"], digest, rebuilt, contract=INTERCHANGE_CONTRACT)
        self.assertEqual(rebuilt_manifest.read_bytes(), b"retain this different content")

    def test_rejects_changed_extract_and_incoherent_parent_mapping(self):
        package = self.make_package()
        original = package["source"].read_bytes()
        package["source"].write_bytes(original + b"altered")
        with self.assertRaisesRegex(EIAInputError, "Stored extract bytes"):
            self.read(package)
        package["source"].write_bytes(original)
        manifest = json.loads(package["manifest"].read_bytes())
        manifest["records"][0]["parent_line_end"] = 1
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaisesRegex(EIAInputError, "not ordered and coherent"):
            self.read(package)


class BilateralImportTests(BilateralPackageFixtures, TransactionTestCase):
    def test_candidate_rows_and_coverage_distinguish_absence_blank_and_revisions(self):
        rows = [
            ["SWPP", "MISO", UTC_LABEL, "-157", "first"],
            ["SWPP", "MISO", UTC_LABEL, "-157", "equal"],
            ["SWPP", "MISO", UTC_LABEL, "0", "conflict"],
            ["SWPP", "EPE", UTC_LABEL, "", "blank"],
            ["SWPP", "EPE", "07/07/2025 2:00:00 AM", "garbage", ""],
            ["SWPP", "EPE", "07/07/2025 3:00:00 AM", "1.5", ""],
            ["SWPP", "EPE", "07/07/2025 4:00:00 AM", str(2**63), ""],
        ]
        package = self.make_package(rows)
        summary = self.load(package)
        self.assertEqual(summary["source_record_count"], 7)
        self.assertEqual(summary["expected_hours"], 168)
        self.assertEqual(summary["represented_hours"], 4)
        self.assertEqual(summary["expected_counterparty_hours"], 1848)
        self.assertEqual(summary["represented_counterparty_hours"], 5)
        self.assertEqual(summary["bilateral_interchange_candidates"], 3)
        self.assertEqual(summary["conflicting_key_count"], 1)
        self.assertEqual(summary["numeric_issue_counts"], {"missing": 1, "invalid_numeric": 2, "unsupported_precision": 1})
        self.assertEqual(summary["counterparties"]["MISO"]["represented_hours"], 1)
        self.assertEqual(summary["counterparties"]["MISO"]["bilateral_interchange_candidates"], 3)
        self.assertEqual(summary["counterparties"]["EPE"]["numeric_issue_counts"], summary["numeric_issue_counts"])
        self.assertEqual(summary["counterparties"]["PNM"]["source_record_count"], 0)
        self.assertEqual(len(summary["counterparties"]["PNM"]["absent_utc_hours"]), 168)
        self.assertEqual(tuple(summary["counterparties"]), INTERCHANGE_COUNTERPARTIES)
        self.assertEqual(list(BilateralInterchangeObservation.objects.order_by("pk").values_list("value_mw", flat=True)),
                         [-157, -157, 0])
        self.assertEqual(QualityIssue.objects.get(code=QualityIssue.Code.MISSING).series.counterparty_code, "EPE")
        self.assertEqual(AuthorityHour.objects.count(), 168)
        self.assertEqual(SourceRecord.objects.count(), 7)
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertEqual(self.load(package), dict(summary, reused=True))

    def test_rejects_missing_or_mismatched_header_before_writes(self):
        package = self.make_package()
        manifest = json.loads(package["manifest"].read_bytes())
        manifest["csv"]["header"].remove(BILATERAL_INTERCHANGE_FIELD)
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaisesRegex(EIAInputError, "reported INTERCHANGE columns"):
            self.load(package)
        package = self.make_package()
        header = HEADER[:-1] + ["Renamed"]
        self.rewrite_csv(package, csv_bytes([["SWPP", "MISO", UTC_LABEL, "", "synthetic"]], header=header))
        with self.assertRaisesRegex(EIAInputError, "Extract header disagrees"):
            self.load(package)
        self.assertFalse(ImportRun.objects.exists())
        self.assertFalse(SourceArtifact.objects.exists())

    def test_rejects_wrong_reporter_neighbor_and_hour_with_raw_locator(self):
        for reporter, counterparty, label in [
            ("MISO", "SWPP", UTC_LABEL), ("SWPP", "ZZZZ", UTC_LABEL), ("SWPP", "SWPP", UTC_LABEL),
            ("SWPP", "MISO", "07/14/2025 1:00:00 AM"),
        ]:
            with self.subTest(reporter=reporter, counterparty=counterparty, label=label):
                package = self.make_package()
                self.rewrite_csv(package, csv_bytes([[reporter, counterparty, label, "", ""]], header=HEADER))
                with self.assertRaises(EIAInputError) as error:
                    self.load(package)
                self.assertEqual(error.exception.code, "scope_invalid")
                self.assertEqual(error.exception.locator, "eia930-interchange-csv-v1:parent-record:2")
        self.assertEqual(ImportRun.objects.filter(status=ImportRun.Status.FAILED).count(), 4)
        self.assertFalse(SourceRecord.objects.exists())
        self.assertFalse(QualityIssue.objects.exists())
        self.assertFalse(AuthorityHour.objects.exists())

    def test_registration_requires_the_series_keys_and_approved_field_even_for_a_blank(self):
        package = self.make_package([["SWPP", "MISO", UTC_LABEL, "", ""]])
        self.load(package)
        record = SourceRecord.objects.get()
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        for neighbor, field in [("MISO", "Note"), ("EPE", BILATERAL_INTERCHANGE_FIELD)]:
            with self.subTest(neighbor=neighbor, field=field), self.assertRaises(ValidationError):
                register_candidate(
                    series=SeriesDefinition.objects.get(counterparty_code=neighbor), authority_hour=hour,
                    source_record=record, source_value_field=field,
                )
        self.assertEqual(QualityIssue.objects.count(), 1)

    def test_retains_failed_or_pending_run_after_rolling_back_new_observations(self):
        package = self.make_package()
        register = eia_import.register_candidate

        def fail_after_registration(**fields):
            register(**fields)
            raise RuntimeError("synthetic failure")

        with patch.object(eia_import, "register_candidate", side_effect=fail_after_registration):
            with self.assertRaisesRegex(EIAInputError, "failed; new load data rolled back"):
                self.load(package)
        self.assertEqual(ImportRun.objects.get().status, ImportRun.Status.FAILED)
        self.assertEqual(SourceArtifact.objects.count(), 2)
        self.assertEqual(SourceRetrieval.objects.count(), 1)
        for model in (Authority, AuthorityHour, SeriesDefinition, SourceRecord, BilateralInterchangeObservation):
            self.assertFalse(model.objects.exists())
        with self.assertRaisesRegex(EIAInputError, "is failed; inspect"):
            self.load(package)

        another = self.make_package([["SWPP", "MISO", UTC_LABEL, "5", "another artifact"]])
        with patch.object(eia_import, "_load_or_verify_bilateral", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.load(another)
        self.assertEqual(ImportRun.objects.filter(status=ImportRun.Status.PENDING).count(), 1)
        with self.assertRaisesRegex(EIAInputError, "is pending; inspect"):
            self.load(another)

    def test_replay_refuses_corrupt_locators_values_issues_summary_and_foreign_candidates(self):
        package = self.make_package([
            ["SWPP", "MISO", UTC_LABEL, "-157", "first"],
            ["SWPP", "MISO", UTC_LABEL, "0", "disagreement"],
            ["SWPP", "EPE", UTC_LABEL, "", "blank"],
        ])
        summary = self.load(package)
        candidate = BilateralInterchangeObservation.objects.get(value_mw=-157)
        record = candidate.source_record
        for query, field, original, changed in [
            (SourceRecord.objects.filter(pk=record.pk), "original_locator", record.original_locator, {}),
            (BilateralInterchangeObservation.objects.filter(pk=candidate.pk), "value_mw", -157, -158),
            (ImportRun.objects.all(), "validation_summary", summary, dict(summary, conflicting_key_count=0)),
        ]:
            with self.subTest(field=field):
                query.update(**{field: changed})
                with self.assertRaises(EIAInputError) as error:
                    self.load(package)
                self.assertEqual(error.exception.code, "reuse_corrupt")
                query.update(**{field: original})

        for code in (QualityIssue.Code.MISSING, QualityIssue.Code.CONFLICT):
            issue = QualityIssue.objects.get(code=code)
            QualityIssue.objects.filter(pk=issue.pk).update(message="altered")
            with self.assertRaises(EIAInputError) as error:
                self.load(package)
            self.assertEqual(error.exception.code, "reuse_corrupt")
            QualityIssue.objects.filter(pk=issue.pk).update(message=issue.message)
        self.assertEqual(self.load(package), dict(summary, reused=True))

        demand = SeriesDefinition.objects.create(
            authority=candidate.series.authority,
            family=SeriesDefinition.Family.DEMAND, product="D", units="MW",
        )
        DemandObservation.objects.create(
            series=demand, authority_hour=candidate.authority_hour, source_record=record, source_value_field="Note",
            value_mw=1,
        )
        with self.assertRaisesRegex(EIAInputError, "candidates from another observation family"):
            self.load(package)

    def test_authentic_default_and_explicit_replay_preserve_signed_values_and_ids(self):
        output = StringIO()
        call_command("import_eia_bilateral_interchange_slice", stdout=output)
        summary = json.loads(output.getvalue())
        self.assertEqual(summary["source_record_count"], 1848)
        self.assertEqual(summary["represented_counterparty_hours"], 1848)
        self.assertEqual(summary["bilateral_interchange_candidates"], 1848)
        self.assertEqual(summary["numeric_issue_counts"], {})
        for code in INTERCHANGE_COUNTERPARTIES:
            self.assertEqual(summary["counterparties"][code]["represented_hours"], 168)
            self.assertEqual(summary["counterparties"][code]["absent_utc_hours"], [])
        candidates = BilateralInterchangeObservation.objects.order_by("pk")
        self.assertEqual(candidates.filter(value_mw__lt=0).count(), 583)
        self.assertEqual(candidates.filter(value_mw=0).count(), 200)
        self.assertEqual(candidates.filter(value_mw__gt=0).count(), 1065)
        anchor = candidates.get(series__counterparty_code="MISO", authority_hour__interval_start_utc=START)
        self.assertEqual(anchor.value_mw, -157)
        self.assertEqual(anchor.series.authority.code, "SWPP")
        self.assertEqual(anchor.source_record.raw_payload["UTC Time at End of Hour"], UTC_LABEL)
        self.assertEqual(anchor.source_record.original_locator["parent_record"], "1085892")
        self.assertEqual(Authority.objects.count(), 1)
        self.assertFalse(SelectionDecision.objects.exists())
        before = list(candidates.values_list("pk", "source_record_id"))
        timestamps = ImportRun.objects.values_list("started_at", "finished_at").get()

        directory = settings.BASE_DIR / INTERCHANGE_DIRECTORY
        output = StringIO()
        call_command(
            "import_eia_bilateral_interchange_slice", source=directory / "interchange.csv.gz",
            manifest=directory / "records.json", retrieval=directory / "retrieval.json", stdout=output,
        )
        self.assertEqual(json.loads(output.getvalue()), dict(summary, reused=True))
        self.assertEqual(list(candidates.values_list("pk", "source_record_id")), before)
        self.assertEqual(ImportRun.objects.values_list("started_at", "finished_at").get(), timestamps)
