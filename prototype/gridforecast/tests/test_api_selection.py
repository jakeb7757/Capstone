"""Tests for two-step explicit API selection review and application (ADR-0066)."""

import csv
from datetime import UTC, datetime, timedelta
import gzip
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.test import TestCase

from gridforecast import api_selection
from gridforecast.ingestion import eia_api, noaa_http
from gridforecast.ingestion.noaa_psv import psv_records
from gridforecast.ingestion.noaa_study import STATIONS_13, STUDY_DIRECTORY
from gridforecast.models import (
    DemandObservation,
    ImportRun,
    PreparationState,
    QualityIssue,
    SelectionDecision,
    SourceRecord,
    WeatherObservation,
    WeatherSelectionDecision,
)
from gridforecast.tests.test_eia_api import FakeResponse, FakeSession


_PSV_HEADER_CACHE = None


def _get_psv_header():
    global _PSV_HEADER_CACHE
    if _PSV_HEADER_CACHE is None:
        with gzip.open(settings.BASE_DIR / STUDY_DIRECTORY / "KOKC_2025.psv.gz", "rb") as stream:
            header_line = stream.readline()
        _PSV_HEADER_CACHE = next(psv_records(header_line, STATIONS_13[0].ghcnh_id))["header"]
    return _PSV_HEADER_CACHE


