"""Synthetic and authentic EIA import contracts (ADRs 0026/0027/0039/0042/0045)."""

from contextlib import chdir
import csv
from datetime import UTC, datetime, timedelta
import gzip
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone

from gridforecast.ingestion import eia_import
from gridforecast.ingestion.eia_csv import (
    DEFAULT_DIRECTORY, END, LOCATOR, START, EIAInputError, build_slice,
    interval_start, json_bytes, package_rows, read_package, sha256,
)
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, DemandObservation, FuelGenerationObservation, ImportRun,
    PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition, SourceArtifact, SourceRecord,
    SourceRetrieval, TotalInterchangeObservation,
)
from gridforecast.models.electricity import FUEL_GENERATION_SOURCE_FIELDS
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


HEADER = ["Balancing Authority", "UTC Time at End of Hour", "Demand (MW)", "Demand Forecast (MW)", "Note"]
SOURCE_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2025_Jul_Dec.csv"


def csv_bytes(rows, *, newline="\r\n", bom=False, header=None):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator=newline)
    writer.writerow(HEADER if header is None else header)
    writer.writerows(rows)
    return (b"\xef\xbb\xbf" if bom else b"") + stream.getvalue().encode("utf-8")


class PackageFixtures:
    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory(prefix="gridforecast-eia-test-")
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.package_count = 0

    def make_package(self, rows=None, *, newline="\r\n", bom=False, raw=None, header=None):
        # Every record/receipt here is synthetic, not a downloaded EIA observation.
        self.package_count += 1
        directory = self.workspace / str(self.package_count)
        directory.mkdir()
        parent = directory / "synthetic-parent.csv"
        parent.write_bytes(raw if raw is not None else csv_bytes(
            rows if rows is not None else [["SWPP", "07/07/2025 1:00:00 AM", "100", "110", "synthetic"]],
            newline=newline, bom=bom, header=header,
        ))
        metadata = directory / "synthetic-acquisition.json"
        metadata.write_bytes(json_bytes({
            "url": SOURCE_URL, "retrieved_at_utc": "2026-11-13T12:00:00+00:00",
            "http_status": 200, "bytes": parent.stat().st_size, "sha256": sha256(parent.read_bytes()),
            "headers": {"Content-Type": "text/csv", "X-Not-Public-Evidence": "synthetic only"},
        }))
        output = directory / "bundle"
        build_slice(parent, metadata, sha256(parent.read_bytes()), output)
        return {"directory": output, "parent": parent, "metadata": metadata,
                "source": output / "balance.csv.gz", "manifest": output / "records.json",
                "retrieval": output / "retrieval.json"}

    def read(self, package):
        return read_package(package["source"], package["manifest"], package["retrieval"])

    def load(self, package):
        return eia_import.import_slice(package["source"], package["manifest"], package["retrieval"], base_dir=self.workspace)

    def rewrite_csv(self, package, raw):
        # Synthetic internally hash-consistent corruption: no parent authenticity is claimed.
        stream = io.BytesIO()
        with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0, compresslevel=6) as archive:
            archive.write(raw)
        stored = stream.getvalue()
        package["source"].write_bytes(stored)
        manifest = json.loads(package["manifest"].read_text())
        manifest["extract"] = {"sha256": sha256(stored), "byte_size": len(stored),
                               "uncompressed_sha256": sha256(raw), "uncompressed_byte_size": len(raw)}
        package["manifest"].write_bytes(json_bytes(manifest))


