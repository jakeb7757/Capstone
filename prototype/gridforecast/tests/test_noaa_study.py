"""Synthetic contract/failure tests plus offline verification of the frozen 2024-2025 NOAA study package."""

import csv
from dataclasses import replace
from datetime import UTC, datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone

from gridforecast.ingestion import noaa_study, noaa_study_import
from gridforecast.ingestion.noaa_psv import (
    PROJECTED_FIELDS_13, NOAAInputError, compressed, identity, json_bytes, parse_json, psv_records,
)
from gridforecast.ingestion.noaa_study import (
    MANIFEST_NAME, PSV_SOURCES_26, STATIONS_13, STUDY_DIRECTORY, _iter_study_psv, build_noaa_study, read_noaa_study,
    verify_noaa_study,
)
from gridforecast.ingestion.noaa_study_import import (
    DEVELOPMENT_PARSERS, import_noaa_study, verify_noaa_study_import,
)
from gridforecast.models import (
    ImportRun, SourceArtifact, SourceRecord, SourceRetrieval, WeatherObservation, WeatherSelectionDecision, WeatherStation,
)


class StudyNOAAFixtures:
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-noaa-study-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.psv_dir = self.root / "psvs"
        self.homr_dir = self.root / "homrs"
        self.output = self.root / "noaa-2025"
        self.psv_dir.mkdir()
        self.homr_dir.mkdir()
        with gzip.open(settings.BASE_DIR / STUDY_DIRECTORY / "KOKC_2025.psv.gz", "rb") as stream:
            header_line = stream.readline()
        self.header = next(psv_records(header_line, STATIONS_13[0].ghcnh_id))["header"]
        self.patched_stations = []
        self.patched_psvs = []
        self.build_inputs()

    def _default_row(self, station, year, updates):
        row = dict.fromkeys(self.header, "")
        if year == 2024:
            base = {"DATE": "2024-12-01T00:00:00", "Year": "2024", "Month": "12", "Day": "01", "Hour": "00", "Minute": "00"}
        else:
            base = {"DATE": "2025-07-07T00:00:00", "Year": "2025", "Month": "07", "Day": "07", "Hour": "00", "Minute": "00"}
        row.update({
            "STATION": station.ghcnh_id,
            **base,
            "temperature": "21.5",
            "temperature_Report_Type": "FM15",
            "temperature_Quality_Code": "1",
            "temperature_Source_Code": "SYNTH",
            "temperature_Source_Station_ID": station.icao,
        })
        self.assertTrue(set(updates) <= set(self.header))
        row.update(updates)
        return [row[col] for col in self.header]

    def build_inputs(self, *, psv_overrides=None, newline="\n", bom=False):
        patched_stations = []
        for st in STATIONS_13:
            homr_raw = json_bytes({
                "stationCollection": {
                    "stations": [{
                        "ncdcStnId": st.homr_ncdc_station_id,
                        "identifiers": [{"idType": "ICAO", "id": st.icao}, {"idType": "GHCNH", "id": st.ghcnh_id}],
                    }],
                },
            })
            (self.homr_dir / st.homr_source_name).write_bytes(homr_raw)
            ret = json_bytes({
                "schema": "gridforecast-noaa-acquisition-v1",
                "source_url": f"https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:{st.icao}",
                "final_url": f"https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:{st.icao}",
                "requested_at_utc": "2026-11-20T00:00:00+00:00",
                "completed_at_utc": "2026-11-20T00:00:01+00:00",
                "product": "NOAA HOMR station identity response",
                "station": st.ghcnh_id,
                "icao": st.icao,
                "http_status": 200,
                "http_headers": {"Content-Type": "application/json"},
                **identity(homr_raw),
            })
            (self.homr_dir / f"{st.homr_source_name}.retrieval.json").write_bytes(ret)
            patched_stations.append(replace(
                st,
                homr_sha256=identity(homr_raw)["sha256"],
                homr_byte_size=len(homr_raw),
                homr_retrieval_sha256=identity(ret)["sha256"],
            ))

        patched_psvs = []
        station_by_icao = {s.icao: s for s in patched_stations}
        for src in PSV_SOURCES_26:
            st = station_by_icao[src.icao]
            if psv_overrides and (src.icao, src.year) in psv_overrides:
                rows_spec = psv_overrides[(src.icao, src.year)]
            elif src.year == 2024:
                rows_spec = [
                    {"DATE": "2024-11-30T23:55:00", "Year": "2024", "Month": "11", "Day": "30", "Hour": "23", "Minute": "55"},
                    {},
                ]
            else:
                rows_spec = [{}, {"Minute": "52", "DATE": "2025-07-07T00:52:00", "temperature": "22.0"}]
            stream = io.StringIO(newline="")
            writer = csv.writer(stream, delimiter="|", lineterminator=newline)
            writer.writerow(self.header)
            for updates in rows_spec:
                writer.writerow(self._default_row(st, src.year, updates))
            raw_psv = (b"\xef\xbb\xbf" if bom else b"") + stream.getvalue().encode("utf-8")
            (self.psv_dir / src.parent_name).write_bytes(raw_psv)
            meta = json_bytes({
                "url": src.url,
                "retrieved_at_utc": "2026-10-27T13:03:04+00:00",
                "http_status": 200,
                "headers": {
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(len(raw_psv)),
                    "Retry-After": None,
                },
                "bytes": len(raw_psv),
                "sha256": identity(raw_psv)["sha256"],
            })
            (self.psv_dir / f"{src.parent_name}.metadata.json").write_bytes(meta)
            patched_psvs.append(replace(
                src,
                parent_sha256=identity(raw_psv)["sha256"],
                parent_byte_size=len(raw_psv),
                metadata_sha256=identity(meta)["sha256"],
            ))

        self.patched_stations = tuple(patched_stations)
        self.patched_psvs = tuple(patched_psvs)
        self.enterContext(patch("gridforecast.ingestion.noaa_study.STATIONS_13", self.patched_stations))
        self.enterContext(patch("gridforecast.ingestion.noaa_study.PSV_SOURCES_26", self.patched_psvs))

    def build_pkg(self):
        return build_noaa_study(self.psv_dir, (self.homr_dir,), self.output)