def build_synthetic_api_bundles(
    root_dir,
    *,
    start_dt,
    end_dt,
    authorities=("SWPP",),
    include_interchange=False,
    demand_overrides=None,
    forecast_overrides=None,
    weather_overrides=None,
    include_stale_run=None,
    include_rejected_demand=False,
    include_blank_demand=None,
    include_noaa_conflict=False,
    include_duplicate_demand=False,
):
    """Build deterministic offline EIA API v2 and NOAA HTTP bundles for testing (zero network)."""
    root = Path(root_dir)
    demand_overrides = demand_overrides or {}
    forecast_overrides = forecast_overrides or {}
    weather_overrides = weather_overrides or {}
    blank_set = set(include_blank_demand or ())
    total_hours = int((end_dt - start_dt).total_seconds() // 3600)
    instants = [start_dt + timedelta(hours=i) for i in range(total_hours)]

    region_rows = []
    fuel_rows = []
    interchange_rows = []
    base_mw = {"SWPP": 32000, "MISO": 68000, "ERCO": 52000}

    for auth in authorities:
        base = base_mw[auth]
        for idx, iv in enumerate(instants):
            period = (iv + timedelta(hours=1)).strftime("%Y-%m-%dT%H")
            diurnal = int(3000 * math.sin(2.0 * math.pi * (iv.hour - 6) / 24.0))
            d_val = base + diurnal + (idx % 17) * 53
            if include_stale_run and include_stale_run[0] <= iv < include_stale_run[1] and auth == "SWPP":
                d_val = include_stale_run[2]
            if (auth, iv) in demand_overrides:
                d_val = demand_overrides[(auth, iv)]
            df_val = d_val + 400 + (idx % 11) * 37
            if (auth, iv) in forecast_overrides:
                df_val = forecast_overrides[(auth, iv)]
            ng_val = d_val + 500
            ti_val = 500

            if (auth, iv) in blank_set:
                d_str = None
            elif include_rejected_demand and auth == authorities[0] and idx == 0:
                d_str = "32000.5"
            else:
                d_str = str(d_val)

            region_rows.append({
                "period": period, "respondent": auth, "type": "D",
                "value": d_str, "value-units": "megawatthours",
            })
            if include_duplicate_demand and auth == authorities[0] and idx == 0:
                region_rows.append({
                    "period": period, "respondent": auth, "type": "D",
                    "value": str(d_val + 99), "value-units": "megawatthours",
                })
            region_rows.append({
                "period": period, "respondent": auth, "type": "DF",
                "value": str(df_val), "value-units": "megawatthours",
            })
            region_rows.append({
                "period": period, "respondent": auth, "type": "NG",
                "value": str(ng_val), "value-units": "megawatthours",
            })
            region_rows.append({
                "period": period, "respondent": auth, "type": "TI",
                "value": str(ti_val), "value-units": "megawatthours",
            })
            fuel_rows.append({
                "period": period, "respondent": auth, "fueltype": "NG",
                "value": str(int(ng_val * 0.45)), "value-units": "megawatthours",
            })
            fuel_rows.append({
                "period": period, "respondent": auth, "fueltype": "WND",
                "value": str(int(ng_val * 0.25)), "value-units": "megawatthours",
            })
            if include_interchange:
                cp = "MISO" if auth != "MISO" else "SWPP"
                interchange_rows.append({
                    "period": period, "fromba": auth, "toba": cp,
                    "value": "125", "value-units": "megawatthours",
                })

    families = ("region", "fuel", "interchange") if include_interchange else ("region", "fuel")
    rows_by_family = {
        "region": region_rows,
        "fuel": fuel_rows,
        "interchange": interchange_rows,
    }

    def eia_handler(url, kwargs):
        params = dict(kwargs.get("params") or [])
        offset = int(params.get("offset", "0"))
        length = int(params.get("length", "5000"))
        if "region-data" in url:
            rows = rows_by_family["region"]
        elif "fuel-type-data" in url:
            rows = rows_by_family["fuel"]
        else:
            rows = rows_by_family["interchange"]
        page = rows[offset:offset + length]
        body = json.dumps({"response": {"total": str(len(rows)), "data": page}}).encode("utf-8")
        return FakeResponse(status_code=200, body=body, url=url)

    eia_dir = root / f"eia-{start_dt.strftime('%Y%m%d%H')}-{end_dt.strftime('%Y%m%d%H')}"
    eia_api.fetch_eia_api_bundle(
        start_utc=start_dt.strftime("%Y-%m-%dT%H:00:00Z"),
        end_utc=end_dt.strftime("%Y-%m-%dT%H:00:00Z"),
        authorities=authorities,
        families=families,
        output_dir=eia_dir,
        api_key="SYNTHETIC_TEST_KEY_NOT_REAL",
        session=FakeSession(eia_handler),
    )

    header = _get_psv_header()
    target_stations = [st for st in STATIONS_13 if st.authority in authorities]
    years = sorted({iv.year for iv in instants})
    station_by_icao = {st.icao: st for st in target_stations}

    def _psv_for(st, year):
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter="|", lineterminator="\n")
        writer.writerow(header)
        for idx, iv in enumerate(instants):
            if iv.year != year:
                continue
            temp_val = weather_overrides.get((st.icao, iv))
            if temp_val is None and (st.icao, iv) in weather_overrides:
                continue
            if temp_val is None:
                temp_val = f"{5.0 + 8.0 * math.sin(2.0 * math.pi * (iv.hour - 8) / 24.0) + (idx % 5) * 0.3:.1f}"
            row = dict.fromkeys(header, "")
            row.update({
                "STATION": st.ghcnh_id,
                "DATE": iv.strftime("%Y-%m-%dT%H:%M:00"),
                "Year": f"{iv.year:04d}",
                "Month": f"{iv.month:02d}",
                "Day": f"{iv.day:02d}",
                "Hour": f"{iv.hour:02d}",
                "Minute": "00",
                "temperature": str(temp_val),
                "temperature_Report_Type": "FM15",
                "temperature_Quality_Code": "1",
                "temperature_Source_Code": "SYNTH",
                "temperature_Source_Station_ID": st.icao,
            })
            writer.writerow([row[col] for col in header])
            if include_noaa_conflict and st.icao == target_stations[0].icao and idx == 0:
                row["temperature"] = "99.9" if str(temp_val) != "99.9" else "-5.0"
                writer.writerow([row[col] for col in header])
        return buf.getvalue().encode("utf-8")

    psv_cache = {(st.ghcnh_id, yr): _psv_for(st, yr) for st in target_stations for yr in years}
    homr_cache = {
        st.icao: json.dumps({
            "stationCollection": {
                "stations": [{
                    "ncdcStnId": st.homr_ncdc_station_id,
                    "identifiers": [
                        {"idType": "ICAO", "id": st.icao},
                        {"idType": "GHCNH", "id": st.ghcnh_id},
                    ],
                }]
            }
        }).encode("utf-8")
        for st in target_stations
    }

    def noaa_handler(url, kwargs):
        if "homr" in url:
            icao = url.rsplit(":", 1)[-1]
            return FakeResponse(status_code=200, body=homr_cache[icao], url=url)
        for st in target_stations:
            for yr in years:
                if f"GHCNh_{st.ghcnh_id}_{yr}.psv" in url:
                    return FakeResponse(status_code=200, body=psv_cache[st.ghcnh_id, yr], url=url)
        raise AssertionError(f"Unexpected NOAA URL: {url}")

    noaa_dir = root / f"noaa-{start_dt.strftime('%Y%m%d%H')}-{end_dt.strftime('%Y%m%d%H')}"
    noaa_http.fetch_noaa_http_bundle(
        start_utc=start_dt.strftime("%Y-%m-%dT%H:00:00Z"),
        end_utc=end_dt.strftime("%Y-%m-%dT%H:00:00Z"),
        stations=tuple(station_by_icao),
        output_dir=noaa_dir,
        session=FakeSession(noaa_handler),
    )
    return eia_dir, noaa_dir