class EIASourceTests(PackageFixtures, SimpleTestCase):
    def test_utc_hour_ending_midnight_year_and_central_fallback(self):
        for label, expected in [
            ("07/07/2025 1:00:00 AM", START),
            ("07/14/2025 12:00:00 AM", END - timedelta(hours=1)),
            ("01/01/2025 12:00:00 AM", datetime(2024, 12, 31, 23, tzinfo=UTC)),
            ("07/07/2025 12:00:00 PM", datetime(2025, 7, 7, 11, tzinfo=UTC)),
        ]:
            with self.subTest(label=label):
                self.assertEqual(interval_start(label), expected)
        from zoneinfo import ZoneInfo
        values = [interval_start(f"11/02/2025 {hour}:00:00 AM") for hour in (7, 8)]
        local = [value.astimezone(ZoneInfo("America/Chicago")) for value in values]
        self.assertEqual([value.hour for value in local], [1, 1])
        self.assertNotEqual(values[0], values[1])
        self.assertNotEqual(local[0].utcoffset(), local[1].utcoffset())

    def test_rejects_invalid_nonhour_or_locale_dependent_labels(self):
        for label in ("bad", None, "07/07/2025 0:00:00 AM", "07/07/2025 13:00:00 PM",
                      "02/30/2025 1:00:00 AM", "07/07/2025 1:01:00 AM", "07/07/2025 1:00:01 AM",
                      "07/07/2025 1:00:00 pm", "2025-07-07T01:00:00Z"):
            with self.subTest(label=label), self.assertRaises(EIAInputError):
                interval_start(label)

    def test_original_bytes_bom_quotes_multiline_and_parent_mapping(self):
        rows = [
            ["MISO", "07/07/2025 1:00:00 AM", "9", "8", "outside reporter"],
            ["SWPP", "07/07/2025 12:00:00 AM", "7", "6", "before start"],
            ["SWPP", "07/07/2025 1:00:00 AM", " +00100.00 ", "110", 'first\r\nsecond, "quoted"'],
            ["SWPP", "07/14/2025 1:00:00 AM", "5", "4", "at exclusive end"],
        ]
        package = self.make_package(rows, bom=True)
        raw = package["parent"].read_bytes()
        expected = raw[:raw.index(b"\n") + 1] + csv_bytes([rows[2]])[len(csv_bytes([])):]
        self.assertEqual(gzip.decompress(package["source"].read_bytes()), expected)
        decoded = self.read(package)
        parsed = list(package_rows(decoded))
        self.assertEqual(len(parsed), 1)
        instant, payload, locator, original = parsed[0]
        self.assertEqual(instant, START)
        self.assertEqual(payload["Demand (MW)"], " +00100.00 ")
        self.assertEqual(payload["Note"], 'first\r\nsecond, "quoted"')
        self.assertEqual(locator, f"{LOCATOR}:parent-record:4")
        self.assertEqual(original["parent_line_start"], "4")
        self.assertEqual(original["parent_line_end"], "5")
        self.assertEqual(original["extract_record"], "2")
        self.assertEqual(decoded.retrieval["http_headers"], {"Content-Type": "text/csv"})

    def test_lf_and_duplicate_target_records_are_preserved(self):
        rows = [["SWPP", "07/07/2025 1:00:00 AM", "100", "110", "a"],
                ["SWPP", "07/07/2025 1:00:00 AM", "101", "110", "b"]]
        package = self.make_package(rows, newline="\n")
        parsed = list(package_rows(self.read(package)))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0][0], parsed[1][0])
        self.assertNotEqual(parsed[0][2], parsed[1][2])
        self.assertEqual(gzip.decompress(package["source"].read_bytes()), package["parent"].read_bytes())

    def test_builder_is_identical_noop_and_does_not_overwrite_conflicting_output(self):
        package = self.make_package()
        before = {path.name: path.read_bytes() for path in package["directory"].iterdir()}
        summary = build_slice(package["parent"], package["metadata"], sha256(package["parent"].read_bytes()), package["directory"])
        self.assertEqual(summary["source_records"], 1)
        self.assertEqual(before, {path.name: path.read_bytes() for path in package["directory"].iterdir()})
        package["manifest"].write_bytes(b"synthetic conflicting bytes")
        with self.assertRaises(EIAInputError) as error:
            build_slice(package["parent"], package["metadata"], sha256(package["parent"].read_bytes()), package["directory"])
        self.assertEqual(error.exception.code, "output_conflict")
        self.assertEqual(package["manifest"].read_bytes(), b"synthetic conflicting bytes")
        self.assertEqual(package["source"].read_bytes(), before["balance.csv.gz"])

    def test_builder_completes_only_matching_partial_outputs(self):
        package = self.make_package()
        original = package["manifest"].read_bytes()
        package["manifest"].unlink()  # Only this test's generated temporary file.
        build_slice(package["parent"], package["metadata"], sha256(package["parent"].read_bytes()), package["directory"])
        self.assertEqual(package["manifest"].read_bytes(), original)

    def test_wrong_expected_hash_and_metadata_mismatch_fail_without_output(self):
        package = self.make_package()
        output = self.workspace / "never-written"
        with self.assertRaises(EIAInputError) as error:
            build_slice(package["parent"], package["metadata"], "0" * 64, output)
        self.assertEqual(error.exception.code, "parent_hash")
        self.assertFalse(output.exists())
        metadata = json.loads(package["metadata"].read_text())
        metadata["bytes"] += 1
        package["metadata"].write_bytes(json_bytes(metadata))
        with self.assertRaises(EIAInputError):
            build_slice(package["parent"], package["metadata"], sha256(package["parent"].read_bytes()), output)
        self.assertFalse(output.exists())

    def test_rejects_blank_malformed_width_header_encoding_and_swpp_time(self):
        bad = [b"", csv_bytes([], header=HEADER + [HEADER[0]]), csv_bytes([], header=HEADER[:-2]),
               csv_bytes([["SWPP", "bad", "100", "110", "x"]]),
               csv_bytes([["SWPP", "07/07/2025 1:00:00 AM", "100"]]),
               csv_bytes([]) + b"\r\n", csv_bytes([]) + b'"unterminated',
               csv_bytes([]) + b"\xff\n", csv_bytes([]).replace(b"\r\n", b"\r")]
        for raw in bad:
            with self.subTest(raw=raw[:45]), self.assertRaises(EIAInputError):
                self.make_package(raw=raw)

    def test_sidecar_acquisition_and_mapping_validation(self):
        package = self.make_package()
        original = package["retrieval"].read_bytes()
        for field, value in [("source_url", "https://example.org/not-eia"),
                             ("source_url", SOURCE_URL + "?key=synthetic"),
                             ("retrieved_at_utc", "2026-11-13T12:00:00"),
                             ("http_status", True), ("http_headers", {"X-Private": "synthetic"})]:
            metadata = json.loads(original)
            metadata[field] = value
            package["retrieval"].write_bytes(json_bytes(metadata))
            with self.subTest(field=field, value=value), self.assertRaises(EIAInputError):
                self.read(package)
        package["retrieval"].write_bytes(original)
        manifest = json.loads(package["manifest"].read_text())
        manifest["records"][0]["extract_record"] = True
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaises(EIAInputError):
            self.read(package)

    def test_changed_stored_and_uncompressed_hashes_or_corrupt_gzip_are_rejected(self):
        package = self.make_package()
        stored = package["source"].read_bytes()
        manifest = json.loads(package["manifest"].read_text())
        package["source"].write_bytes(stored + b"changed")
        with self.assertRaises(EIAInputError) as error:
            self.read(package)
        self.assertEqual(error.exception.code, "extract_hash")
        package["source"].write_bytes(stored)
        manifest["extract"]["uncompressed_sha256"] = "0" * 64
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaises(EIAInputError):
            self.read(package)
        broken = b"not gzip"
        package["source"].write_bytes(broken)
        manifest["extract"].update(sha256=sha256(broken), byte_size=len(broken))
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaises(EIAInputError) as error:
            self.read(package)
        self.assertEqual(error.exception.code, "gzip_invalid")

    def test_json_duplicate_keys_and_nonfinite_values_are_rejected(self):
        package = self.make_package()
        for raw in (b'{"schema_version":1,"schema_version":2}', b'{"x":NaN}', b"[]", b"{broken"):
            package["manifest"].write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(EIAInputError):
                self.read(package)

    def test_build_management_command_is_a_thin_offline_wrapper(self):
        package = self.make_package()
        output = io.StringIO()
        call_command("build_eia_slice", "--parent-csv", str(package["parent"]),
                     "--retrieval-metadata", str(package["metadata"]),
                     "--expected-parent-sha256", sha256(package["parent"].read_bytes()),
                     "--output-dir", str(package["directory"]), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["source_records"], 1)
        with self.assertRaises(CommandError):
            call_command("build_eia_slice", "--parent-csv", str(package["parent"]),
                         "--retrieval-metadata", str(package["metadata"]), "--expected-parent-sha256", "0" * 64,
                         "--output-dir", str(package["directory"]), stdout=io.StringIO())