class StudyNOAAPackageTests(StudyNOAAFixtures, SimpleTestCase):
    def test_build_preserves_year_edges_spans_raw_sha256_and_idempotency(self):
        self.build_inputs(
            psv_overrides={
                ("KOKC", 2024): [
                    {"DATE": "2024-11-30T23:55:00", "Year": "2024", "Month": "11", "Day": "30", "Hour": "23", "Minute": "55"},
                    {"Station_name": 'quoted | pipe\nline2'},
                ],
                ("KOKC", 2025): [{}, {"Minute": "52", "DATE": "2025-07-07T00:52:00", "temperature": ""}],
            },
            newline="\r\n",
            bom=True,
        )
        summary = self.build_pkg()
        self.assertEqual(summary["warmup_rows"], 13)
        self.assertEqual(summary["target_rows"], 26)
        self.assertEqual(summary["total_rows"], 39)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.assertEqual(len(before), 68)
        self.assertEqual(self.build_pkg(), summary)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

        _, sources = read_noaa_study(self.output)
        kokc_2024 = sources[0]
        self.assertEqual(len(kokc_2024.rows), 1)
        row = kokc_2024.rows[0]
        self.assertEqual(set(row.payload), set(PROJECTED_FIELDS_13))
        self.assertEqual(
            (row.original_locator["parent_record"], row.original_locator["physical_start"],
             row.original_locator["physical_end"], row.original_locator["extract_record"]),
            ("3", "3", "4", "2"),
        )
        raw_extract = gzip.decompress((self.output / "KOKC_2024.psv.gz").read_bytes())
        extracted_row_bytes = next(r["raw"] for r in _iter_study_psv(raw_extract, kokc_2024.station.ghcnh_id, 2024) if "raw" in r)
        self.assertEqual(row.original_locator["raw_sha256"], hashlib.sha256(extracted_row_bytes).hexdigest())

    def test_rejects_bad_header_year_station_date_and_changed_parent(self):
        self.build_inputs(psv_overrides={("KOKC", 2024): [{"Month": "02", "Day": "30", "DATE": "2024-02-30T00:00:00"}]})
        with self.assertRaises(NOAAInputError) as err:
            self.build_pkg()
        self.assertEqual(err.exception.code, "timestamp_invalid")
        self.assertFalse(self.output.exists())

        self.build_inputs(psv_overrides={("KICT", 2025): [{"Year": "2024", "DATE": "2024-07-07T00:00:00"}]})
        with self.assertRaises(NOAAInputError) as err:
            self.build_pkg()
        self.assertEqual(err.exception.code, "timestamp_invalid")

        self.build_inputs(psv_overrides={("KOMA", 2025): [{"STATION": "WRONG"}]})
        with self.assertRaises(NOAAInputError) as err:
            self.build_pkg()
        self.assertEqual(err.exception.code, "station_invalid")

        self.build_inputs()
        bad_psv = self.psv_dir / self.patched_psvs[0].parent_name
        bad_psv.write_bytes(bad_psv.read_bytes() + b"x")
        with self.assertRaises(NOAAInputError) as err:
            self.build_pkg()
        self.assertEqual(err.exception.code, "hash_mismatch")

    def test_rejects_undeclared_file_bad_locator_span_and_conflicting_output(self):
        self.build_pkg()
        extra = self.output / "extra.txt"
        extra.write_text("x", encoding="utf-8")
        with self.assertRaises(NOAAInputError) as err:
            verify_noaa_study(self.output)
        self.assertEqual(err.exception.code, "file_membership")
        extra.unlink()

        manifest_path = self.output / MANIFEST_NAME
        manifest = parse_json(manifest_path.read_bytes())
        bad_loc = compressed(b"extract_record,parent_record,physical_start,physical_end\n2,1,2,2\n")
        (self.output / "KOKC_2024.locators.csv.gz").write_bytes(bad_loc)
        psv_name = self.patched_psvs[0].parent_name
        manifest["psvs"][psv_name]["artifacts"]["KOKC_2024.locators.csv.gz"] = {
            "stored": identity(bad_loc),
            "decoded": identity(gzip.decompress(bad_loc)),
        }
        manifest_path.write_bytes(json_bytes(manifest))
        with self.assertRaises(NOAAInputError) as err:
            verify_noaa_study(self.output)
        self.assertEqual(err.exception.code, "record_mapping")

        (self.output / "KOKC_2024.psv.gz").write_bytes(b"corrupt")
        with self.assertRaises(NOAAInputError) as err:
            self.build_pkg()
        self.assertEqual(err.exception.code, "output_conflict")

    def test_cli_build_and_verify_commands(self):
        out = io.StringIO()
        call_command(
            "build_noaa_study",
            psv_dir=str(self.psv_dir),
            homr_dir=[str(self.homr_dir)],
            output_dir=str(self.output),
            stdout=out,
        )
        self.assertEqual(json.loads(out.getvalue())["total_rows"], 39)
        verify_out = io.StringIO()
        call_command("verify_noaa_study", package_dir=str(self.output), stdout=verify_out)
        self.assertEqual(json.loads(verify_out.getvalue())["station_count"], 13)
        with self.assertRaises(CommandError):
            call_command("verify_noaa_study", package_dir=str(self.root / "missing"))


