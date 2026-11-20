import csv
from dataclasses import replace
from datetime import timedelta
import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from openpyxl import Workbook
from openpyxl.utils.datetime import MAC_EPOCH, to_excel

from gridforecast.ingestion.eia_csv import EIAInputError, json_bytes, sha256
from gridforecast.ingestion.eia_study import (
    MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START, WORKBOOK_END, WARMUP_START,
    build_eia_study, verify_eia_study,
)


BALANCE_HEADER = b"Balancing Authority,UTC Time at End of Hour,Demand (MW),Demand Forecast (MW),Note\r\n"
INTERCHANGE_HEADER = (b"Balancing Authority,Directly Interconnected Balancing Authority,"
                      b"UTC Time at End of Hour,Interchange (MW)\n")


class StudySourceTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.parents = self.root / "parents"
        self.parents.mkdir()
        self.output = self.root / "output"
        self.other_row = b"OTHER,01/01/2025 1:00:00 AM,22,21,other\r\n"
        self.raw_balance = (
            b'SWPP,01/01/2025 1:00:00 AM,,1,"blank\r\nreported"\r\n',
            b"SWPP,01/01/2025 1:00:00 AM,-3,not-reported,conflict\r\n",
        )
        self.balance_entry = PARENTS[0]
        self.interchange_entry = PARENTS[2]
        self.sources = [self._make_parent(source) for source in PARENTS]
        self.enterContext(patch("gridforecast.ingestion.eia_study.PARENTS", self.sources))

    def _make_parent(self, source):
        path = self.parents / source.name
        if source.authority:
            self._workbook(path, source.authority)
        elif source.family == "BALANCE":
            rows = self.other_row + b"".join(self.raw_balance) if source == PARENTS[0] else (
                b"MISO,01/01/2026 12:00:00 AM,42,40,final-2025\r\n"
                b"MISO,01/01/2026 1:00:00 AM,43,40,outside-2025\r\n"
            )
            path.write_bytes(BALANCE_HEADER + rows)
        else:
            rows = (b"OTHER,SWPP,01/01/2025 1:00:00 AM,10\n"
                    b"SWPP,OTHER,01/01/2025 1:00:00 AM,-10\n"
                    b"SWPP,MISO,01/01/2025 1:00:00 AM,\n") if source == PARENTS[2] else b""
            path.write_bytes(INTERCHANGE_HEADER + rows)
        return self._save_metadata(source, path)

    def _save_metadata(self, source, path):
        digest = sha256(path.read_bytes())
        metadata = json_bytes({
            "url": source.url, "retrieved_at_utc": "2026-10-27T12:57:19+00:00", "http_status": 200,
            "headers": {"Content-Type": "application/octet-stream", "Set-Cookie": "omitted"},
            "bytes": path.stat().st_size, "sha256": digest,
        })
        path.with_name(f"{path.name}.metadata.json").write_bytes(metadata)
        return replace(source, sha256=digest, metadata_sha256=sha256(metadata))

    def _workbook(self, path, authority, *, invalid_time=False):
        workbook = Workbook()
        workbook.active.title = "Published Daily Data"
        sheet = workbook.create_sheet("Published Hourly Data")
        if authority == "MISO":
            workbook.epoch = MAC_EPOCH
        sheet.append(["BA", "UTC time", None, "Demand forecast", "Demand", None, "Net generation",
                      "Total interchange", "Imputed demand", "Adjusted demand", "PJM"])
        for start in (WARMUP_START - timedelta(hours=1), WARMUP_START, TARGET_START,
                      WORKBOOK_END[authority] - timedelta(hours=1), WORKBOOK_END[authority]):
            ending = (start + timedelta(hours=1)).replace(tzinfo=None)
            serial = to_excel(ending, workbook.epoch)
            sheet.append([authority, "bad UTC" if invalid_time and start == TARGET_START else serial,
                          None, 8, None, None, 7, -4, 17, 18, 0])
        sheet["E4"].number_format = "0.00"
        workbook.save(path)

    def _manifest(self):
        return json.loads((self.output / MANIFEST_NAME).read_bytes())

    def _change_artifact(self, source, name, raw):
        manifest = self._manifest()
        artifact = manifest["sources"][source.name]["artifacts"][name]
        stored = gzip.compress(raw, mtime=0)
        artifact.update(sha256=sha256(stored), byte_size=len(stored), uncompressed_sha256=sha256(raw),
                        uncompressed_byte_size=len(raw))
        (self.output / name).write_bytes(stored)
        (self.output / MANIFEST_NAME).write_bytes(json_bytes(manifest))

    def test_build_preserves_original_csv_bytes_and_locators_at_year_edges(self):
        summary = build_eia_study(self.parents, self.output)
        source = self.balance_entry
        self.assertEqual(gzip.decompress((self.output / source.extract_name).read_bytes()),
                         BALANCE_HEADER + b"".join(self.raw_balance))
        raw_map = gzip.decompress((self.output / source.locator_name).read_bytes()).decode("ascii")
        self.assertEqual(list(csv.reader(io.StringIO(raw_map)))[1:], [["2", "3", "3", "4"], ["3", "4", "5", "5"]])
        other_half = gzip.decompress((self.output / self.sources[1].extract_name).read_bytes())
        self.assertIn(b"final-2025", other_half)
        self.assertNotIn(b"outside-2025", other_half)
        raw_interchange = gzip.decompress((self.output / self.interchange_entry.extract_name).read_bytes())
        self.assertEqual(raw_interchange.splitlines()[1:],
                         [b"SWPP,OTHER,01/01/2025 1:00:00 AM,-10", b"SWPP,MISO,01/01/2025 1:00:00 AM,"])
        self.assertEqual(summary["source_rows"][source.name]["target"]["SWPP"], 2)
        self.assertEqual(summary["represented_balance_hours"]["target"], {"SWPP": 2, "MISO": 3, "ERCO": 2})
        self.assertEqual(summary["expected_authority_hours"], {"target": 26280, "warmup": 2232})
        self.assertNotIn("Set-Cookie", self._manifest()["sources"][source.name]["acquisition"]["http_headers"])

    def test_workbook_retains_sparse_cell_locators_and_windows_in_both_date_systems(self):
        summary = build_eia_study(self.parents, self.output)
        for source in self.sources[4:]:
            with self.subTest(authority=source.authority):
                layout = self._manifest()["sources"][source.name]["format"]
                self.assertEqual(layout["sheet"], "Published Hourly Data")
                self.assertEqual(layout["epoch"], "1904" if source.authority == "MISO" else "1900")
                self.assertIn(["G", "Net generation"], layout["columns"])
                rows = [json.loads(line) for line in gzip.decompress((self.output / source.extract_name).read_bytes()).splitlines()]
                self.assertEqual([row["row"] for row in rows], [3, 4, 5])
                cells = rows[1]["cells"]
                self.assertEqual(cells["B"], "44196.04166666666" if source.authority == "MISO" else "45658.04166666666")
                self.assertNotIn("E", rows[0]["cells"])
                self.assertIsNone(cells["E"])
                self.assertEqual((cells["H"], cells["I"], cells["J"], cells["K"]), ("-4", "17", "18", "0"))
                self.assertEqual(summary["source_rows"][source.name]["warmup"][source.authority], 1)
                self.assertEqual(summary["source_rows"][source.name]["target"][source.authority], 2)

    def test_rebuild_is_identical_and_existing_output_is_preserved(self):
        build_eia_study(self.parents, self.output)
        original = {path.name: path.read_bytes() for path in self.output.iterdir()}
        alternate = self.root / "alternate"
        build_eia_study(self.parents, alternate)
        self.assertEqual(original, {path.name: path.read_bytes() for path in alternate.iterdir()})
        build_eia_study(self.parents, self.output)
        self.assertEqual(original, {path.name: path.read_bytes() for path in self.output.iterdir()})
        target = self.output / MANIFEST_NAME
        target.write_bytes(b"different")
        with self.assertRaisesRegex(EIAInputError, "Existing package"):
            build_eia_study(self.parents, self.output)
        self.assertEqual(target.read_bytes(), b"different")
        self.assertEqual(original[self.balance_entry.extract_name], (self.output / self.balance_entry.extract_name).read_bytes())

    def test_changed_parent_bytes_fail_before_publishing(self):
        source = self.sources[3]
        with (self.parents / source.name).open("ab") as stream:
            stream.write(b"SWPP,MISO,01/01/2025 1:00:00 AM,77\n")
        with self.assertRaisesRegex(EIAInputError, "Parent bytes changed"):
            build_eia_study(self.parents, self.output)
        self.assertFalse(self.output.exists())

    def test_untrusted_acquisition_url_and_changed_declared_size_fail(self):
        metadata_path = self.parents / f"{self.balance_entry.name}.metadata.json"
        metadata = json.loads(metadata_path.read_bytes())
        for changed, reason in (({"url": self.balance_entry.url + "?other=1"}, "public EIA acquisition"),
                                ({"bytes": metadata["bytes"] + 1}, "size disagrees")):
            with self.subTest(changed=changed):
                changed_metadata = json_bytes({**metadata, **changed})
                metadata_path.write_bytes(changed_metadata)
                self.sources[0] = replace(self.sources[0], metadata_sha256=sha256(changed_metadata))
                with self.assertRaisesRegex(EIAInputError, reason) as caught:
                    build_eia_study(self.parents, self.output)
                self.assertEqual(caught.exception.code, "retrieval_invalid")
                self.assertFalse(self.output.exists())

    def test_same_parent_with_different_acquisition_is_rejected(self):
        metadata_path = self.parents / f"{self.balance_entry.name}.metadata.json"
        metadata = json.loads(metadata_path.read_bytes())
        metadata["retrieved_at_utc"] = "2026-11-20T18:00:00+00:00"
        metadata_path.write_bytes(json_bytes(metadata))
        with self.assertRaisesRegex(EIAInputError, "metadata differs from the frozen evidence"):
            build_eia_study(self.parents, self.output)
        self.assertFalse(self.output.exists())

    def test_invalid_selected_csv_and_workbook_times_fail_with_original_locators(self):
        balance = self.parents / self.balance_entry.name
        balance.write_bytes(BALANCE_HEADER + b"SWPP,01/01/2025 1:01:00 AM,8,7,invalid\r\n")
        self.sources[0] = self._save_metadata(self.balance_entry, balance)
        with self.assertRaises(EIAInputError) as bad_csv:
            build_eia_study(self.parents, self.output)
        self.assertEqual((bad_csv.exception.code, bad_csv.exception.locator),
                         ("timestamp_invalid", f"{self.balance_entry.name}:record:2"))
        self.sources[0] = self._make_parent(self.balance_entry)
        source = self.sources[4]
        path = self.parents / source.name
        self._workbook(path, source.authority, invalid_time=True)
        self.sources[4] = self._save_metadata(source, path)
        with self.assertRaises(EIAInputError) as bad_workbook:
            build_eia_study(self.parents, self.output)
        self.assertEqual((bad_workbook.exception.code, bad_workbook.exception.locator),
                         ("timestamp_invalid", "SWPP:Published Hourly Data!B4"))
        self.assertFalse(self.output.exists())

    def test_verifier_checks_stored_bytes_and_locator_semantics(self):
        build_eia_study(self.parents, self.output)
        source = self.balance_entry
        locator = self.output / source.locator_name
        original = locator.read_bytes()
        locator.write_bytes(original + b"changed")
        with self.assertRaisesRegex(EIAInputError, "Stored artifact bytes"):
            verify_eia_study(self.output)
        raw = gzip.decompress(original).replace(b"2,3,3,4\n", b"2,3,3,3\n")
        self._change_artifact(source, source.locator_name, raw)
        with self.assertRaisesRegex(EIAInputError, "line spans are incoherent"):
            verify_eia_study(self.output)

    def test_verifier_rejects_out_of_scope_values_even_with_updated_hashes(self):
        build_eia_study(self.parents, self.output)
        source = self.balance_entry
        raw = gzip.decompress((self.output / source.extract_name).read_bytes())
        for before, after in ((b"SWPP", b"OTHER"), (b"01/01/2025 1:00:00 AM", b"01/01/2025 12:00:00 AM")):
            with self.subTest(after=after):
                self._change_artifact(source, source.extract_name, raw.replace(before, after, 1))
                with self.assertRaisesRegex(EIAInputError, "outside the declared study scope"):
                    verify_eia_study(self.output)

    def test_commands_build_and_verify_from_explicit_directories(self):
        output = io.StringIO()
        call_command("build_eia_study", source_dir=str(self.parents), output_dir=str(self.output), stdout=output)
        verification = io.StringIO()
        call_command("verify_eia_study", package_dir=str(self.output), stdout=verification)
        self.assertEqual(output.getvalue(), verification.getvalue())
        with self.assertRaisesRegex(CommandError, "input_unreadable"):
            call_command("verify_eia_study", package_dir=str(self.root / "missing"), stdout=verification)


class FrozenStudyTests(SimpleTestCase):
    def test_authentic_frozen_package_reconciles_all_parent_counts(self):
        result = verify_eia_study(settings.BASE_DIR / STUDY_DIRECTORY)
        self.assertEqual(result["represented_balance_hours"], {
            "target": {"SWPP": 8760, "MISO": 8760, "ERCO": 8760},
            "warmup": {"SWPP": 744, "MISO": 744, "ERCO": 744},
        })
        counts = result["source_rows"]
        self.assertEqual([sum(counts[parent.name]["target"].values()) for parent in PARENTS],
                         [13030, 13233, 92652, 101453, 6, 5, 6])
        self.assertLess(result["package_bytes"], 50 * 1024 * 1024)