class EIAImportTests(PackageFixtures, TransactionTestCase):
    """Real transaction boundaries: do not use TestCase's enclosing atomic block."""

    def test_first_load_and_verified_identical_rerun_preserve_identity_summary_and_times(self):
        package = self.make_package()
        first = self.load(package)
        run = ImportRun.objects.get()
        before = (run.started_at, run.finished_at, run.validation_summary, run.record_count)
        second = self.load(package)
        run.refresh_from_db()
        self.assertEqual((run.started_at, run.finished_at, run.validation_summary, run.record_count), before)
        self.assertEqual(second, dict(first, reused=True))
        self.assertEqual((SourceArtifact.objects.count(), SourceRetrieval.objects.count(), ImportRun.objects.count()), (2, 1, 1))
        self.assertEqual((AuthorityHour.objects.count(), SourceRecord.objects.count(), DemandObservation.objects.count(),
                          PublishedForecastObservation.objects.count(), SelectionDecision.objects.count()), (168, 1, 1, 1, 0))
        self.assertEqual(first["represented_hours"], 1)
        self.assertEqual(len(first["absent_utc_hours"]), 167)
        self.assertEqual(SourceRetrieval.objects.get().artifact.sha256, sha256(package["parent"].read_bytes()))
        self.assertEqual(run.artifact.sha256, sha256(package["source"].read_bytes()))

    def test_acquisition_only_change_adds_receipt_not_logical_import_or_candidates(self):
        package = self.make_package()
        first = self.load(package)
        acquisition = json.loads(package["retrieval"].read_text())
        acquisition["retrieved_at_utc"] = "2026-11-14T12:00:00+00:00"
        acquisition["source_url"] = SOURCE_URL.replace("www.eia.gov", "eia.gov")
        package["retrieval"].write_bytes(json_bytes(acquisition))
        second = self.load(package)
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertEqual(SourceRetrieval.objects.count(), 2)
        self.assertEqual((SourceRecord.objects.count(), DemandObservation.objects.count()), (1, 1))
        self.assertTrue(second["reused"])

    def test_same_acquisition_identity_with_changed_evidence_is_not_overwritten(self):
        package = self.make_package()
        self.load(package)
        acquisition = json.loads(package["retrieval"].read_text())
        acquisition["http_headers"]["ETag"] = "synthetic new evidence"
        package["retrieval"].write_bytes(json_bytes(acquisition))
        original = SourceRetrieval.objects.get().evidence
        with self.assertRaises(EIAInputError) as error:
            self.load(package)
        self.assertEqual(error.exception.code, "provenance_conflict")
        self.assertEqual(SourceRetrieval.objects.get().evidence, original)

    def test_missing_fractional_invalid_zero_and_negative_values_keep_gaps_and_raw_records(self):
        values = ["", "12.25", "-3", "0", "NaN", str(2**63)]
        rows = [["SWPP", f"07/07/2025 {hour}:00:00 AM", value, "110", "synthetic"]
                for hour, value in enumerate(values, start=1)]
        summary = self.load(self.make_package(rows))
        self.assertEqual((summary["expected_hours"], summary["source_record_count"], summary["represented_hours"]), (168, 6, 6))
        self.assertEqual((summary["demand_candidates"], summary["forecast_candidates"]), (2, 6))
        self.assertEqual(summary["numeric_issue_counts"], {"missing": 1, "unsupported_precision": 1, "invalid_numeric": 2})
        self.assertEqual(set(DemandObservation.objects.values_list("value_mw", flat=True)), {-3, 0})
        self.assertEqual(QualityIssue.objects.count(), 4)
        self.assertEqual(SourceRecord.objects.count(), 6)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_duplicate_target_keys_and_changed_sources_preserve_conflicts_without_selection(self):
        rows = [["SWPP", "07/07/2025 1:00:00 AM", value, "110", "synthetic"] for value in ("100", "101")]
        summary = self.load(self.make_package(rows))
        self.assertEqual(summary["conflicting_key_count"], 1)
        self.assertEqual((summary["source_record_count"], summary["represented_hours"], summary["demand_candidates"]), (2, 1, 2))
        self.assertEqual(QualityIssue.objects.get().code, "conflict")
        self.assertEqual(AuthorityHour.objects.count(), 168)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_empty_source_scope_creates_only_expected_spine_and_explicit_gaps(self):
        summary = self.load(self.make_package([]))
        self.assertEqual(summary["source_record_count"], 0)
        self.assertEqual(len(summary["absent_utc_hours"]), 168)
        self.assertEqual((SourceRecord.objects.count(), DemandObservation.objects.count(), QualityIssue.objects.count()), (0, 0, 0))

    def test_identical_reuse_preserves_explicit_review_and_later_quality_history(self):
        package = self.make_package()
        self.load(package)
        candidate = DemandObservation.objects.get()
        series, hour = candidate.series, candidate.authority_hour
        decision = record_decision(series=series, authority_hour=hour, outcome="selected", candidate=candidate,
                                   reviewed_evidence=evidence_snapshot(series=series, authority_hour=hour),
                                   reason="Synthetic explicit review", reviewer="Synthetic reviewer")
        self.load(package)
        self.assertEqual(current_selection(series=series, authority_hour=hour)[0].pk, candidate.pk)
        issue = QualityIssue(series=series, authority_hour=hour, source_record=candidate.source_record,
                             code="anomaly", message="Synthetic later review", created_at=timezone.now())
        issue.full_clean()
        issue.save()
        self.load(package)
        self.assertEqual((SelectionDecision.objects.count(), QualityIssue.objects.count()), (1, 1))
        self.assertEqual(current_selection(series=series, authority_hour=hour), (None, "stale_evidence"))
        decision.refresh_from_db()
        self.assertEqual(decision.outcome, "selected")

    def test_changed_parser_identity_retains_new_candidates_and_makes_old_review_stale(self):
        package = self.make_package()
        self.load(package)
        candidate = DemandObservation.objects.get()
        series, hour = candidate.series, candidate.authority_hour
        record_decision(series=series, authority_hour=hour, outcome="selected", candidate=candidate,
                        reviewed_evidence=evidence_snapshot(series=series, authority_hour=hour),
                        reason="Synthetic review", reviewer="Synthetic reviewer")
        with patch.object(eia_import, "PARSER_VERSION", "2"):
            self.load(package)
        self.assertEqual((ImportRun.objects.count(), SourceRecord.objects.count(), DemandObservation.objects.count()), (2, 2, 2))
        self.assertEqual(current_selection(series=series, authority_hour=hour), (None, "stale_evidence"))
        self.assertEqual(SelectionDecision.objects.count(), 1)

    def test_midload_failure_rolls_back_new_data_but_retains_failure_and_unrelated_data(self):
        package = self.make_package()
        unrelated = Authority.objects.create(code="MISO", name="Synthetic existing MISO", operating_clock="UTC-05:00")
        original = eia_import.register_candidate
        calls = 0

        def fail_after_registration(**kwargs):
            nonlocal calls
            result = original(**kwargs)
            calls += 1
            if calls == 2:
                raise RuntimeError("synthetic-private-path-do-not-persist")
            return result

        with patch.object(eia_import, "register_candidate", side_effect=fail_after_registration):
            with self.assertRaises(EIAInputError):
                self.load(package)
        run = ImportRun.objects.get()
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.validation_summary["source_records_committed"], 0)
        self.assertNotIn("private", json.dumps(run.validation_summary))
        self.assertEqual((SourceArtifact.objects.count(), SourceRetrieval.objects.count()), (2, 1))
        for model in (AuthorityHour, SeriesDefinition, SourceRecord, DemandObservation, PublishedForecastObservation, QualityIssue):
            self.assertEqual(model.objects.count(), 0)
        self.assertEqual(Authority.objects.get().pk, unrelated.pk)
        with self.assertRaises(EIAInputError) as error:
            self.load(package)
        self.assertEqual(error.exception.code, "import_not_reusable")
        self.assertEqual(ImportRun.objects.count(), 1)

    def test_simulated_interruption_can_leave_pending_and_does_not_trigger_recovery(self):
        package = self.make_package()
        with patch.object(eia_import, "_load_or_verify", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.load(package)
        self.assertEqual(ImportRun.objects.get().status, "pending")
        self.assertEqual(SourceRecord.objects.count(), 0)
        with self.assertRaises(EIAInputError) as error:
            self.load(package)
        self.assertEqual(error.exception.code, "import_not_reusable")

    def test_failure_status_write_unavailable_leaves_pending_and_explicit_error(self):
        package = self.make_package()
        original = eia_import._save

        def reject_failed_status(instance):
            if isinstance(instance, ImportRun) and instance.status == "failed":
                raise RuntimeError("synthetic write failure")
            return original(instance)

        with patch.object(eia_import, "_load_or_verify", side_effect=RuntimeError("synthetic load failure")):
            with patch.object(eia_import, "_save", side_effect=reject_failed_status):
                with self.assertRaises(EIAInputError) as error:
                    self.load(package)
        self.assertEqual(error.exception.code, "failure_recording_unavailable")
        self.assertEqual(ImportRun.objects.get().status, "pending")

    def test_hash_failure_is_before_any_database_write(self):
        package = self.make_package()
        package["source"].write_bytes(b"corrupt")
        with self.assertRaises(EIAInputError):
            self.load(package)
        self.assertEqual((SourceArtifact.objects.count(), ImportRun.objects.count(), Authority.objects.count()), (0, 0, 0))

    def test_structurally_bad_or_out_of_scope_rows_retain_failed_run_with_locator(self):
        for label in ("bad", "07/14/2025 1:00:00 AM"):
            package = self.make_package([["SWPP", "07/07/2025 1:00:00 AM", "100", "110", label]])
            self.rewrite_csv(package, csv_bytes([["SWPP", label, "100", "110", label]]))
            with self.subTest(label=label), self.assertRaises(EIAInputError):
                self.load(package)
        self.assertEqual(ImportRun.objects.filter(status="failed").count(), 2)
        self.assertTrue(all(run.validation_summary["error_locator"].startswith(LOCATOR) for run in ImportRun.objects.all()))
        self.assertEqual((SourceRecord.objects.count(), AuthorityHour.objects.count()), (0, 0))

    def test_record_map_header_and_span_errors_rollback_instead_of_skip(self):
        for kind in ("extra_mapping", "span", "header"):
            package = self.make_package([["SWPP", "07/07/2025 1:00:00 AM", "100", "110", kind]])
            manifest = json.loads(package["manifest"].read_text())
            if kind == "extra_mapping":
                manifest["records"].append(dict(extract_record=3, parent_record=3, parent_line_start=3, parent_line_end=3))
            elif kind == "span":
                manifest["records"][0]["parent_line_end"] += 1
            else:
                manifest["csv"]["header"][-1] = "Different optional header"
            package["manifest"].write_bytes(json_bytes(manifest))
            with self.subTest(kind=kind), self.assertRaises(EIAInputError):
                self.load(package)
        self.assertEqual(ImportRun.objects.filter(status="failed").count(), 3)
        self.assertEqual(SourceRecord.objects.count(), 0)

    def test_successful_state_corruption_is_detected_without_repair(self):
        for index, kind in enumerate(("value", "raw", "locator", "extra_record", "extra_candidate", "summary", "missing_candidate")):
            package = self.make_package([["SWPP", "07/07/2025 1:00:00 AM", str(100 + index), "110", kind]])
            summary = self.load(package)
            run = ImportRun.objects.get(pk=summary["run_id"])
            record = SourceRecord.objects.get(import_run=run)
            candidate = DemandObservation.objects.get(source_record=record)
            if kind == "value":
                DemandObservation.objects.filter(pk=candidate.pk).update(value_mw=999)
            elif kind == "raw":
                SourceRecord.objects.filter(pk=record.pk).update(raw_payload={**record.raw_payload, "Note": "changed"})
            elif kind == "locator":
                SourceRecord.objects.filter(pk=record.pk).update(original_locator={"changed": "evidence"})
            elif kind == "extra_record":
                SourceRecord.objects.create(import_run=run, locator="synthetic extra", raw_payload={}, original_locator={})
            elif kind == "extra_candidate":
                DemandObservation.objects.create(series=candidate.series, source_record=record,
                    authority_hour=AuthorityHour.objects.get(authority=candidate.series.authority, interval_start_utc=START + timedelta(hours=1)),
                    source_value_field="Demand (MW)", value_mw=candidate.value_mw)
            elif kind == "summary":
                ImportRun.objects.filter(pk=run.pk).update(record_count=99)
            else:
                candidate.delete()  # Deliberate corruption of isolated synthetic test data.
            with self.subTest(kind=kind), self.assertRaises(EIAInputError):
                self.load(package)
            run.refresh_from_db()
            self.assertEqual(run.status, "succeeded")  # No silent repair/status rewriting.

    def test_missing_numeric_issue_is_detected_on_reuse(self):
        package = self.make_package([["SWPP", "07/07/2025 1:00:00 AM", "", "110", "synthetic"]])
        self.load(package)
        QualityIssue.objects.all().delete()  # Isolated deliberate corruption, not supported ingestion.
        with self.assertRaises(EIAInputError):
            self.load(package)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_incompatible_existing_series_is_not_rewritten(self):
        package = self.make_package()
        authority = Authority.objects.create(code="SWPP", name="Existing display name", operating_clock="America/Chicago")
        series = SeriesDefinition.objects.create(authority=authority, family="demand", product="D", units="MW", description="Different retained definition")
        with self.assertRaises(EIAInputError):
            self.load(package)
        series.refresh_from_db()
        self.assertEqual(series.description, "Different retained definition")
        self.assertEqual(Authority.objects.get().name, "Existing display name")
        self.assertEqual(ImportRun.objects.get().status, "failed")
        self.assertEqual(AuthorityHour.objects.count(), 0)

    def test_enclosing_transaction_is_refused_before_status_can_be_erased(self):
        package = self.make_package()
        with transaction.atomic(), self.assertRaises(EIAInputError) as error:
            self.load(package)
        self.assertEqual(error.exception.code, "outer_transaction")
        self.assertEqual(ImportRun.objects.count(), 0)

    def test_authentic_default_bundle_anchor_and_explicit_path_reuse_from_other_directory(self):
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        output = io.StringIO()
        with chdir(self.workspace):
            call_command("import_eia_slice", stdout=output)
        summary = json.loads(output.getvalue())
        self.assertEqual((summary["expected_hours"], summary["source_record_count"], summary["represented_hours"]), (168, 168, 168))
        self.assertEqual((summary["demand_candidates"], summary["forecast_candidates"], summary["numeric_issue_counts"]), (168, 168, {}))
        record = SourceRecord.objects.get(locator=f"{LOCATOR}:parent-record:216567")
        demand = DemandObservation.objects.get(source_record=record)
        forecast = PublishedForecastObservation.objects.get(source_record=record)
        self.assertEqual((demand.value_mw, forecast.value_mw, demand.authority_hour.interval_start_utc), (43926, 46798, START))
        self.assertEqual(record.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.count(), 0)
        output = io.StringIO()
        call_command("import_eia_slice", "--source", str(directory / "balance.csv.gz"),
                     "--manifest", str(directory / "records.json"), "--retrieval", str(directory / "retrieval.json"), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["run_id"], summary["run_id"])
        self.assertTrue(json.loads(output.getvalue())["reused"])
        self.assertEqual(SourceRecord.objects.count(), 168)

    def test_import_command_reports_validation_failure_without_trace_or_database_write(self):
        with self.assertRaises(CommandError) as error:
            call_command("import_eia_slice", "--source", str(self.workspace / "absent.gz"), stdout=io.StringIO())
        self.assertIn("input_unreadable", str(error.exception))
        self.assertEqual(ImportRun.objects.count(), 0)


class GenerationImportTests(PackageFixtures, TransactionTestCase):
    def make_generation_package(self, observations):
        rows = [
            ["SWPP", ending, "100", "110", "synthetic", token, "999"]
            for ending, token in observations
        ]
        return self.make_package(
            rows, header=HEADER + ["Net Generation (MW)", "Net Generation (MW) (Adjusted)"],
        )

    def load_generation(self, package):
        return eia_import.import_generation_slice(
            package["source"], package["manifest"], package["retrieval"], base_dir=self.workspace,
        )

    def test_bounded_generation_retains_numeric_issues_conflicts_and_absent_hours(self):
        values = ["", "12.25", "-3", "0", "NaN", str(2**63)]
        observations = [(f"07/07/2025 {hour}:00:00 AM", value) for hour, value in enumerate(values, start=1)]
        observations.append(("07/07/2025 3:00:00 AM", "1"))
        package = self.make_generation_package(observations)
        first = self.load_generation(package)
        self.assertEqual((first["expected_hours"], first["represented_hours"], first["source_record_count"]), (168, 6, 7))
        self.assertEqual(len(first["absent_utc_hours"]), 162)
        self.assertEqual((first["aggregate_generation_candidates"], first["conflicting_key_count"]), (3, 1))
        self.assertEqual(first["numeric_issue_counts"], {"missing": 1, "unsupported_precision": 1, "invalid_numeric": 2})
        self.assertEqual(
            list(AggregateGenerationObservation.objects.order_by("pk").values_list("value_mw", flat=True)),
            [-3, 0, 1],
        )
        self.assertEqual(
            list(QualityIssue.objects.order_by("pk").values_list("code", flat=True)),
            ["missing", "unsupported_precision", "invalid_numeric", "invalid_numeric", "conflict"],
        )
        self.assertEqual(
            [payload["Net Generation (MW)"] for payload in SourceRecord.objects.order_by("pk").values_list("raw_payload", flat=True)],
            [token for _, token in observations],
        )
        self.assertEqual(self.load_generation(package), dict(first, reused=True))
        self.assertEqual((QualityIssue.objects.count(), SourceRecord.objects.count(), SelectionDecision.objects.count()), (5, 7, 0))

    def test_command_requires_reported_header_before_writes(self):
        header = HEADER + ["Net Generation (MW) (Adjusted)"]
        package = self.make_package([["SWPP", "07/07/2025 1:00:00 AM", "100", "110", "synthetic", "999"]], header=header)
        with self.assertRaisesRegex(CommandError, "csv_header"):
            call_command(
                "import_eia_generation_slice", source=str(package["source"]), manifest=str(package["manifest"]),
                retrieval=str(package["retrieval"]), stdout=io.StringIO(),
            )
        self.assertFalse(SourceArtifact.objects.exists())
        self.assertFalse(ImportRun.objects.exists())
        self.assertFalse(AuthorityHour.objects.exists())

    def test_generation_load_failure_rolls_back_and_preserves_demand_forecast_run(self):
        package = self.make_generation_package([("07/07/2025 1:00:00 AM", "55")])
        demand_forecast = self.load(package)
        register = eia_import.register_candidate

        def fail_after_registration(**kwargs):
            register(**kwargs)
            raise RuntimeError("Synthetic load failure")

        with patch.object(eia_import, "register_candidate", side_effect=fail_after_registration):
            with self.assertRaises(EIAInputError) as error:
                self.load_generation(package)
        self.assertEqual(error.exception.code, "load_error")
        failed = ImportRun.objects.get(parser_name="eia930-balance-ng-slice")
        self.assertEqual((failed.status, failed.record_count), ("failed", 0))
        self.assertFalse(SourceRecord.objects.filter(import_run=failed).exists())
        self.assertFalse(SeriesDefinition.objects.filter(product="NG").exists())
        self.assertFalse(AggregateGenerationObservation.objects.exists())
        self.assertEqual(AuthorityHour.objects.count(), 168)
        self.assertEqual(self.load(package), dict(demand_forecast, reused=True))
        with self.assertRaises(EIAInputError) as error:
            self.load_generation(package)
        self.assertEqual(error.exception.code, "import_not_reusable")
        self.assertEqual(ImportRun.objects.count(), 2)

    def test_interrupted_generation_load_stays_pending(self):
        package = self.make_generation_package([("07/07/2025 1:00:00 AM", "55")])
        with patch.object(eia_import, "_load_or_verify", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.load_generation(package)
        self.assertEqual(ImportRun.objects.get().status, "pending")
        with self.assertRaises(EIAInputError) as error:
            self.load_generation(package)
        self.assertEqual(error.exception.code, "import_not_reusable")
        self.assertFalse(SourceRecord.objects.exists())

    def test_generation_reuse_stops_on_corrupt_candidate_or_rejection(self):
        package = self.make_generation_package([
            ("07/07/2025 1:00:00 AM", "55"), ("07/07/2025 2:00:00 AM", ""),
        ])
        self.load_generation(package)
        AggregateGenerationObservation.objects.update(value_mw=56)
        with self.assertRaises(EIAInputError) as error:
            self.load_generation(package)
        self.assertEqual(error.exception.code, "reuse_corrupt")
        self.assertEqual(AggregateGenerationObservation.objects.get().value_mw, 56)
        AggregateGenerationObservation.objects.update(value_mw=55)
        QualityIssue.objects.update(message="Synthetic contradictory issue evidence")
        with self.assertRaises(EIAInputError) as error:
            self.load_generation(package)
        self.assertEqual(error.exception.code, "reuse_corrupt")
        self.assertEqual(QualityIssue.objects.get().message, "Synthetic contradictory issue evidence")
        self.assertEqual(ImportRun.objects.get().status, "succeeded")

    def test_authentic_generation_and_demand_forecast_runs_share_artifacts_and_hours(self):
        def command_summary(command, **options):
            output = io.StringIO()
            call_command(command, stdout=output, **options)
            return json.loads(output.getvalue())

        demand_forecast = command_summary("import_eia_slice")
        run_snapshot = ImportRun.objects.values().get(pk=demand_forecast["run_id"])
        hour_ids = list(AuthorityHour.objects.order_by("pk").values_list("pk", flat=True))
        with chdir(self.workspace):
            generation = command_summary("import_eia_generation_slice")
        self.assertNotEqual(generation["run_id"], demand_forecast["run_id"])
        self.assertEqual(generation["extract_artifact_id"], demand_forecast["extract_artifact_id"])
        self.assertEqual(generation["parent_artifact_id"], demand_forecast["parent_artifact_id"])
        self.assertEqual(
            (generation["expected_hours"], generation["represented_hours"], generation["source_record_count"],
             generation["aggregate_generation_candidates"], generation["absent_utc_hours"], generation["numeric_issue_counts"]),
            (168, 168, 168, 168, [], {}),
        )
        run = ImportRun.objects.get(pk=generation["run_id"])
        snapshot = ImportRun.objects.values().get(pk=run.pk)
        self.assertEqual((run.parser_name, run.parser_version), ("eia930-balance-ng-slice", "1"))
        self.assertEqual(
            (run.configuration["product"], run.configuration["source_value_field"], run.configuration["numeric_contract"]),
            ("NG", "Net Generation (MW)", "whole-mw-adr0038-v1"),
        )
        anchors = SourceRecord.objects.filter(locator=f"{LOCATOR}:parent-record:216567")
        generation_record = anchors.get(import_run=run)
        demand_record = anchors.get(import_run_id=demand_forecast["run_id"])
        candidate = AggregateGenerationObservation.objects.get(source_record=generation_record)
        demand = DemandObservation.objects.get(source_record=demand_record)
        self.assertEqual(generation_record.original_locator, demand_record.original_locator)
        self.assertEqual(generation_record.raw_payload, demand_record.raw_payload)
        self.assertEqual(candidate.authority_hour_id, demand.authority_hour_id)
        self.assertEqual((candidate.value_mw, candidate.authority_hour.interval_start_utc), (43941, START))
        self.assertEqual(generation_record.raw_payload["Net Generation (MW)"], "43941")
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        self.assertEqual(command_summary(
            "import_eia_generation_slice", source=str(directory / "balance.csv.gz"),
            manifest=str(directory / "records.json"), retrieval=str(directory / "retrieval.json"),
        ), dict(generation, reused=True))
        self.assertEqual(command_summary("import_eia_slice"), dict(demand_forecast, reused=True))
        self.assertEqual(ImportRun.objects.values().get(pk=run.pk), snapshot)
        self.assertEqual(ImportRun.objects.values().get(pk=demand_forecast["run_id"]), run_snapshot)
        self.assertEqual(list(AuthorityHour.objects.order_by("pk").values_list("pk", flat=True)), hour_ids)
        self.assertEqual(
            (SourceArtifact.objects.count(), SourceRetrieval.objects.count(), ImportRun.objects.count(),
             SourceRecord.objects.count(), AggregateGenerationObservation.objects.count(),
             DemandObservation.objects.count(), PublishedForecastObservation.objects.count(), SelectionDecision.objects.count()),
            (2, 1, 2, 336, 168, 168, 168, 0),
        )


class FuelGenerationImportTests(PackageFixtures, TransactionTestCase):
    reported_fields = {product: field for product, (field, _) in FUEL_GENERATION_SOURCE_FIELDS.items()}

    def make_fuel_package(self, observations):
        rows = [
            ["SWPP", ending, "100", "110", "synthetic", *(tokens.get(product, "") for product in self.reported_fields)]
            for ending, tokens in observations
        ]
        return self.make_package(rows, header=HEADER + list(self.reported_fields.values()))

    def load_fuel(self, package):
        output = io.StringIO()
        call_command(
            "import_eia_fuel_generation_slice", source=str(package["source"]), manifest=str(package["manifest"]),
            retrieval=str(package["retrieval"]), stdout=output,
        )
        return json.loads(output.getvalue())

    def test_requires_all_reported_headers_in_both_manifest_and_extract_before_writes(self):
        fields = list(self.reported_fields.values())
        package = self.make_package(
            [["SWPP", "07/07/2025 1:00:00 AM", "100", "110", "synthetic", *(["0"] * len(fields))]],
            header=HEADER + fields[:-1] + [f"{fields[-1]} (Adjusted)"],
        )
        with self.assertRaisesMessage(CommandError, f"csv_header: CSV requires reported fuel columns: {fields[-1]}"):
            self.load_fuel(package)
        manifest = json.loads(package["manifest"].read_bytes())
        manifest["csv"]["header"][-1] = fields[-1]
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaisesRegex(CommandError, "csv_header: Extract header disagrees"):
            self.load_fuel(package)
        self.assertFalse(SourceArtifact.objects.exists())
        self.assertFalse(ImportRun.objects.exists())
        self.assertFalse(AuthorityHour.objects.exists())

    def test_product_counts_revisions_and_numeric_evidence_keep_hour_counts_separate(self):
        ending = "07/07/2025 1:00:00 AM"
        observations = [
            (ending, {"FUEL_NG": "17", "FUEL_WND": "-0.00", "FUEL_BAT": "-3"}),
            (ending, {"FUEL_NG": "17", "FUEL_WND": "0"}),
            (ending, {"FUEL_NG": "18", "FUEL_WND": "0"}),
            ("07/07/2025 2:00:00 AM", {"FUEL_NG": "-2.5", "FUEL_WND": "broken", "FUEL_BAT": str(2**63)}),
        ]
        package = self.make_fuel_package(observations)
        summary = self.load_fuel(package)
        self.assertEqual((summary["expected_hours"], summary["represented_hours"], summary["source_record_count"]),
                         (168, 2, 4))
        self.assertEqual(len(summary["absent_utc_hours"]), 166)
        self.assertEqual(summary["absent_utc_hours"][0], "2025-07-07T02:00:00Z")
        self.assertEqual(summary["fuel_generation_candidates"], 7)
        self.assertEqual(summary["fuel_candidates_by_product"], dict.fromkeys(self.reported_fields, 0) | {
            "FUEL_NG": 3, "FUEL_WND": 3, "FUEL_BAT": 1,
        })
        self.assertEqual(summary["fuel_blank_counts_by_product"], dict.fromkeys(self.reported_fields, 4) | {
            "FUEL_NG": 0, "FUEL_WND": 0, "FUEL_BAT": 2,
        })
        self.assertEqual(summary["numeric_issue_counts"], {"missing": 54, "unsupported_precision": 1, "invalid_numeric": 2})
        self.assertEqual(summary["conflicting_key_count"], 1)
        gas = FuelGenerationObservation.objects.filter(series__product="FUEL_NG").order_by("pk")
        self.assertEqual(list(gas.values_list("value_mw", flat=True)), [17, 17, 18])
        self.assertEqual(gas.values("source_record_id").distinct().count(), 3)
        self.assertEqual(gas.values("authority_hour_id").distinct().count(), 1)
        self.assertEqual(FuelGenerationObservation.objects.get(series__product="FUEL_BAT").value_mw, -3)
        self.assertEqual(FuelGenerationObservation.objects.filter(series__product="FUEL_WND", value_mw=0).count(), 3)
        self.assertEqual(QualityIssue.objects.get(code="conflict").source_record_id, gas.last().source_record_id)
        for code, product, token in (
            ("unsupported_precision", "FUEL_NG", "-2.5"),
            ("invalid_numeric", "FUEL_WND", "broken"),
            ("invalid_numeric", "FUEL_BAT", str(2**63)),
        ):
            issue = QualityIssue.objects.get(code=code, series__product=product)
            self.assertEqual(issue.source_record.raw_payload[self.reported_fields[product]], token)
        self.assertEqual(self.load_fuel(package), dict(summary, reused=True))
        self.assertEqual(QualityIssue.objects.count(), 58)
        self.assertFalse(SelectionDecision.objects.exists())

    def test_rollback_and_pending_runs_stop_without_disturbing_existing_imports(self):
        package = self.make_fuel_package([("07/07/2025 1:00:00 AM", {"FUEL_NG": "55"})])
        prior = self.load(package)
        prior_run = ImportRun.objects.values().get(pk=prior["run_id"])
        register = eia_import.register_candidate

        def fail_after_fuel_registration(**kwargs):
            register(**kwargs)
            if kwargs["series"].product == "FUEL_NG":
                raise RuntimeError("Synthetic failure after a candidate and a blank issue")

        with patch.object(eia_import, "register_candidate", side_effect=fail_after_fuel_registration):
            with self.assertRaisesRegex(CommandError, "load_error"):
                self.load_fuel(package)
        failed = ImportRun.objects.get(parser_name=eia_import.FUEL_PARSER_NAME)
        self.assertEqual((failed.status, failed.record_count), ("failed", 0))
        self.assertFalse(SourceRecord.objects.filter(import_run=failed).exists())
        self.assertFalse(FuelGenerationObservation.objects.exists())
        self.assertFalse(QualityIssue.objects.exists())
        self.assertFalse(SeriesDefinition.objects.filter(family="fuel_generation").exists())
        self.assertEqual(AuthorityHour.objects.count(), 168)
        self.assertEqual(self.load(package), dict(prior, reused=True))
        self.assertEqual(ImportRun.objects.values().get(pk=prior["run_id"]), prior_run)
        with self.assertRaisesRegex(CommandError, "import_not_reusable"):
            self.load_fuel(package)

        other = self.make_fuel_package([("07/07/2025 1:00:00 AM", {"FUEL_NG": "56"})])
        with patch.object(eia_import, "_load_or_verify", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.load_fuel(other)
        with self.assertRaisesRegex(CommandError, "import_not_reusable"):
            self.load_fuel(other)
        self.assertEqual(ImportRun.objects.filter(parser_name=eia_import.FUEL_PARSER_NAME, status="pending").count(), 1)

    def test_replay_rejects_changed_or_extra_evidence_even_when_totals_match(self):
        package = self.make_fuel_package([
            ("07/07/2025 1:00:00 AM", {"FUEL_NG": "55", "FUEL_WND": "56"}),
        ])
        demand_summary = self.load(package)
        summary = self.load_fuel(package)
        run = ImportRun.objects.get(pk=summary["run_id"])
        record = SourceRecord.objects.get(import_run=run)
        original_locator = record.original_locator
        record_rows = SourceRecord.objects.filter(pk=record.pk)
        record_rows.update(original_locator=dict(original_locator, parent_record="3"))
        with self.assertRaisesRegex(CommandError, "reuse_corrupt: Retained raw record or locator"):
            self.load_fuel(package)
        record_rows.update(original_locator=original_locator)

        fuel = FuelGenerationObservation.objects.filter(source_record=record)
        gas = fuel.filter(series__product="FUEL_NG")
        wind = fuel.filter(series__product="FUEL_WND")
        gas.update(value_mw=56)
        wind.update(value_mw=55)
        with self.assertRaisesRegex(CommandError, "reuse_corrupt: Retained numeric candidate"):
            self.load_fuel(package)
        gas.update(value_mw=55)
        wind.update(value_mw=56)

        blank = QualityIssue.objects.filter(series__product="FUEL_WNB")
        original_message = blank.get().message
        blank.update(message="Synthetic contradictory issue")
        with self.assertRaisesRegex(CommandError, "reuse_corrupt: Expected numeric-rejection evidence"):
            self.load_fuel(package)
        blank.update(message=original_message)
        extra = FuelGenerationObservation.objects.create(
            series=gas.get().series, source_record=record, source_value_field=self.reported_fields["FUEL_NG"],
            authority_hour=AuthorityHour.objects.get(interval_start_utc=START + timedelta(hours=1)), value_mw=55,
        )
        with self.assertRaisesRegex(CommandError, "reuse_corrupt: Logical import has extra or missing typed candidates"):
            self.load_fuel(package)
        extra.delete()
        self.assertEqual(self.load_fuel(package), dict(summary, reused=True))

        demand = DemandObservation.objects.get(source_record__import_run_id=demand_summary["run_id"])
        DemandObservation.objects.create(
            series=demand.series, authority_hour=demand.authority_hour, source_record=record,
            source_value_field=demand.source_value_field, value_mw=demand.value_mw,
        )
        with self.assertRaisesRegex(CommandError, "reuse_corrupt: Fuel import contains candidates from another"):
            self.load_fuel(package)
        run.refresh_from_db()
        self.assertEqual(run.validation_summary, summary)

    def test_authentic_command_and_replay_preserve_two_fuel_anchors_and_blank_evidence(self):
        output = io.StringIO()
        with chdir(self.workspace):
            call_command("import_eia_fuel_generation_slice", stdout=output)
        summary = json.loads(output.getvalue())
        populated = {"FUEL_COL", "FUEL_NG", "FUEL_NUC", "FUEL_OIL", "FUEL_WAT", "FUEL_SUN", "FUEL_WND", "FUEL_OTH"}
        self.assertEqual(
            (summary["expected_hours"], summary["represented_hours"], summary["source_record_count"],
             summary["fuel_generation_candidates"], summary["absent_utc_hours"], summary["numeric_issue_counts"],
             summary["conflicting_key_count"]),
            (168, 168, 168, 1344, [], {"missing": 1344}, 0),
        )
        self.assertEqual(summary["fuel_candidates_by_product"], {
            product: 168 if product in populated else 0 for product in self.reported_fields
        })
        self.assertEqual(summary["fuel_blank_counts_by_product"], {
            product: 0 if product in populated else 168 for product in self.reported_fields
        })
        run = ImportRun.objects.get(pk=summary["run_id"])
        self.assertEqual((run.parser_name, run.parser_version), ("eia930-balance-fuel-slice", "1"))
        self.assertEqual(run.configuration["source_value_fields"], self.reported_fields)
        self.assertEqual(run.configuration["numeric_contract"], "whole-mw-adr0041-v1")
        record = SourceRecord.objects.get(import_run=run, locator=f"{LOCATOR}:parent-record:216567")
        hour = AuthorityHour.objects.get(interval_start_utc=START)
        for product, value in (("FUEL_NG", 17636), ("FUEL_WND", 5766)):
            candidate = FuelGenerationObservation.objects.get(source_record=record, series__product=product)
            self.assertEqual((candidate.authority_hour, candidate.value_mw), (hour, value))
            self.assertEqual(record.raw_payload[candidate.source_value_field], str(value))
        blank_issue = QualityIssue.objects.get(source_record=record, series__product="FUEL_WNB")
        self.assertEqual((blank_issue.authority_hour, blank_issue.code), (hour, "missing"))
        self.assertEqual(record.raw_payload[self.reported_fields["FUEL_WNB"]], "")
        self.assertEqual(record.original_locator["parent_record"], "216567")
        self.assertEqual(FuelGenerationObservation.objects.filter(value_mw=0).count(), 204)
        self.assertFalse(SelectionDecision.objects.exists())

        def snapshots():
            return tuple(list(model.objects.order_by("pk").values()) for model in (
                ImportRun, SourceRecord, FuelGenerationObservation, QualityIssue, AuthorityHour,
            ))

        before = snapshots()
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        self.assertEqual(self.load_fuel({
            "source": directory / "balance.csv.gz", "manifest": directory / "records.json",
            "retrieval": directory / "retrieval.json",
        }), dict(summary, reused=True))
        self.assertEqual(snapshots(), before)


class TotalInterchangeImportTests(PackageFixtures, TransactionTestCase):
    field = "Total Interchange (MW)"
    substitutes = [f"{field} (Adjusted)", f"{field} (Imputed)", "Sum(Valid DIBAs) (MW)"]

    def make_interchange_package(self, observations):
        rows = [
            ["SWPP", ending, "100", "110", "synthetic", token, "999", "998", "997"]
            for ending, token in observations
        ]
        return self.make_package(rows, header=HEADER + [self.field, *self.substitutes])

    def load_interchange(self, package=None):
        options = {} if package is None else {key: str(package[key]) for key in ("source", "manifest", "retrieval")}
        output = io.StringIO()
        call_command("import_eia_total_interchange_slice", stdout=output, **options)
        return json.loads(output.getvalue())

    def test_reported_header_is_required_in_manifest_and_extract_before_writes(self):
        package = self.make_package(
            [["SWPP", "07/07/2025 1:00:00 AM", "100", "110", "synthetic", "999", "998", "997"]],
            header=HEADER + self.substitutes,
        )
        with self.assertRaisesMessage(CommandError, f"csv_header: CSV requires the reported {self.field} column"):
            self.load_interchange(package)
        manifest = json.loads(package["manifest"].read_bytes())
        manifest["csv"]["header"][-1] = self.field
        package["manifest"].write_bytes(json_bytes(manifest))
        with self.assertRaisesMessage(CommandError, "csv_header: Extract header disagrees"):
            self.load_interchange(package)
        for model in (SourceArtifact, SourceRetrieval, ImportRun, AuthorityHour):
            self.assertFalse(model.objects.exists())

    def test_signed_values_revisions_and_field_issues_keep_hour_counts_separate(self):
        ending = "07/07/2025 1:00:00 AM"
        observations = [(ending, token) for token in ("-3", "-3.00", "2")]
        observations.extend(
            (f"07/07/2025 {hour}:00:00 AM", token)
            for hour, token in enumerate(("-0.00", "", "broken", "-2.5", str(2**63)), start=2)
        )
        package = self.make_interchange_package(observations)
        summary = self.load_interchange(package)
        self.assertEqual((summary["expected_hours"], summary["represented_hours"], summary["source_record_count"]),
                         (168, 6, 8))
        self.assertEqual(len(summary["absent_utc_hours"]), 162)
        self.assertEqual(summary["absent_utc_hours"][0], "2025-07-07T06:00:00Z")
        self.assertEqual((summary["total_interchange_candidates"], summary["conflicting_key_count"]), (4, 1))
        self.assertEqual(summary["numeric_issue_counts"], {"invalid_numeric": 2, "missing": 1, "unsupported_precision": 1})
        candidates = TotalInterchangeObservation.objects.order_by("pk")
        self.assertEqual(list(candidates.values_list("value_mw", flat=True)), [-3, -3, 2, 0])
        self.assertEqual(candidates.filter(authority_hour__interval_start_utc=START).count(), 3)
        issues = QualityIssue.objects.order_by("pk").select_related("source_record")
        self.assertEqual(
            [(issue.code, issue.source_record.raw_payload[self.field]) for issue in issues],
            [("conflict", "2"), ("missing", ""), ("invalid_numeric", "broken"),
             ("unsupported_precision", "-2.5"), ("invalid_numeric", str(2**63))],
        )
        self.assertEqual(issues[1].source_record.raw_payload[self.substitutes[0]], "999")
        self.assertFalse(SelectionDecision.objects.exists())
        self.assertEqual(self.load_interchange(package), dict(summary, reused=True))
        self.assertEqual((SourceRecord.objects.count(), candidates.count(), issues.count()), (8, 4, 5))

    def test_failed_and_pending_runs_stop_and_rollback_preserves_other_runs(self):
        ending = "07/07/2025 1:00:00 AM"
        package = self.make_interchange_package([(ending, ""), (ending, "55")])
        prior = self.load(package)
        prior_snapshot = ImportRun.objects.values().get(pk=prior["run_id"])
        register = eia_import.register_candidate

        def fail_after_candidate(**kwargs):
            if register(**kwargs) is not None:
                raise RuntimeError("Synthetic load failure after registering a TI candidate")

        with patch.object(eia_import, "register_candidate", side_effect=fail_after_candidate):
            with self.assertRaisesRegex(CommandError, "load_error"):
                self.load_interchange(package)
        failed = ImportRun.objects.get(parser_name="eia930-balance-ti-slice")
        self.assertEqual((failed.status, failed.record_count, failed.validation_summary["error_code"]),
                         ("failed", 0, "load_error"))
        self.assertFalse(SourceRecord.objects.filter(import_run=failed).exists())
        self.assertFalse(SeriesDefinition.objects.filter(product="TI").exists())
        self.assertFalse(TotalInterchangeObservation.objects.exists())
        self.assertFalse(QualityIssue.objects.exists())
        self.assertEqual(AuthorityHour.objects.count(), 168)
        self.assertEqual(self.load(package), dict(prior, reused=True))
        self.assertEqual(ImportRun.objects.values().get(pk=prior["run_id"]), prior_snapshot)
        with self.assertRaisesRegex(CommandError, "import_not_reusable.*failed"):
            self.load_interchange(package)

        other = self.make_interchange_package([(ending, "56")])
        with patch.object(eia_import, "_load_or_verify", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.load_interchange(other)
        with self.assertRaisesRegex(CommandError, "import_not_reusable.*pending"):
            self.load_interchange(other)
        pending = ImportRun.objects.get(parser_name="eia930-balance-ti-slice", status="pending")
        self.assertFalse(SourceRecord.objects.filter(import_run=pending).exists())

    def test_replay_refuses_corrupt_retained_evidence(self):
        package = self.make_interchange_package([
            ("07/07/2025 1:00:00 AM", "55"), ("07/07/2025 2:00:00 AM", ""),
        ])
        summary = self.load_interchange(package)
        candidate = TotalInterchangeObservation.objects.get()
        record = candidate.source_record
        issue = QualityIssue.objects.get()
        run = record.import_run
        for model, instance, field, alteration, error in (
            (SourceRecord, record, "raw_payload", dict(record.raw_payload, Note="edited"), "Retained raw record"),
            (SourceRecord, record, "original_locator", dict(record.original_locator, parent_record="3"),
             "Retained raw record"),
            (TotalInterchangeObservation, candidate, "value_mw", 56, "Retained numeric candidate"),
            (QualityIssue, issue, "message", "edited numeric issue", "Expected numeric-rejection evidence"),
            (ImportRun, run, "validation_summary", dict(summary, represented_hours=1), "Retained original summary"),
        ):
            with self.subTest(model=model.__name__, field=field):
                rows = model.objects.filter(pk=instance.pk)
                rows.update(**{field: alteration})
                with self.assertRaisesMessage(CommandError, f"reuse_corrupt: {error}"):
                    self.load_interchange(package)
                self.assertEqual(rows.values_list(field, flat=True).get(), alteration)
                rows.update(**{field: getattr(instance, field)})
        self.assertEqual(self.load_interchange(package), dict(summary, reused=True))

    def test_replay_refuses_candidates_from_another_family(self):
        package = self.make_interchange_package([("07/07/2025 1:00:00 AM", "55")])
        self.load(package)
        summary = self.load_interchange(package)
        record = SourceRecord.objects.get(import_run_id=summary["run_id"])
        demand = DemandObservation.objects.get()
        DemandObservation.objects.create(
            series=demand.series, authority_hour=demand.authority_hour, source_record=record,
            source_value_field=demand.source_value_field, value_mw=demand.value_mw,
        )
        with self.assertRaisesMessage(CommandError, "reuse_corrupt: Total interchange import contains candidates"):
            self.load_interchange(package)
        self.assertEqual(ImportRun.objects.get(pk=summary["run_id"]).validation_summary, summary)

    def test_authentic_command_and_exact_replay_preserve_reported_totals(self):
        with chdir(self.workspace):
            summary = self.load_interchange()
        self.assertEqual(
            (summary["expected_hours"], summary["represented_hours"], summary["source_record_count"],
             summary["total_interchange_candidates"], summary["absent_utc_hours"], summary["numeric_issue_counts"],
             summary["conflicting_key_count"]),
            (168, 168, 168, 168, [], {}, 0),
        )
        run = ImportRun.objects.get(pk=summary["run_id"])
        self.assertEqual((run.parser_name, run.parser_version), ("eia930-balance-ti-slice", "1"))
        self.assertEqual(
            (run.configuration["product"], run.configuration["source_value_field"], run.configuration["numeric_contract"]),
            ("TI", self.field, "whole-mw-adr0044-v1"),
        )
        candidates = TotalInterchangeObservation.objects.filter(source_record__import_run=run)
        candidate = candidates.get(authority_hour__interval_start_utc=START)
        self.assertEqual((candidate.value_mw, candidate.source_value_field), (15, self.field))
        record = candidate.source_record
        self.assertEqual(record.locator, f"{LOCATOR}:parent-record:216567")
        self.assertEqual(record.original_locator["parent_record"], "216567")
        self.assertEqual(record.raw_payload[self.field], "15")
        self.assertEqual(record.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        self.assertEqual(candidates.filter(value_mw__lt=0).count(), 59)
        self.assertEqual(candidates.filter(value_mw=0).count(), 0)
        self.assertFalse(QualityIssue.objects.exists())
        self.assertFalse(SelectionDecision.objects.exists())

        def snapshots():
            return tuple(list(model.objects.order_by("pk").values()) for model in (
                SourceArtifact, SourceRetrieval, ImportRun, SourceRecord, AuthorityHour, TotalInterchangeObservation,
            ))

        before = snapshots()
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        self.assertEqual(self.load_interchange({
            "source": directory / "balance.csv.gz", "manifest": directory / "records.json",
            "retrieval": directory / "retrieval.json",
        }), dict(summary, reused=True))
        self.assertEqual(snapshots(), before)