class StudyNOAAImportTests(StudyNOAAFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.build_inputs(
            psv_overrides={
                ("KOKC", 2025): [
                    {"temperature": "21.5"},
                    {"temperature": "22.0", "Minute": "00"},
                    {"temperature": "", "Minute": "15", "DATE": "2025-07-07T00:15:00"},
                    {"temperature": "bad", "Minute": "20", "DATE": "2025-07-07T00:20:00"},
                    {"temperature": "21.71", "Minute": "25", "DATE": "2025-07-07T00:25:00"},
                    {"temperature": "922337203685477580.8", "Minute": "30", "DATE": "2025-07-07T00:30:00"},
                ],
            },
        )
        self.build_pkg()

    def test_cold_import_13_field_payload_full_clean_and_exact_replay(self):
        first = import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertTrue(first["complete"])
        self.assertFalse(first["reused"])
        self.assertEqual(first["station_runs"], 26)
        self.assertEqual(first["total_rows"], 43)
        self.assertEqual((WeatherStation.objects.count(), ImportRun.objects.count(), WeatherObservation.objects.count()), (13, 26, 43))
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

        for obs in WeatherObservation.objects.select_related("station", "source_record")[:10]:
            obs.full_clean()
            obs.source_record.full_clean()
            self.assertEqual(set(obs.source_record.raw_payload), set(PROJECTED_FIELDS_13))
            self.assertRegex(obs.source_record.original_locator["raw_sha256"], r"^[0-9a-f]{64}$")

        kokc_2025 = next(r for r in first["runs"] if r["icao"] == "KOKC" and r["year"] == 2025)
        self.assertEqual(kokc_2025["numeric_counts"], {
            "valid": 2, "missing": 1, "invalid_numeric": 1, "unsupported_precision": 1, "out_of_range": 1,
        })
        self.assertEqual(kokc_2025["duplicate_key_count"], 1)
        self.assertEqual(kokc_2025["conflicting_key_count"], 1)

        runs_before = list(ImportRun.objects.order_by("pk").values())
        obs_before = list(WeatherObservation.objects.order_by("pk").values())
        second = import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertTrue(second["reused"])
        self.assertEqual(list(ImportRun.objects.order_by("pk").values()), runs_before)
        self.assertEqual(list(WeatherObservation.objects.order_by("pk").values()), obs_before)

        package, sources = read_noaa_study(self.output)
        verified_runs, _, verified_report = verify_noaa_study_import(package, sources, directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(len(verified_runs), 26)
        self.assertTrue(verified_report["reused"])

    def test_guards_dev_db_outer_tx_incomplete_cohort_and_rollback(self):
        with transaction.atomic(), self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "outer_transaction")

        art = SourceArtifact.objects.create(sha256="a" * 64, byte_size=10)
        dev_run = ImportRun.objects.create(
            artifact=art, parser_name=DEVELOPMENT_PARSERS[0], parser_version="1",
            configuration={}, configuration_sha256="b" * 64, started_at=timezone.now(),
        )
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "development_database")
        dev_run.delete()
        art.delete()

        package, sources = read_noaa_study(self.output)
        with patch.object(noaa_study_import, "_load_or_verify_run", side_effect=RuntimeError("sensitive detail")):
            with self.assertRaises(NOAAInputError) as err:
                import_noaa_study(self.output, base_dir=settings.BASE_DIR)
            self.assertEqual(err.exception.code, "load_error")
        self.assertEqual(ImportRun.objects.filter(status=ImportRun.Status.FAILED).count(), 26)
        self.assertEqual((WeatherStation.objects.count(), SourceRecord.objects.count(), WeatherObservation.objects.count()), (0, 0, 0))
        for run in ImportRun.objects.all():
            self.assertNotIn("sensitive", str(run.validation_summary))
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "import_not_reusable")
        ImportRun.objects.update(status=ImportRun.Status.SUCCEEDED)
        ImportRun.objects.first().delete()
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "incomplete_cohort")

    def test_replay_detects_corruption_and_cli_import(self):
        out = io.StringIO()
        call_command("import_noaa_study", package_dir=str(self.output), stdout=out)
        self.assertFalse(json.loads(out.getvalue())["reused"])

        rec = SourceRecord.objects.first()
        old_payload = rec.raw_payload
        SourceRecord.objects.filter(pk=rec.pk).update(raw_payload={"corrupt": "1"})
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "reuse_corrupt")
        SourceRecord.objects.filter(pk=rec.pk).update(raw_payload=old_payload)

        obs = WeatherObservation.objects.first()
        old_temp = obs.temperature_tenths_c
        WeatherObservation.objects.filter(pk=obs.pk).update(temperature_tenths_c=999)
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "reuse_corrupt")
        WeatherObservation.objects.filter(pk=obs.pk).update(temperature_tenths_c=old_temp)

        run = ImportRun.objects.first()
        old_summary = run.validation_summary
        ImportRun.objects.filter(pk=run.pk).update(validation_summary={})
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "reuse_corrupt")
        ImportRun.objects.filter(pk=run.pk).update(validation_summary=old_summary)

        WeatherObservation.objects.filter(pk=obs.pk).delete()
        with self.assertRaises(NOAAInputError) as err:
            import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "reuse_corrupt")


