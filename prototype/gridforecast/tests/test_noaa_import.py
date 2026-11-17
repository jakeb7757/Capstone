"""Synthetic contract/failure tests plus distinct authentic NOAA package acceptance."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
import csv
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

from gridforecast.ingestion import noaa_import as executor
from gridforecast.ingestion.noaa_psv import (
    DEFAULT_DIRECTORY, HEADER_SHA256, STATIONS, NOAAInputError, build_slice, compressed,
    identity, json_bytes, mapping_identity, parse_json, psv_records, read_package,
)
from gridforecast.models import (
    AuthorityHour, ImportRun, QualityIssue, SelectionDecision, SourceArtifact,
    SourceRecord, SourceRetrieval, WeatherObservation, WeatherStation,
)


class Fixtures:
    def setUp(self):
        super().setUp()
        self.temporary = tempfile.TemporaryDirectory(prefix="gridforecast-noaa-test-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.inputs = self.directory / "inputs"
        self.expected = self.directory / "expected.json"
        self.package = self.directory / "package"
        self.make_inputs()

    def make_inputs(self, overrides=None, *, newline="\n", bom=False):
        """Clearly synthetic bodies/acquisitions; the inspected header is authentic."""
        original = gzip.decompress((settings.BASE_DIR / DEFAULT_DIRECTORY / "KOKC.psv.gz").read_bytes())
        header = next(psv_records(original, STATIONS["KOKC"]))["header"]
        self.inputs.mkdir(exist_ok=True)
        expected = {"schema": "gridforecast-noaa-expected-sources-v1", "sources": {}}
        for airport, station in STATIONS.items():
            rows = (overrides or {}).get(airport, [{}, {"Minute": "01", "DATE": "2025-07-07T00:01:00"}])
            stream = io.StringIO(newline="")
            writer = csv.writer(stream, delimiter="|", lineterminator=newline)
            writer.writerow(header)
            for updates in rows:
                row = dict.fromkeys(header, "")
                row.update({"STATION": station, "DATE": "2025-07-07T00:00:00", "Year": "2025",
                            "Month": "07", "Day": "07", "Hour": "00", "Minute": "00",
                            "temperature": "27.8", "temperature_Report_Type": "FM15",
                            "temperature_Quality_Code": "1", "temperature_Source_Code": "SYNTHETIC",
                            "temperature_Source_Station_ID": "SYNTHETIC"})
                self.assertTrue(set(updates) <= set(header), "Fixture overrides must use original source names.")
                row.update(updates)
                writer.writerow([row[name] for name in header])
            parent = (b"\xef\xbb\xbf" if bom else b"") + stream.getvalue().encode("utf-8")
            mapping = json_bytes({"stationCollection": {"definitions": {}, "stations": [
                {"ncdcStnId": "SYNTHETIC-" + airport, "identifiers": [
                    {"idType": "ICAO", "id": airport}, {"idType": "GHCNH", "id": station}]}]}})
            for kind, name, data in (("parent", f"GHCNh_{station}_2025.psv", parent),
                                     ("mapping", f"homr-{airport}.json", mapping)):
                (self.inputs / name).write_bytes(data)
                expected["sources"][name] = identity(data)
                meta = {"schema": "gridforecast-noaa-acquisition-v1", "icao": airport, "station": station,
                        "source_url": "https://www.ncei.noaa.gov/synthetic-fixture/" + name,
                        "final_url": "https://www.ncei.noaa.gov/synthetic-fixture/" + name,
                        "requested_at_utc": "2026-11-17T00:00:00+00:00",
                        "completed_at_utc": "2026-11-17T00:00:01+00:00", "http_status": 200,
                        "http_headers": {"Content-Length": str(len(data))}, **identity(data),
                        "product": "NOAA HOMR station identity response" if kind == "mapping"
                        else "NOAA GHCNh v1.1 2025 station-year PSV"}
                (self.inputs / (name + ".retrieval.json")).write_bytes(json_bytes(meta))
        self.expected.write_bytes(json_bytes(expected))

    def build(self):
        return build_slice(self.inputs, self.expected, self.package)

    def run_import(self, directory=None):
        return executor.import_slice(directory or self.package, base_dir=settings.BASE_DIR)

    def reseal(self, name, data):
        (self.package / name).write_bytes(data)
        index = parse_json((self.package / "package.json").read_bytes())
        index["files"][name] = identity(data)
        (self.package / "package.json").write_bytes(json_bytes(index))


class NOAAPackageTests(Fixtures, SimpleTestCase):
    def test_build_and_identical_rebuild_preserve_every_output_byte(self):
        result = self.build()
        self.assertEqual(result["package_files"], 15)
        before = {p.name: p.read_bytes() for p in self.package.iterdir()}
        self.assertEqual(self.build(), result)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.package.iterdir()})
        self.assertEqual([len(p.rows) for p in read_package(self.package)], [2, 2, 2])

    def test_bom_crlf_quoted_pipes_and_multiline_fields_preserve_raw_spans(self):
        self.make_inputs({"KOKC": [{"Station_name": 'synthetic | quoted "name"\nsecond line'}]}, newline="\r\n", bom=True)
        self.build()
        package = read_package(self.package)[0]
        self.assertEqual(package.rows[0]["payload"]["Station_name"], 'synthetic | quoted "name"\nsecond line')
        locator = package.rows[0]["original_locator"]
        self.assertEqual((locator["parent_record"], locator["physical_start"], locator["physical_end"]), ("2", "2", "3"))
        self.assertTrue(gzip.decompress((self.package / "KOKC.psv.gz").read_bytes()).startswith(b"\xef\xbb\xbf"))

    def test_whole_parent_invalidity_outside_week_stops_before_publishing(self):
        self.make_inputs({"KOMA": [{"Month": "02", "Day": "30", "DATE": "2025-02-30T00:00:00"}]})
        with self.assertRaises(NOAAInputError):
            self.build()
        self.assertFalse(self.package.exists())

    def test_unsupported_ordered_header_and_wrong_width_are_rejected(self):
        source = gzip.decompress((settings.BASE_DIR / DEFAULT_DIRECTORY / "KOKC.psv.gz").read_bytes())
        with self.assertRaises(NOAAInputError):
            list(psv_records(source.replace(b"STATION|", b"Station_ID|", 1), STATIONS["KOKC"]))
        bad = source.splitlines(keepends=True)[0] + b"bad|row\n"
        with self.assertRaises(NOAAInputError):
            list(psv_records(bad, STATIONS["KOKC"]))

    def test_nonzero_seconds_or_wrong_station_are_rejected(self):
        for updates in ({"DATE": "2025-07-07T00:00:01"}, {"STATION": "WRONG"}):
            self.make_inputs({"KOKC": [updates]})
            with self.subTest(updates=updates), self.assertRaises(NOAAInputError):
                self.build()
        self.assertFalse(self.package.exists())

    def test_independent_expected_hash_gate_catches_changed_source(self):
        path = self.inputs / "homr-KOKC.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(NOAAInputError) as error:
            self.build()
        self.assertEqual(error.exception.code, "hash_mismatch")
        self.assertFalse(self.package.exists())

    def test_ambiguous_mapping_is_rejected_and_complete_response_is_required(self):
        data = parse_json((self.inputs / "homr-KOKC.json").read_bytes())
        data["stationCollection"]["stations"] *= 2
        with self.assertRaises(NOAAInputError):
            mapping_identity(json_bytes(data), "KOKC", STATIONS["KOKC"])
        with self.assertRaises(NOAAInputError):
            mapping_identity(b'{}', "KOKC", STATIONS["KOKC"])

    def test_duplicate_json_keys_nonfinite_values_and_undeclared_schema_keys_stop(self):
        for data in (b'{"x":1,"x":2}', b'{"x":NaN}', b'not-json'):
            with self.subTest(data=data), self.assertRaises(NOAAInputError):
                parse_json(data)
        self.build()
        manifest = parse_json((self.package / "KOKC.records.json").read_bytes())
        manifest["undeclared"] = True
        self.reseal("KOKC.records.json", json_bytes(manifest))
        with self.assertRaises(NOAAInputError):
            read_package(self.package)

    def test_traversal_or_missing_extra_file_and_corrupt_hash_stop(self):
        self.build()
        path = self.package / "extra.json"
        path.write_text("{}")
        with self.assertRaises(NOAAInputError):
            read_package(self.package)
        path.unlink()  # Only this test's own synthetic temporary file.
        index = parse_json((self.package / "package.json").read_bytes())
        index["files"]["../outside"] = index["files"].pop("KOKC.records.json")
        (self.package / "package.json").write_bytes(json_bytes(index))
        with self.assertRaises(NOAAInputError):
            read_package(self.package)

    def test_stored_and_decoded_hashes_and_parent_mapping_are_verified(self):
        self.build()
        manifest = parse_json((self.package / "KOKC.records.json").read_bytes())
        manifest["records"][0]["parent_record"] = True
        self.reseal("KOKC.records.json", json_bytes(manifest))
        with self.assertRaises(NOAAInputError):
            read_package(self.package)
        self.assertNotEqual(identity(compressed(b"x")), identity(compressed(b"y")))

    def test_invalid_gzip_deflate_is_rejected_even_when_stored_hash_is_updated(self):
        self.build()
        invalid = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff\x07" + b"\x00" * 12
        manifest = parse_json((self.package / "KOKC.records.json").read_bytes())
        manifest["extract"]["stored"] = identity(invalid)
        self.reseal("KOKC.psv.gz", invalid)
        self.reseal("KOKC.records.json", json_bytes(manifest))
        with self.assertRaises(NOAAInputError) as error:
            read_package(self.package)
        self.assertEqual(error.exception.code, "gzip_invalid")

    def test_acquisition_mismatch_is_rejected_even_with_updated_package_hash(self):
        self.build()
        receipt = parse_json((self.package / "KOKC.retrieval.json").read_bytes())
        receipt["parent"]["completed_at_utc"] = "2026-11-16T00:00:00+00:00"
        self.reseal("KOKC.retrieval.json", json_bytes(receipt))
        with self.assertRaises(NOAAInputError):
            read_package(self.package)

    def test_conflicting_output_is_never_overwritten(self):
        self.build()
        path = self.package / "KOKC.records.json"
        path.write_bytes(b"retained conflicting evidence")
        with self.assertRaises(NOAAInputError):
            self.build()
        self.assertEqual(path.read_bytes(), b"retained conflicting evidence")

    def test_builder_command_is_thin_and_reports_failures(self):
        output = io.StringIO()
        call_command("build_noaa_slice", inputs_dir=str(self.inputs), expected_sources=str(self.expected),
                     output_dir=str(self.package), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["package_files"], 15)
        with self.assertRaises(CommandError):
            call_command("build_noaa_slice", inputs_dir="missing", expected_sources="missing", output_dir="missing")


class NOAAImportTests(Fixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.build()

    def test_successful_reuse_preserves_all_run_and_candidate_identities(self):
        first = self.run_import()
        before = list(ImportRun.objects.values())
        candidates = list(WeatherObservation.objects.values())
        second = self.run_import()
        self.assertTrue(first["complete"])
        self.assertTrue(all(s["reused"] for s in second["stations"]))
        self.assertEqual(list(ImportRun.objects.values()), before)
        self.assertEqual(list(WeatherObservation.objects.values()), candidates)
        self.assertEqual((SourceRecord.objects.count(), SourceRetrieval.objects.count()), (6, 6))
        self.assertEqual((AuthorityHour.objects.count(), QualityIssue.objects.count(), SelectionDecision.objects.count()), (0, 0, 0))

    def test_actual_acquisition_only_change_keeps_station_run_identity(self):
        self.run_import()
        before = list(ImportRun.objects.values())
        for suffix in (f'GHCNh_{STATIONS["KOKC"]}_2025.psv', "homr-KOKC.json"):
            path = self.inputs / (suffix + ".retrieval.json")
            meta = parse_json(path.read_bytes())
            meta["requested_at_utc"], meta["completed_at_utc"] = "2026-11-18T00:00:00+00:00", "2026-11-18T00:00:01+00:00"
            path.write_bytes(json_bytes(meta))
        self.package = self.directory / "new-retrieval-package"
        self.build()
        result = self.run_import()
        self.assertTrue(all(s["reused"] for s in result["stations"]))
        self.assertEqual(list(ImportRun.objects.values()), before)
        self.assertEqual(SourceRetrieval.objects.count(), 8)
        self.assertEqual(WeatherObservation.objects.count(), 6)

    def test_changed_one_station_source_creates_only_its_new_candidates(self):
        first = self.run_import()
        self.make_inputs({"KOKC": [{"temperature": "27.9"}]})
        self.package = self.directory / "changed-station"
        self.build()
        second = self.run_import()
        self.assertFalse(second["stations"][0]["reused"])
        self.assertEqual([s["run_id"] for s in first["stations"][1:]], [s["run_id"] for s in second["stations"][1:]])
        self.assertEqual((ImportRun.objects.count(), WeatherObservation.objects.count()), (4, 7))

    def test_equal_conflicting_and_invalid_numeric_reports_are_all_retained(self):
        self.make_inputs({"KOKC": [{"temperature": v} for v in ("27.8", "27.8", "bad", "", "21.71", "922337203685477580.8")]})
        self.package = self.directory / "raw-evidence"
        self.build()
        summary = self.run_import()["stations"][0]
        self.assertEqual((summary["source_record_count"], summary["logical_key_count"], summary["duplicate_key_count"]), (6, 1, 1))
        self.assertEqual(summary["conflicting_key_count"], 1)
        self.assertEqual(summary["numeric_counts"], {
            "valid": 2,
            "missing": 1,
            "invalid_numeric": 1,
            "unsupported_precision": 1,
            "out_of_range": 1,
        })
        self.assertEqual(WeatherObservation.objects.filter(temperature_tenths_c__isnull=True).count(), 4)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_prevalidation_of_last_station_prevents_any_database_write(self):
        path = self.package / "KOMA.psv.gz"
        path.write_bytes(path.read_bytes() + b"corrupt")
        with self.assertRaises(NOAAInputError):
            self.run_import()
        self.assertEqual((SourceArtifact.objects.count(), ImportRun.objects.count(), WeatherStation.objects.count()), (0, 0, 0))

    def test_second_station_failure_preserves_first_and_refuses_implicit_retry(self):
        original = executor._load_or_verify

        def fail_second(package, run, *, create):
            if create and package.icao == "KICT":
                raise NOAAInputError("injected_failure", "Synthetic load failure", "synthetic:row:2")
            return original(package, run, create=create)

        with patch.object(executor, "_load_or_verify", side_effect=fail_second), self.assertRaises(NOAAInputError) as error:
            self.run_import()
        self.assertEqual(error.exception.failed_station, "KICT")
        self.assertEqual(len(error.exception.completed), 1)
        self.assertEqual(list(ImportRun.objects.order_by("pk").values_list("status", flat=True)), ["succeeded", "failed"])
        self.assertEqual((WeatherStation.objects.count(), WeatherObservation.objects.count()), (1, 2))
        self.assertFalse(WeatherStation.objects.filter(ghcnh_id=STATIONS["KOMA"]).exists())
        with self.assertRaises(NOAAInputError) as rerun:
            self.run_import()
        self.assertEqual(rerun.exception.code, "import_not_reusable")
        self.assertTrue(rerun.exception.completed[0]["reused"])

    def test_catchable_row_failure_rolls_back_rows_but_retains_durable_evidence(self):
        with patch.object(WeatherObservation, "full_clean", side_effect=RuntimeError("synthetic private failure text")), self.assertRaises(NOAAInputError):
            self.run_import()
        run = ImportRun.objects.get()
        self.assertEqual(run.status, "failed")
        self.assertNotIn("private", str(run.validation_summary))
        self.assertEqual(run.validation_summary["error_locator"], "ghcnh-psv-v1:USW00013967:2025:parent-record:2")
        self.assertEqual((SourceRecord.objects.count(), WeatherStation.objects.count()), (0, 0))
        self.assertEqual((SourceArtifact.objects.count(), SourceRetrieval.objects.count()), (4, 2))

    def test_unavailable_failure_storage_leaves_pending_without_partial_rows(self):
        original = executor._save

        def save(instance, **kwargs):
            if isinstance(instance, ImportRun) and instance.status == "failed":
                raise RuntimeError("synthetic status-storage failure")
            return original(instance, **kwargs)

        with patch.object(executor, "_save", side_effect=save), patch.object(
            executor, "_load_or_verify", side_effect=NOAAInputError("injected", "failure")
        ), self.assertRaises(NOAAInputError) as error:
            self.run_import()
        self.assertEqual(error.exception.code, "failure_recording_unavailable")
        self.assertEqual(ImportRun.objects.get().status, "pending")
        self.assertEqual(SourceRecord.objects.count(), 0)

    def test_interruption_can_leave_pending_with_no_partial_candidates(self):
        with patch.object(executor, "_load_or_verify", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_import()
        self.assertEqual(ImportRun.objects.get().status, "pending")
        self.assertEqual(WeatherObservation.objects.count(), 0)
        with self.assertRaises(NOAAInputError) as error:
            self.run_import()
        self.assertEqual(error.exception.code, "import_not_reusable")

    def test_outer_transaction_is_rejected(self):
        with transaction.atomic(), self.assertRaises(NOAAInputError) as error:
            self.run_import()
        self.assertEqual(error.exception.code, "outer_transaction")
        self.assertEqual(ImportRun.objects.count(), 0)

    def test_reuse_rejects_candidate_corruption_without_repair(self):
        self.run_import()
        candidate = WeatherObservation.objects.first()
        WeatherObservation.objects.filter(pk=candidate.pk).update(temperature_tenths_c=999)
        with self.assertRaises(NOAAInputError):
            self.run_import()
        candidate.refresh_from_db()
        self.assertEqual(candidate.temperature_tenths_c, 999)

    def test_reuse_rejects_raw_locator_corruption(self):
        self.run_import()
        record = SourceRecord.objects.first()
        SourceRecord.objects.filter(pk=record.pk).update(original_locator={"wrong": "evidence"})
        with self.assertRaises(NOAAInputError):
            self.run_import()

    def test_reuse_rejects_missing_candidate_without_recreating_it(self):
        self.run_import()
        WeatherObservation.objects.first().delete()  # Deliberate corruption in this isolated test DB.
        with self.assertRaises(NOAAInputError):
            self.run_import()
        self.assertEqual((SourceRecord.objects.count(), WeatherObservation.objects.count()), (6, 5))

    def test_reuse_rejects_summary_and_extra_membership_corruption(self):
        self.run_import()
        run = ImportRun.objects.first()
        before = deepcopy(run.validation_summary)
        ImportRun.objects.filter(pk=run.pk).update(validation_summary={})
        with self.assertRaises(NOAAInputError):
            self.run_import()
        ImportRun.objects.filter(pk=run.pk).update(validation_summary=before)
        SourceRecord.objects.create(import_run=run, locator="synthetic:extra", raw_payload={})
        with self.assertRaises(NOAAInputError):
            self.run_import()

    def test_import_command_success_and_incomplete_json(self):
        output = io.StringIO()
        call_command("import_noaa_slice", package_dir=str(self.package), stdout=output)
        self.assertTrue(json.loads(output.getvalue())["complete"])
        output = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("import_noaa_slice", package_dir="missing", stdout=output)
        self.assertFalse(json.loads(output.getvalue())["complete"])


class AuthenticNOAAAcceptanceTests(TransactionTestCase):
    def test_saved_source_to_candidates_and_identical_reuse_without_weather_selection(self):
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        packages = read_package(directory)
        self.assertEqual([len(p.rows) for p in packages], [261, 243, 265])
        first = executor.import_slice(directory, base_dir=settings.BASE_DIR)
        self.assertTrue(first["complete"])
        self.assertEqual((WeatherStation.objects.count(), WeatherObservation.objects.count(), SourceRecord.objects.count()), (3, 769, 769))
        locator = "ghcnh-psv-v1:USW00013967:2025:parent-record:7026"
        anchor = WeatherObservation.objects.get(source_record__locator=locator)
        self.assertEqual(anchor.observed_at_utc, datetime(2025, 7, 7, 0, 52, tzinfo=UTC))
        self.assertEqual((anchor.source_record.raw_payload["temperature"], anchor.temperature_tenths_c), ("27.8", 278))
        self.assertTrue(WeatherObservation.objects.filter(report_type="FM12").exists())
        self.assertTrue(WeatherObservation.objects.filter(source_record__raw_payload__temperature_Quality_Code="7").exists())
        self.assertEqual((AuthorityHour.objects.count(), QualityIssue.objects.count(), SelectionDecision.objects.count()), (0, 0, 0))
        original_runs = list(ImportRun.objects.values())
        original_candidates = list(WeatherObservation.objects.values())
        second = executor.import_slice(directory, base_dir=settings.BASE_DIR)
        self.assertTrue(all(s["reused"] for s in second["stations"]))
        self.assertEqual(original_runs, list(ImportRun.objects.values()))
        self.assertEqual(original_candidates, list(WeatherObservation.objects.values()))