class APISelectionTests(TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-api-sel-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.start = datetime(2026, 1, 1, 0, tzinfo=UTC)
        self.end = datetime(2026, 1, 1, 4, tzinfo=UTC)

    def _import_both(self, eia_dir, noaa_dir):
        eia_api.import_eia_api_bundle(eia_dir)
        noaa_http.import_noaa_http_bundle(noaa_dir)

    def test_five_state_classification_apply_and_idempotent_replay(self):
        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root,
            start_dt=self.start,
            end_dt=self.end,
            authorities=("SWPP",),
            include_interchange=True,
            include_blank_demand={("SWPP", self.start + timedelta(hours=2))},
            weather_overrides={("KOKC", self.start + timedelta(hours=1)): None},
        )
        self._import_both(eia_dir, noaa_dir)

        manifest_path = self.root / "approval.json"
        exported = api_selection.export_api_selection_manifest(
            manifest_path,
            start_utc=self.start,
            end_utc=self.end,
            authorities=("SWPP",),
        )
        eia_counts = exported["manifest"]["eia"]["counts"]
        self.assertEqual(eia_counts["reported_blank"], 1)
        self.assertEqual(eia_counts["unreviewed_or_blocked"], 0)
        self.assertEqual(eia_counts["rejected_candidate"], 0)
        self.assertEqual(exported["manifest"]["noaa"]["counts"]["excluded_no_reports"], 1)
        self.assertEqual(exported["manifest"]["noaa"]["counts"]["blocked"], 0)
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

        applied = api_selection.apply_api_selection_approval(
            manifest_path, reviewer="Test Reviewer", reason="Offline unit test approval",
        )
        self.assertFalse(applied["reused"])
        self.assertEqual(SelectionDecision.objects.count(), applied["eia"]["selected_keys"])
        self.assertEqual(WeatherSelectionDecision.objects.count(), applied["noaa"]["decision_slots"])

        replayed = api_selection.apply_api_selection_approval(
            manifest_path, reviewer="Test Reviewer", reason="Offline unit test approval",
        )
        self.assertTrue(replayed["reused"])
        self.assertEqual(SelectionDecision.objects.count(), applied["eia"]["selected_keys"])
        self.assertEqual(WeatherSelectionDecision.objects.count(), applied["noaa"]["decision_slots"])

    def test_blocks_on_duplicate_eia_and_rejected_eia_and_noaa_conflict(self):
        eia_dup, noaa_ok = build_synthetic_api_bundles(
            self.root / "dup",
            start_dt=self.start,
            end_dt=self.end,
            authorities=("SWPP",),
            include_duplicate_demand=True,
        )
        self._import_both(eia_dup, noaa_ok)
        dup_manifest = self.root / "dup.json"
        api_selection.export_api_selection_manifest(
            dup_manifest, start_utc=self.start, end_utc=self.end, authorities=("SWPP",),
        )
        with self.assertRaises(api_selection.APISelectionError) as err:
            api_selection.apply_api_selection_approval(dup_manifest, reviewer="R", reason="Reason")
        self.assertEqual(err.exception.code, "blocked_evidence")
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_blocks_on_rejected_candidate_and_noaa_conflict_and_manifest_tamper(self):
        eia_rej, noaa_conf = build_synthetic_api_bundles(
            self.root / "rej",
            start_dt=self.start,
            end_dt=self.end,
            authorities=("SWPP",),
            include_rejected_demand=True,
            include_noaa_conflict=True,
        )
        self._import_both(eia_rej, noaa_conf)
        mpath = self.root / "rej.json"
        res = api_selection.export_api_selection_manifest(
            mpath, start_utc=self.start, end_utc=self.end, authorities=("SWPP",),
        )
        self.assertEqual(res["manifest"]["eia"]["counts"]["rejected_candidate"], 1)
        self.assertEqual(res["manifest"]["noaa"]["counts"]["blocked"], 1)
        with self.assertRaises(api_selection.APISelectionError) as err:
            api_selection.apply_api_selection_approval(mpath, reviewer="R", reason="Reason")
        self.assertEqual(err.exception.code, "rejected_evidence")

    def test_manifest_digest_mismatch_fails_closed(self):
        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root / "tamper", start_dt=self.start, end_dt=self.end, authorities=("SWPP",),
        )
        self._import_both(eia_dir, noaa_dir)
        mpath = self.root / "tamper.json"
        res = api_selection.export_api_selection_manifest(
            mpath, start_utc=self.start, end_utc=self.end, authorities=("SWPP",),
        )
        tampered = dict(res["manifest"])
        tampered["eia"] = {**tampered["eia"], "evidence_sha256": "0" * 64}
        mpath.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(api_selection.APISelectionError) as err:
            api_selection.apply_api_selection_approval(mpath, reviewer="R", reason="Reason")
        self.assertEqual(err.exception.code, "manifest_mismatch")

    def test_rejects_prepared_study_database(self):
        from gridforecast.ingestion.identity import configuration_identity

        now = datetime.now(UTC)
        snap = {"k": "v"}
        cfg = {"c": "v"}
        PreparationState.objects.create(
            sequence=1,
            status=PreparationState.Status.IN_PROGRESS,
            stage="import_study_demand",
            snapshot_evidence=snap,
            snapshot_sha256=configuration_identity(snap)[1],
            configuration=cfg,
            configuration_sha256=configuration_identity(cfg)[1],
            started_at=now,
        )
        with self.assertRaises(api_selection.APISelectionError) as err:
            api_selection.inspect_api_selection(
                start_utc=self.start, end_utc=self.end, authorities=("SWPP",),
            )
        self.assertEqual(err.exception.code, "prepared_study_database")
