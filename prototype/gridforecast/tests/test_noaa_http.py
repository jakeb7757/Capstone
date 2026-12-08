"""Tests for official NOAA NCEI GHCNh/HOMR HTTPS fetch, verification, and offline import (ADR-0063)."""

import csv
from datetime import UTC, datetime
import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TestCase

from gridforecast.ingestion import noaa_http
from gridforecast.ingestion.noaa_psv import (
    NOAAInputError,
    PROJECTED_FIELDS_13,
    psv_records,
)
from gridforecast.ingestion.noaa_study import STATIONS_13, STUDY_DIRECTORY
from gridforecast.models import (
    ImportRun,
    PreparationState,
    SourceArtifact,
    SourceRecord,
    SourceRetrieval,
    WeatherObservation,
    WeatherSelectionDecision,
    WeatherStation,
)
from gridforecast.tests.test_eia_api import FakeResponse, FakeSession


class NOAAHttpBundleAndImportTests(TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-noaa-http-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with gzip.open(settings.BASE_DIR / STUDY_DIRECTORY / "KOKC_2025.psv.gz", "rb") as stream:
            header_line = stream.readline()
        self.header = next(psv_records(header_line, STATIONS_13[0].ghcnh_id))["header"]
        self.kokc = STATIONS_13[0]

    def _psv_bytes(self, station, year, rows):
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter="|", lineterminator="\n")
        writer.writerow(self.header)
        for updates in rows:
            row = dict.fromkeys(self.header, "")
            row.update({
                "STATION": station.ghcnh_id,
                "temperature_Report_Type": "FM15",
                "temperature_Quality_Code": "1",
                "temperature_Source_Code": "SYNTH",
                "temperature_Source_Station_ID": station.icao,
            })
            row.update(updates)
            writer.writerow([row[col] for col in self.header])
        return buf.getvalue().encode("utf-8")

    def _homr_bytes(self, station, *, ambiguous=False):
        stations_list = [{
            "ncdcStnId": station.homr_ncdc_station_id,
            "identifiers": [{"idType": "ICAO", "id": station.icao}, {"idType": "GHCNH", "id": station.ghcnh_id}],
        }]
        if ambiguous:
            stations_list.append(stations_list[0])
        return json.dumps({"stationCollection": {"stations": stations_list}}).encode("utf-8")

    def _multi_year_handler(self, *, redirect_same_host=False, redirect_evil_host=False, ambiguous_homr=False):
        psv_2025 = self._psv_bytes(
            self.kokc,
            2025,
            [
                {"DATE": "2025-12-31T22:00:00", "Year": "2025", "Month": "12", "Day": "31", "Hour": "22", "Minute": "00", "temperature": "10.0"},
                {"DATE": "2025-12-31T23:00:00", "Year": "2025", "Month": "12", "Day": "31", "Hour": "23", "Minute": "00", "temperature": "21.5"},
            ],
        )
        psv_2026 = self._psv_bytes(
            self.kokc,
            2026,
            [
                {"DATE": "2026-01-01T00:00:00", "Year": "2026", "Month": "01", "Day": "01", "Hour": "00", "Minute": "00", "temperature": ""},
                {"DATE": "2026-01-01T01:00:00", "Year": "2026", "Month": "01", "Day": "01", "Hour": "01", "Minute": "00", "temperature": "-1.2"},
                {"DATE": "2026-01-01T02:00:00", "Year": "2026", "Month": "01", "Day": "01", "Hour": "02", "Minute": "00", "temperature": "5.0"},
            ],
        )
        homr_body = self._homr_bytes(self.kokc, ambiguous=ambiguous_homr)

        def handler(url, kwargs):
            self.assertTrue(kwargs["verify"])
            if "homr" in url:
                if redirect_evil_host:
                    return FakeResponse(status_code=302, headers={"Location": "https://evil.example.com/homr"}, url=url)
                if redirect_same_host and "redirected=1" not in url:
                    return FakeResponse(
                        status_code=302,
                        headers={"Location": f"https://ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:{self.kokc.icao}&redirected=1"},
                        url=url,
                    )
                return FakeResponse(status_code=200, body=homr_body, url=url)
            if f"GHCNh_{self.kokc.ghcnh_id}_2025.psv" in url:
                return FakeResponse(status_code=200, body=psv_2025, url=url)
            if f"GHCNh_{self.kokc.ghcnh_id}_2026.psv" in url:
                return FakeResponse(status_code=200, body=psv_2026, url=url)
            raise AssertionError(f"Unexpected URL: {url}")

        return handler

    def test_fetch_verify_import_and_idempotent_replay_across_year_boundary(self):
        bundle_dir = self.root / "noaa-http"
        session = FakeSession(self._multi_year_handler(redirect_same_host=True))
        fetch_summary = noaa_http.fetch_noaa_http_bundle(
            start_utc="2025-12-31T23:00:00Z",
            end_utc="2026-01-01T02:00:00Z",
            stations=("KOKC",),
            output_dir=bundle_dir,
            session=session,
            sleep_fn=lambda _d: None,
        )
        self.assertEqual(fetch_summary["station_count"], 1)
        self.assertEqual(fetch_summary["psv_count"], 2)
        self.assertEqual(fetch_summary["total_in_window_rows"], 3)

        # Exclusive directory check.
        with self.assertRaises(NOAAInputError) as dup_err:
            noaa_http.fetch_noaa_http_bundle(
                start_utc="2025-12-31T23:00:00Z",
                end_utc="2026-01-01T02:00:00Z",
                stations=("KOKC",),
                output_dir=bundle_dir,
                session=session,
            )
        self.assertEqual(dup_err.exception.code, "output_exists")

        first = noaa_http.import_noaa_http_bundle(bundle_dir, base_dir=self.root)
        self.assertFalse(first["reused"])
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)
        self.assertEqual(WeatherStation.objects.get().ghcnh_id, self.kokc.ghcnh_id)
        self.assertEqual(ImportRun.objects.filter(parser_name="noaa-ghcnh-http-v1").count(), 2)
        self.assertEqual(SourceRecord.objects.count(), 3)
        self.assertEqual(WeatherObservation.objects.count(), 3)

        temps = list(
            WeatherObservation.objects.order_by("observed_at_utc").values_list("observed_at_utc", "temperature_tenths_c")
        )
        self.assertEqual(
            temps,
            [
                (datetime(2025, 12, 31, 23, tzinfo=UTC), 215),
                (datetime(2026, 1, 1, 0, tzinfo=UTC), None),
                (datetime(2026, 1, 1, 1, tzinfo=UTC), -12),
            ],
        )

        for model in (SourceArtifact, SourceRetrieval, ImportRun, SourceRecord, WeatherStation, WeatherObservation):
            for obj in model.objects.all():
                obj.full_clean()
        for record in SourceRecord.objects.all():
            self.assertEqual(set(record.raw_payload), set(PROJECTED_FIELDS_13))
            self.assertIn("raw_sha256", record.original_locator)

        # Idempotent replay performs zero writes.
        obs_before = WeatherObservation.objects.count()
        replay = noaa_http.import_noaa_http_bundle(bundle_dir, base_dir=self.root)
        self.assertTrue(replay["reused"])
        self.assertEqual(WeatherObservation.objects.count(), obs_before)
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

    def test_rejects_cross_host_redirect_ambiguous_homr_and_tampered_bundle(self):
        with self.assertRaises(NOAAInputError) as redir_err:
            noaa_http.fetch_noaa_http_bundle(
                start_utc="2025-12-31T23:00:00Z",
                end_utc="2026-01-01T01:00:00Z",
                stations=("KOKC",),
                output_dir=self.root / "bad-redir",
                session=FakeSession(self._multi_year_handler(redirect_evil_host=True)),
            )
        self.assertEqual(redir_err.exception.code, "disallowed_url")

        with self.assertRaises(NOAAInputError) as homr_err:
            noaa_http.fetch_noaa_http_bundle(
                start_utc="2025-12-31T23:00:00Z",
                end_utc="2026-01-01T01:00:00Z",
                stations=("KOKC",),
                output_dir=self.root / "bad-homr",
                session=FakeSession(self._multi_year_handler(ambiguous_homr=True)),
            )
        self.assertEqual(homr_err.exception.code, "mapping_invalid")

        bundle_dir = self.root / "tamper-bundle"
        noaa_http.fetch_noaa_http_bundle(
            start_utc="2025-12-31T23:00:00Z",
            end_utc="2026-01-01T01:00:00Z",
            stations=("KOKC",),
            output_dir=bundle_dir,
            session=FakeSession(self._multi_year_handler()),
        )
        (bundle_dir / "KOKC_2025.psv.gz").write_bytes(b"corrupt")
        with self.assertRaises(NOAAInputError) as hash_err:
            noaa_http.verify_noaa_http_bundle(bundle_dir)
        self.assertEqual(hash_err.exception.code, "hash_mismatch")

    def test_cli_commands_and_database_guards(self):
        bundle_dir = self.root / "cli-noaa"
        with patch(
            "gridforecast.ingestion.http_client.requests.Session",
            return_value=FakeSession(self._multi_year_handler()),
        ):
            call_command(
                "fetch_noaa_ghcnh",
                "--start-utc",
                "2025-12-31T23:00:00Z",
                "--end-utc",
                "2026-01-01T01:00:00Z",
                "--stations",
                "KOKC",
                "--output-dir",
                str(bundle_dir),
                stdout=io.StringIO(),
            )

        PreparationState.objects.create(
            sequence=1,
            status=PreparationState.Status.IN_PROGRESS,
            stage="import_noaa_study",
            snapshot_sha256="a" * 64,
            configuration_sha256="b" * 64,
            snapshot_evidence={},
            configuration={},
            started_at=datetime(2026, 12, 8, tzinfo=UTC),
        )
        with self.assertRaises(CommandError) as prep_err:
            call_command("import_noaa_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertIn("prepared_study_database", str(prep_err.exception))
        PreparationState.objects.all().delete()

        art = SourceArtifact.objects.create(sha256="c" * 64, byte_size=1)
        ImportRun.objects.create(
            artifact=art,
            parser_name="noaa-ghcnh-station-slice",
            parser_version="1",
            configuration_sha256="d" * 64,
            status=ImportRun.Status.SUCCEEDED,
            started_at=datetime(2026, 12, 8, tzinfo=UTC),
            finished_at=datetime(2026, 12, 8, tzinfo=UTC),
        )
        with self.assertRaises(CommandError) as dev_err:
            call_command("import_noaa_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertIn("development_database", str(dev_err.exception))
        ImportRun.objects.all().delete()

        call_command("import_noaa_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertEqual(WeatherObservation.objects.count(), 2)