class AuthenticStudyNOAAPackageTests(SimpleTestCase):
    def test_committed_noaa_study_package_offline_and_anchors(self):
        directory = settings.BASE_DIR / STUDY_DIRECTORY
        summary = verify_noaa_study(directory)
        self.assertEqual(summary["station_count"], 13)
        self.assertEqual(summary["psv_count"], 26)
        self.assertEqual((summary["warmup_rows"], summary["target_rows"], summary["total_rows"]), (15342, 169465, 184807))

        out = io.StringIO()
        call_command("verify_noaa_study", stdout=out)
        self.assertEqual(json.loads(out.getvalue())["manifest_sha256"], summary["manifest_sha256"])

        _, sources = read_noaa_study(directory)
        kokc_2025 = next(s for s in sources if s.station.icao == "KOKC" and s.source.year == 2025)
        self.assertEqual(len(kokc_2025.rows), 13196)
        anchor = next(r for r in kokc_2025.rows if r.locator == "ghcnh-psv-v1:USW00013967:2025:parent-record:7026")
        self.assertEqual(anchor.instant, datetime(2025, 7, 7, 0, 52, tzinfo=UTC))
        self.assertEqual((anchor.payload["temperature"], anchor.payload["temperature_Report_Type"]), ("27.8", "FM15"))
        self.assertEqual(len(anchor.payload), 13)
        self.assertEqual(
            anchor.original_locator["raw_sha256"],
            "969ccc9e785f528900a97f938a3396f152a15503d8e783686754d0ab5dfe0afa",
        )
