"""Tests for full-study 2025 three-authority reliability persistence and queries (ADR-0057)."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
import io
import json
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from gridforecast import study_reliability as sr
from gridforecast.ingestion.eia_study import AUTHORITIES, TARGET_END, TARGET_START
from gridforecast.ingestion.eia_study_demand import PARSER_NAME as STUDY_DEMAND_PARSER
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.ingestion.noaa_study_import import PARSER_NAME as STUDY_NOAA_PARSER
from gridforecast.models import (
    AnalysisHour, AnalysisRun, Authority, AuthorityHour, AuthorityWeatherHour, DemandObservation,
    ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition,
    SourceArtifact, SourceRecord, WeatherObservation, WeatherProxyDefinition, WeatherProxyMembership,
    WeatherProxyRun, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.models.analysis import classify_hour_calendar, classify_temp_regime
from gridforecast.study_reliability import AnalysisError
from gridforecast.weather_proxies import STUDY_ALGORITHM as WEATHER_ALGORITHM, STUDY_PROXY_SPECS, proxy_value


class ExactStudyMetricAndClassificationTests(SimpleTestCase):
    def test_summarize_pairs_from_sums_exact_fractions_and_special_cases(self):
        self.assertEqual(
            sr.summarize_pairs_from_sums(0, 0, 0, 0),
            {
                "count": 0,
                "error_sum_mw": 0,
                "absolute_error_sum_mw": 0,
                "absolute_actual_sum_mw": 0,
                "mae_mw": None,
                "bias_mw": None,
                "wape_percent": None,
                "metric_reason": "no_eligible_pairs",
                "wape_reason": "no_eligible_pairs",
            },
        )
        zero_denom = sr.summarize_pairs_from_sums(2, 5, 15, 0)
        self.assertEqual(zero_denom["mae_mw"], {"numerator": 15, "denominator": 2})
        self.assertEqual(zero_denom["bias_mw"], {"numerator": 5, "denominator": 2})
        self.assertIsNone(zero_denom["wape_percent"])
        self.assertEqual(zero_denom["metric_reason"], "")
        self.assertEqual(zero_denom["wape_reason"], "zero_actual_denominator")

        # Hand check: actuals [-100, 200], forecasts [-100, 220] -> errors [0, +20]
        normal = sr.summarize_pairs_from_sums(2, 20, 20, 300)
        self.assertEqual(normal["mae_mw"], {"numerator": 20, "denominator": 2})
        self.assertEqual(normal["bias_mw"], {"numerator": 20, "denominator": 2})
        self.assertEqual(normal["wape_percent"], {"numerator": 2000, "denominator": 300})
        self.assertEqual(normal["metric_reason"], "")
        self.assertEqual(normal["wape_reason"], "")

        exact_zero = sr.summarize_pairs_from_sums(3, 0, 0, 500)
        self.assertEqual(exact_zero["mae_mw"], {"numerator": 0, "denominator": 3})
        self.assertEqual(exact_zero["bias_mw"], {"numerator": 0, "denominator": 3})
        self.assertEqual(exact_zero["wape_percent"], {"numerator": 0, "denominator": 500})

    def test_exact_gate_evaluates_rational_thresholds_without_floats(self):
        self.assertTrue(sr.exact_gate(9900, 10000, 99)["passed"])
        self.assertFalse(sr.exact_gate(9899, 10000, 99)["passed"])
        gate = sr.exact_gate(696, 744, 95)
        self.assertFalse(gate["passed"])
        self.assertEqual(gate["coverage_percent"], {"numerator": 69600, "denominator": 744})
        self.assertEqual(gate["missing"], 48)
        empty = sr.exact_gate(0, 0, 95)
        self.assertFalse(empty["passed"])
        self.assertIsNone(empty["coverage_percent"])

    def test_classify_temp_regime_all_boundaries_and_missing(self):
        cases = [
            (None, None, "missing"),
            (-1, 10, "freezing"),
            (0, 10, "cool"),
            (99, 10, "cool"),
            (100, 10, "mild"),
            (179, 10, "mild"),
            (539, 30, "mild"),   # 17.966... C < 18 C
            (540, 30, "warm"),   # 18.0 C >= 18 C
            (180, 10, "warm"),
            (279, 10, "warm"),
            (280, 10, "hot"),
            (415, 10, "hot"),
        ]
        for num, den, expected in cases:
            with self.subTest(num=num, den=den):
                self.assertEqual(classify_temp_regime(num, den), expected)

    def test_classify_hour_calendar_dst_fixed_est_year_edge_and_seasons(self):
        swpp = Authority(code="SWPP", name="SWPP", operating_clock=Authority.OperatingClock.CENTRAL)
        miso = Authority(code="MISO", name="MISO", operating_clock=Authority.OperatingClock.FIXED_EST)

        # UTC year boundary: 2025-01-01T00:00Z belongs to 2025-01 / winter, local_date 2024-12-31.
        jan1 = datetime(2025, 1, 1, 0, tzinfo=UTC)
        self.assertEqual(
            classify_hour_calendar(jan1, swpp),
            {"utc_month": "2025-01", "season": "winter", "local_date": date(2024, 12, 31), "local_hour": 18, "local_fold": 0},
        )
        self.assertEqual(
            classify_hour_calendar(jan1, miso),
            {"utc_month": "2025-01", "season": "winter", "local_date": date(2024, 12, 31), "local_hour": 19, "local_fold": 0},
        )

        # Central Spring Forward (2025-03-09): 07Z -> 01:00 CST, 08Z -> 03:00 CDT (23 local hours).
        self.assertEqual(classify_hour_calendar(datetime(2025, 3, 9, 7, tzinfo=UTC), swpp)["local_hour"], 1)
        self.assertEqual(classify_hour_calendar(datetime(2025, 3, 9, 8, tzinfo=UTC), swpp)["local_hour"], 3)
        mar9_swpp = [
            classify_hour_calendar(datetime(2025, 3, 9, 6, tzinfo=UTC) + timedelta(hours=i), swpp)
            for i in range(23)
        ]
        self.assertTrue(all(c["local_date"] == date(2025, 3, 9) for c in mar9_swpp))
        self.assertEqual([c["local_hour"] for c in mar9_swpp], [0, 1, *range(3, 24)])

        # Central Fall Back (2025-11-02): 06Z -> 01:00 CDT (fold=0), 07Z -> 01:00 CST (fold=1), 25 local hours.
        self.assertEqual(
            classify_hour_calendar(datetime(2025, 11, 2, 6, tzinfo=UTC), swpp),
            {"utc_month": "2025-11", "season": "fall", "local_date": date(2025, 11, 2), "local_hour": 1, "local_fold": 0},
        )
        self.assertEqual(
            classify_hour_calendar(datetime(2025, 11, 2, 7, tzinfo=UTC), swpp),
            {"utc_month": "2025-11", "season": "fall", "local_date": date(2025, 11, 2), "local_hour": 1, "local_fold": 1},
        )
        # MISO stays fixed UTC-05:00 -> 01:00 fold=0 and 02:00 fold=0.
        self.assertEqual(
            classify_hour_calendar(datetime(2025, 11, 2, 6, tzinfo=UTC), miso),
            {"utc_month": "2025-11", "season": "fall", "local_date": date(2025, 11, 2), "local_hour": 1, "local_fold": 0},
        )
        self.assertEqual(
            classify_hour_calendar(datetime(2025, 11, 2, 7, tzinfo=UTC), miso),
            {"utc_month": "2025-11", "season": "fall", "local_date": date(2025, 11, 2), "local_hour": 2, "local_fold": 0},
        )

        # All 12 months map to the documented meteorological seasons.
        expected_seasons = [
            "winter", "winter", "spring", "spring", "spring", "summer",
            "summer", "summer", "fall", "fall", "fall", "winter",
        ]
        for month, expected_season in enumerate(expected_seasons, 1):
            self.assertEqual(
                classify_hour_calendar(datetime(2025, month, 15, 12, tzinfo=UTC), swpp)["season"],
                expected_season,
            )

    def test_validate_filter_params_accepts_allow_listed_inputs_and_rejects_invalid(self):
        default_filters, errors = sr.validate_filter_params({})
        self.assertEqual(errors, {})
        self.assertEqual(
            default_filters,
            {
                "authority": "all",
                "month": "",
                "date_from": "",
                "date_to": "",
                "season": "",
                "local_hour": None,
                "temp_regime": "",
                "sample_mode": "available",
                "demand_quality": "clean",
            },
        )

        valid_filters, errors = sr.validate_filter_params({
            "authority": "ERCO",
            "month": "2025-07",
            "date_from": "2025-07-01",
            "date_to": "2025-07-31",
            "season": "summer",
            "local_hour": "17",
            "temp_regime": "hot",
            "sample_mode": "common",
            "demand_quality": "all",
        })
        self.assertEqual(errors, {})
        self.assertEqual(valid_filters["authority"], "ERCO")
        self.assertEqual(valid_filters["local_hour"], 17)
        self.assertEqual(valid_filters["sample_mode"], "common")
        self.assertEqual(valid_filters["demand_quality"], "all")

        bad_cases = [
            ({"authority": "ERCOT"}, "authority"),
            ({"month": "2024-12"}, "month"),
            ({"month": "2025-13"}, "month"),
            ({"date_from": "2024-12-31"}, "date_from"),
            ({"date_to": "2026-01-01"}, "date_to"),
            ({"date_from": "2025-08-10", "date_to": "2025-08-01"}, "date_to"),
            ({"season": "monsoon"}, "season"),
            ({"local_hour": "24"}, "local_hour"),
            ({"local_hour": "-1"}, "local_hour"),
            ({"local_hour": "12.0"}, "local_hour"),
            ({"temp_regime": "tropical"}, "temp_regime"),
            ({"sample_mode": "union"}, "sample_mode"),
            ({"demand_quality": "dirty"}, "demand_quality"),
        ]
        for raw, error_key in bad_cases:
            with self.subTest(raw=raw):
                _, errs = sr.validate_filter_params(raw)
                self.assertIn(error_key, errs)


class StudyReliabilityFixtureMixin:
    """48-hour 3-authority fixture spanning Nov 2, 2025 DST fall-back (2025-11-01T18Z..2025-11-03T18Z)."""

    verify_study_runs = False

    def setUp(self):
        super().setUp()
        self.target_start = datetime(2025, 11, 1, 18, tzinfo=UTC)
        self.target_end = datetime(2025, 11, 3, 18, tzinfo=UTC)
        self.instants = [self.target_start + timedelta(hours=i) for i in range(48)]
        self.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=256)
        self.homr_artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=128)
        now = timezone.now()
        cfg = {"fixture": "study-reliability-synthetic"}
        self.import_run = ImportRun.objects.create(
            artifact=self.artifact,
            parser_name=STUDY_DEMAND_PARSER if self.verify_study_runs else "synthetic-study",
            parser_version="1",
            configuration=cfg,
            configuration_sha256=configuration_identity(cfg)[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=now,
            finished_at=now,
            record_count=1,
        )
        self.noaa_import_run = ImportRun.objects.create(
            artifact=self.homr_artifact,
            parser_name=STUDY_NOAA_PARSER if self.verify_study_runs else "synthetic-noaa",
            parser_version="1",
            configuration={"fixture": "noaa"},
            configuration_sha256=configuration_identity({"fixture": "noaa"})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=now,
            finished_at=now,
            record_count=1,
        )

        self._seq = 0
        self.authorities = {}
        self.hours = {}
        self.series = {}
        self.demand_cands = {}
        self.forecast_cands = {}
        self.weather_runs = {}
        self.stations = {}

        for code in AUTHORITIES:
            clock = Authority.OperatingClock.FIXED_EST if code == "MISO" else Authority.OperatingClock.CENTRAL
            auth = Authority.objects.create(code=code, name=f"Test {code}", operating_clock=clock)
            self.authorities[code] = auth
            hour_objs = AuthorityHour.objects.bulk_create([
                AuthorityHour(authority=auth, interval_start_utc=iv) for iv in self.instants
            ])
            self.hours[code] = hour_objs
            self.series[code, "D"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.DEMAND, product="D", units="MW", description="D",
            )
            self.series[code, "DF"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.PUBLISHED_FORECAST, product="DF", units="MW", description="DF",
            )

            self.demand_cands[code] = {}
            self.forecast_cands[code] = {}
            for idx, hr in enumerate(hour_objs):
                # Distinct base loads & deterministic errors per authority:
                # SWPP: D=1000+idx, DF=1050+idx (error=+50) EXCEPT idx=1 (DF no_decision) and idx=3 (unchosen invalid_numeric alt, still paired)
                # MISO: D=2000+idx, DF=1980+idx (error=-20) EXCEPT idx=2 (D quality_anomaly -> excluded)
                # ERCO: D=3000+idx, DF=3030+idx (error=+30) with idx=3 reviewed conflict (chosen=3003)
                d_val = (1000 if code == "SWPP" else 2000 if code == "MISO" else 3000) + idx
                df_val = d_val + (50 if code == "SWPP" else -20 if code == "MISO" else 30)

                d_rec = self._new_record({"Demand (MW)": str(d_val)})
                d_cand = DemandObservation.objects.create(
                    series=self.series[code, "D"], authority_hour=hr, source_record=d_rec,
                    source_value_field="Demand (MW)", value_mw=d_val,
                )
                self.demand_cands[code][idx] = d_cand

                d_cids = [d_cand.pk]
                d_qids = []
                if code == "ERCO" and idx == 3:
                    alt_rec = self._new_record({"Demand (MW)": "9999"})
                    alt_cand = DemandObservation.objects.create(
                        series=self.series[code, "D"], authority_hour=hr, source_record=alt_rec,
                        source_value_field="Demand (MW)", value_mw=9999,
                    )
                    q_conf = QualityIssue.objects.create(
                        series=self.series[code, "D"], authority_hour=hr, source_record=alt_rec,
                        code=QualityIssue.Code.CONFLICT, message="Reviewed conflict", created_at=now,
                    )
                    d_cids = sorted([d_cand.pk, alt_cand.pk])
                    d_qids = [q_conf.pk]
                if code == "MISO" and idx == 2:
                    q_anom = QualityIssue.objects.create(
                        series=self.series[code, "D"], authority_hour=hr, source_record=d_rec,
                        code=QualityIssue.Code.ANOMALY, message="Selected source anomaly", created_at=now,
                    )
                    d_qids = [q_anom.pk]

                SelectionDecision.objects.create(
                    series=self.series[code, "D"], authority_hour=hr, sequence=1,
                    outcome=SelectionDecision.Outcome.SELECTED, demand_candidate=d_cand,
                    reviewed_evidence={"candidate_ids": d_cids, "quality_issue_ids": d_qids},
                    reviewer="Fixture reviewer", reason="Approved synthetic demand", decided_at=now,
                )

                df_rec = self._new_record({"Demand Forecast (MW)": str(df_val)})
                df_cand = PublishedForecastObservation.objects.create(
                    series=self.series[code, "DF"], authority_hour=hr, source_record=df_rec,
                    source_value_field="Demand Forecast (MW)", value_mw=df_val,
                )
                self.forecast_cands[code][idx] = df_cand

                if code == "SWPP" and idx == 1:
                    # Leave DF idx=1 with NO decision -> DF:no_decision!
                    continue

                df_cids = [df_cand.pk]
                df_qids = []
                if code == "SWPP" and idx == 3:
                    bad_rec = self._new_record({"Demand Forecast (MW)": "bad"})
                    q_bad = QualityIssue.objects.create(
                        series=self.series[code, "DF"], authority_hour=hr, source_record=bad_rec,
                        code=QualityIssue.Code.INVALID_NUMERIC, message="Unchosen invalid alt", created_at=now,
                    )
                    df_qids = [q_bad.pk]

                SelectionDecision.objects.create(
                    series=self.series[code, "DF"], authority_hour=hr, sequence=1,
                    outcome=SelectionDecision.Outcome.SELECTED, forecast_candidate=df_cand,
                    reviewed_evidence={"candidate_ids": df_cids, "quality_issue_ids": df_qids},
                    reviewer="Fixture reviewer", reason="Approved synthetic forecast", decided_at=now,
                )

        # Weather stations, selections, and 3-authority proxies across all 6 temperature regimes:
        # idx 0: SWPP -5.0C (freezing), MISO 5.0C (cool), ERCO 15.0C (mild)
        # idx 4: MISO insufficient primaries (missing), SWPP 30.0C (hot), ERCO 20.0C (warm)
        # other indices: 18.0C (warm)
        for st_spec in STATIONS_13:
            st = WeatherStation.objects.create(ghcnh_id=st_spec.ghcnh_id)
            self.stations[st_spec.icao] = st
            if st_spec.role != "primary":
                continue
            for idx, iv in enumerate(self.instants):
                if st_spec.authority == "MISO" and idx == 4 and st_spec.icao in ("KDTW", "KMSY"):
                    ev = {
                        "schema_version": "gridforecast-weather-evidence-v1",
                        "station_id": st.pk,
                        "interval_start_utc": iv.isoformat().replace("+00:00", "Z"),
                        "context": {"synthetic": True},
                        "candidates": [],
                        "conflicting_keys": [],
                        "blockers": [],
                        "proposed_outcome": "excluded",
                        "proposed_candidate_id": None,
                    }
                    WeatherSelectionDecision.objects.create(
                        station=st, interval_start_utc=iv, sequence=1, outcome="excluded", candidate=None,
                        reviewed_evidence=ev, evidence_sha256=configuration_identity(ev)[1],
                        reviewer="Fixture reviewer", reason="Excluded missing report", decided_at=now,
                    )
                    continue

                tenths = 180
                if idx == 0:
                    tenths = -50 if st_spec.authority == "SWPP" else 50 if st_spec.authority == "MISO" else 150
                elif idx == 4:
                    tenths = 300 if st_spec.authority == "SWPP" else 200 if st_spec.authority == "ERCO" else 180

                obs_iv = iv + timedelta(minutes=52)
                w_rec = self._new_record({
                    "STATION": st.ghcnh_id,
                    "DATE": obs_iv.strftime("%Y-%m-%dT%H:%M:%S"),
                    "temperature": f"{tenths / 10:.1f}",
                }, import_run=self.noaa_import_run)
                w_cand = WeatherObservation.objects.create(
                    station=st, source_record=w_rec, observed_at_utc=obs_iv,
                    report_type="FM15", source_code="343", source_station_id=st_spec.icao,
                    temperature_tenths_c=tenths,
                )
                ev = {
                    "schema_version": "gridforecast-weather-evidence-v1",
                    "station_id": st.pk,
                    "interval_start_utc": iv.isoformat().replace("+00:00", "Z"),
                    "context": {"synthetic": True},
                    "candidates": [{"id": w_cand.pk}],
                    "conflicting_keys": [],
                    "blockers": [],
                    "proposed_outcome": "selected",
                    "proposed_candidate_id": w_cand.pk,
                }
                WeatherSelectionDecision.objects.create(
                    station=st, interval_start_utc=iv, sequence=1, outcome="selected", candidate=w_cand,
                    reviewed_evidence=ev, evidence_sha256=configuration_identity(ev)[1],
                    reviewer="Fixture reviewer", reason="Selected synthetic weather", decided_at=now,
                )

        for code in AUTHORITIES:
            spec = STUDY_PROXY_SPECS[code]
            memberships_cfg = [
                {
                    "icao": icao,
                    "ghcnh_id": self.stations[icao].ghcnh_id,
                    "ordinal": ordinal,
                    "fixed_weight_units": 1,
                    "mapping_evidence": {
                        "original": {"sha256": self.homr_artifact.sha256, "byte_size": self.homr_artifact.byte_size},
                    },
                }
                for ordinal, icao in enumerate(spec["primaries"], 1)
            ]
            cfg = {
                "version": spec["version"],
                "scope": {
                    "authority": code,
                    "start_utc": self.target_start.isoformat().replace("+00:00", "Z"),
                    "end_exclusive_utc": self.target_end.isoformat().replace("+00:00", "Z"),
                },
                "primary_count": spec["primary_count"],
                "minimum_stations": spec["minimum_stations"],
                "algorithm_version": WEATHER_ALGORITHM,
                "memberships": memberships_cfg,
            }
            defn = WeatherProxyDefinition.objects.create(
                authority=self.authorities[code], version=spec["version"],
                start_utc=self.target_start, end_utc=self.target_end,
                primary_count=spec["primary_count"], minimum_stations=spec["minimum_stations"],
                configuration=cfg, configuration_sha256=configuration_identity(cfg)[1],
            )
            for item in memberships_cfg:
                WeatherProxyMembership.objects.create(
                    definition=defn, station=self.stations[item["icao"]], homr_artifact=self.homr_artifact,
                    icao=item["icao"], ordinal=item["ordinal"], fixed_weight_units=1,
                    mapping_evidence=item["mapping_evidence"],
                )
            inp = {
                "definition_id": defn.pk,
                "definition_sha256": defn.configuration_sha256,
                "scope": cfg["scope"],
                "algorithm_version": WEATHER_ALGORITHM,
            }
            w_run = WeatherProxyRun.objects.create(
                definition=defn, input_evidence=inp, input_sha256=configuration_identity(inp)[1],
                algorithm_version=WEATHER_ALGORITHM, created_at=now, summary={"synthetic": True},
            )
            self.weather_runs[code] = w_run
            awh_rows = []
            for idx, hr in enumerate(self.hours[code]):
                if code == "MISO" and idx == 4:
                    val = proxy_value([180], primary_count=spec["primary_count"], minimum_stations=spec["minimum_stations"])
                else:
                    t_val = 180
                    if idx == 0:
                        t_val = -50 if code == "SWPP" else 50 if code == "MISO" else 150
                    elif idx == 4:
                        t_val = 300 if code == "SWPP" else 200 if code == "ERCO" else 180
                    val = proxy_value(
                        [t_val] * spec["primary_count"],
                        primary_count=spec["primary_count"],
                        minimum_stations=spec["minimum_stations"],
                    )
                awh_rows.append(AuthorityWeatherHour(run=w_run, authority_hour=hr, **val))
            AuthorityWeatherHour.objects.bulk_create(awh_rows)

    def _new_record(self, payload, *, import_run=None):
        self._seq += 1
        return SourceRecord.objects.create(
            import_run=import_run or self.import_run,
            locator=f"synthetic-study:{self._seq}",
            original_locator={"row": str(self._seq)},
            raw_payload=payload,
        )

    def build_fixture(self, authorities=AUTHORITIES):
        return sr.build_study_reliability(
            authorities=authorities,
            target_start=self.target_start,
            target_end=self.target_end,
            enforce_full_year=False,
            verify_study_runs=self.verify_study_runs,
        )

    def current_runs(self, *, verify_live_inputs=False):
        return sr.current_study_reliability_runs(
            target_start=self.target_start,
            target_end=self.target_end,
            enforce_full_year=False,
            verify_study_runs=self.verify_study_runs,
            verify_live_inputs=verify_live_inputs,
        )


class AnalysisHourModelTests(StudyReliabilityFixtureMixin, TransactionTestCase):
    def test_valid_rows_clean_immutability_constraints_and_protected_relations(self):
        result = self.build_fixture()
        swpp_run = AnalysisRun.objects.get(pk=result["runs"]["SWPP"]["run_id"])
        swpp_rows = list(AnalysisHour.objects.filter(run=swpp_run).order_by("interval_start_utc"))
        self.assertEqual(len(swpp_rows), 48)
        for row in swpp_rows:
            row.full_clean()
        self.assertEqual(swpp_rows[0].temperature_c, Fraction(-5, 1))
        self.assertEqual(swpp_rows[0].temp_regime, "freezing")

        miso_run = AnalysisRun.objects.get(pk=result["runs"]["MISO"]["run_id"])
        miso_missing_weather = AnalysisHour.objects.get(run=miso_run, interval_start_utc=self.instants[4])
        self.assertTrue(miso_missing_weather.paired)
        self.assertFalse(miso_missing_weather.weather_matched)
        self.assertEqual(miso_missing_weather.temp_regime, "missing")
        self.assertIsNone(miso_missing_weather.temperature_c)

        # Immutability on update via full_clean().
        for field, value in (
            ("error_mw", 999),
            ("temp_regime", "hot"),
            ("paired", False),
            ("utc_month", "2025-12"),
        ):
            with self.subTest(field=field):
                changed = AnalysisHour.objects.get(pk=swpp_rows[0].pk)
                setattr(changed, field, value)
                with self.assertRaises(ValidationError):
                    changed.full_clean()

        # Database unique and check constraints hold even when bypassing full_clean().
        duplicate = deepcopy(swpp_rows[0])
        duplicate.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()

        for bad_update in (
            {"local_hour": 24},
            {"local_fold": 2},
            {"season": "monsoon"},
            {"temp_regime": "tropical"},
            {"error_mw": None},
            {"weather_matched": True, "paired": False, "error_mw": None, "absolute_error_mw": None},
        ):
            with self.subTest(bad_update=bad_update), self.assertRaises(IntegrityError), transaction.atomic():
                AnalysisHour.objects.filter(pk=swpp_rows[0].pk).update(**bad_update)

        with self.assertRaises(ProtectedError):
            swpp_run.delete()
        with self.assertRaises(ProtectedError):
            self.hours["SWPP"][0].delete()


class StudyReliabilityLifecycleAndQueryTests(StudyReliabilityFixtureMixin, TransactionTestCase):
    def test_hand_verified_available_vs_common_metrics_dst_and_filters(self):
        result = self.build_fixture()
        self.assertFalse(result["reused"])
        self.assertEqual(AnalysisRun.objects.count(), 3)
        self.assertEqual(AnalysisHour.objects.count(), 144)

        runs = {code: AnalysisRun.objects.get(pk=result["runs"][code]["run_id"]) for code in AUTHORITIES}

        # Available paired counts:
        # SWPP: 47/48 paired (idx 1 excluded: DF:no_decision; idx 3 reviewed unchosen alt stays paired), 47 weather_matched
        # MISO: 47/48 paired (idx 2 excluded: D:quality_anomaly), 46 weather_matched (idx 4 missing weather keeps paired!)
        # ERCO: 48/48 paired (idx 3 reviewed conflict stays paired), 48 weather_matched
        self.assertEqual(runs["SWPP"].results["summary"]["paired_hours"], 47)
        self.assertEqual(runs["SWPP"].results["summary"]["exclusion_reason_counts"], {"DF:no_decision": 1})
        self.assertEqual(runs["MISO"].results["summary"]["paired_hours"], 47)
        self.assertEqual(runs["MISO"].results["summary"]["weather_matched_hours"], 46)
        self.assertEqual(runs["MISO"].results["summary"]["paired_hours_without_weather"], 1)
        self.assertEqual(runs["MISO"].results["summary"]["exclusion_reason_counts"], {"D:quality_anomaly": 1})
        self.assertEqual(runs["ERCO"].results["summary"]["paired_hours"], 48)

        # Cross-authority common-hour intersection excludes BOTH idx 1 (SWPP missing DF) and idx 2 (MISO anomaly) -> 46 common_paired_hours!
        # And common_weather_matched additionally drops idx 4 (MISO missing weather) -> 45 common_weather_matched_hours!
        q = sr.query_study_reliability(runs)
        self.assertEqual(q["common_hours"]["common_paired_hours"], 46)
        self.assertEqual(q["common_hours"]["common_weather_matched_hours"], 45)
        self.assertEqual(q["common_hours"]["by_authority"]["SWPP"]["dropped_paired_hours"], 1)
        self.assertEqual(q["common_hours"]["by_authority"]["MISO"]["dropped_paired_hours"], 1)
        self.assertEqual(q["common_hours"]["by_authority"]["ERCO"]["dropped_paired_hours"], 2)
        self.assertEqual(q["common_hours"]["by_authority"]["SWPP"]["dropped_weather_matched_hours"], 2)
        self.assertEqual(q["common_hours"]["by_authority"]["MISO"]["dropped_weather_matched_hours"], 1)
        self.assertEqual(q["common_hours"]["by_authority"]["ERCO"]["dropped_weather_matched_hours"], 3)

        # Hand-check SWPP paired MAE/bias: 47 rows each with error=+50 -> MAE = 50, bias = +50.
        self.assertEqual(q["available_by_authority"]["SWPP"]["paired"]["mae_mw"], {"numerator": 47 * 50, "denominator": 47})
        self.assertEqual(q["available_by_authority"]["SWPP"]["paired"]["bias_mw"], {"numerator": 47 * 50, "denominator": 47})
        self.assertEqual(q["available_by_authority"]["MISO"]["paired"]["bias_mw"], {"numerator": 47 * -20, "denominator": 47})
        self.assertEqual(q["available_by_authority"]["ERCO"]["paired"]["mae_mw"], {"numerator": 48 * 30, "denominator": 48})

        # Verify Nov 2 Central DST fallback folds (06Z fold=0, 07Z fold=1) vs MISO fixed UTC-05 (local_hour 1 and 2, fold=0).
        swpp_nov2_01 = AnalysisHour.objects.filter(
            run=runs["SWPP"], local_date=date(2025, 11, 2), local_hour=1,
        ).order_by("interval_start_utc")
        self.assertEqual([(r.interval_start_utc, r.local_fold) for r in swpp_nov2_01], [
            (datetime(2025, 11, 2, 6, tzinfo=UTC), 0),
            (datetime(2025, 11, 2, 7, tzinfo=UTC), 1),
        ])
        miso_nov2_01 = AnalysisHour.objects.get(run=runs["MISO"], local_date=date(2025, 11, 2), local_hour=1)
        self.assertEqual((miso_nov2_01.interval_start_utc, miso_nov2_01.local_fold), (datetime(2025, 11, 2, 6, tzinfo=UTC), 0))

        # CST (UTC-6) vs fixed EST (UTC-5) on Nov 3 local_hour=2 -> available=1 each, simultaneous UTC common intersection=0!
        f_cst_est, errs = sr.validate_filter_params({
            "date_from": "2025-11-03",
            "date_to": "2025-11-03",
            "local_hour": "2",
        })
        self.assertEqual(errs, {})
        q_cst_est = sr.query_study_reliability(runs, f_cst_est)
        self.assertEqual(q_cst_est["available_by_authority"]["SWPP"]["paired_hours"], 1)
        self.assertEqual(q_cst_est["available_by_authority"]["MISO"]["paired_hours"], 1)
        self.assertEqual(q_cst_est["available_by_authority"]["ERCO"]["paired_hours"], 1)
        self.assertEqual(q_cst_est["common_hours"]["common_paired_hours"], 0)
        self.assertTrue(q_cst_est["common_hours"]["local_filter_active"])

        # Temperature regime filter & top errors limit.
        f_freeze, _ = sr.validate_filter_params({"temp_regime": "freezing", "authority": "SWPP"})
        q_freeze = sr.query_study_reliability(runs, f_freeze)
        self.assertEqual(q_freeze["compared_authorities"], ["SWPP"])
        self.assertEqual(q_freeze["available_by_authority"]["SWPP"]["paired_hours"], 1)

        q_top = sr.query_study_reliability(runs, top_errors_limit=5)
        self.assertEqual(len(q_top["top_errors"]), 5)
        self.assertTrue(all(row["authority"] == "SWPP" and row["absolute_error_mw"] == 50 for row in q_top["top_errors"]))

    def test_zero_actual_denominator_returns_null_wape_in_persisted_run_and_queries(self):
        # Set all SWPP D observations to 0 (matching raw_payload).
        for idx, cand in self.demand_cands["SWPP"].items():
            SourceRecord.objects.filter(pk=cand.source_record_id).update(raw_payload={"Demand (MW)": "0"})
            DemandObservation.objects.filter(pk=cand.pk).update(value_mw=0)
        result = self.build_fixture(authorities="SWPP")
        run = AnalysisRun.objects.get(pk=result["runs"]["SWPP"]["run_id"])
        self.assertIsNone(run.results["samples"]["paired"]["wape_percent"])
        self.assertEqual(run.results["samples"]["paired"]["wape_reason"], "zero_actual_denominator")
        self.assertEqual(run.results["samples"]["paired"]["mae_mw"], {"numerator": 47 * 1050 + sum(range(48)) - 1, "denominator": 47})
        q = sr.query_study_reliability({"SWPP": run})
        self.assertIsNone(q["available_by_authority"]["SWPP"]["paired"]["wape_percent"])

    def test_exact_replay_writes_zero_sql_and_current_reads_match_both_modes(self):
        first = self.build_fixture()
        saved_runs = list(AnalysisRun.objects.order_by("pk").values())
        saved_hours = list(AnalysisHour.objects.order_by("pk").values())

        writes = []

        def watch(execute, sql, params, many, context):
            if sql.lstrip().split()[0].upper() in ("INSERT", "UPDATE", "DELETE"):
                writes.append(sql)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(watch):
            second = self.build_fixture()
            fast_statuses = self.current_runs(verify_live_inputs=False)
            live_statuses = self.current_runs(verify_live_inputs=True)

        self.assertTrue(second["reused"])
        self.assertEqual(writes, [])
        self.assertEqual(saved_runs, list(AnalysisRun.objects.order_by("pk").values()))
        self.assertEqual(saved_hours, list(AnalysisHour.objects.order_by("pk").values()))
        for code in AUTHORITIES:
            self.assertEqual(fast_statuses[code][1], "current")
            self.assertEqual(live_statuses[code][1], "current")
            self.assertEqual(fast_statuses[code][0].pk, first["runs"][code]["run_id"])

    def test_staleness_and_corruption_detected_by_fast_and_live_verification_without_repair(self):
        first = self.build_fixture()
        swpp_run = AnalysisRun.objects.get(pk=first["runs"]["SWPP"]["run_id"])

        # 1. Adding an equal alternative D candidate immediately stales SWPP in BOTH fast and live reads!
        alt_rec = self._new_record({"Demand (MW)": "1000"})
        alt_cand = DemandObservation.objects.create(
            series=self.series["SWPP", "D"], authority_hour=self.hours["SWPP"][0],
            source_record=alt_rec, source_value_field="Demand (MW)", value_mw=1000,
        )
        for verify_live in (False, True):
            statuses = self.current_runs(verify_live_inputs=verify_live)
            self.assertEqual(statuses["SWPP"], (None, "stale_run"))
            self.assertEqual(statuses["MISO"][1], "current")
            self.assertEqual(statuses["ERCO"][1], "current")

        # Explicitly re-reviewing and rebuilding creates a new SWPP AnalysisRun and preserves historical run!
        SelectionDecision.objects.create(
            series=self.series["SWPP", "D"], authority_hour=self.hours["SWPP"][0], sequence=2,
            outcome=SelectionDecision.Outcome.SELECTED, demand_candidate=self.demand_cands["SWPP"][0],
            reviewed_evidence={
                "candidate_ids": sorted([self.demand_cands["SWPP"][0].pk, alt_cand.pk]),
                "quality_issue_ids": [],
            },
            reviewer="Later reviewer", reason="Re-reviewed alternative", decided_at=timezone.now(),
        )
        rebuilt = self.build_fixture()
        self.assertNotEqual(rebuilt["runs"]["SWPP"]["run_id"], swpp_run.pk)
        self.assertEqual(rebuilt["runs"]["MISO"]["run_id"], first["runs"]["MISO"]["run_id"])
        self.assertEqual(AnalysisRun.objects.count(), 4)
        swpp_run.full_clean()  # Historical run stays valid!

        # 2. ImportRun status change triggers stale_run in BOTH fast and live reads without repair.
        ImportRun.objects.filter(pk=self.import_run.pk).update(status=ImportRun.Status.FAILED)
        for verify_live in (False, True):
            self.assertEqual(self.current_runs(verify_live_inputs=verify_live)["SWPP"], (None, "stale_run"))
        ImportRun.objects.filter(pk=self.import_run.pk).update(status=ImportRun.Status.SUCCEEDED)

        # 3. Direct SQL corruption on AnalysisHour triggers corrupt_run in BOTH fast and live reads.
        new_swpp_run_id = rebuilt["runs"]["SWPP"]["run_id"]
        target_ah = AnalysisHour.objects.filter(run_id=new_swpp_run_id, paired=True).first()
        AnalysisHour.objects.filter(pk=target_ah.pk).update(error_mw=target_ah.error_mw + 1)
        for verify_live in (False, True):
            self.assertEqual(self.current_runs(verify_live_inputs=verify_live)["SWPP"], (None, "corrupt_run"))
        with self.assertRaises(AnalysisError) as err:
            self.build_fixture(authorities="SWPP")
        self.assertEqual(err.exception.code, "corrupt_run")
        AnalysisHour.objects.filter(pk=target_ah.pk).update(error_mw=target_ah.error_mw)

        # 4. Direct SQL corruption on AnalysisRun configuration_sha256 triggers corrupt_run.
        AnalysisRun.objects.filter(pk=new_swpp_run_id).update(configuration_sha256="0" * 64)
        self.assertEqual(self.current_runs(verify_live_inputs=False)["SWPP"], (None, "corrupt_run"))

    def test_development_database_guard_and_changed_during_build_rollback(self):
        ImportRun.objects.create(
            artifact=self.artifact, parser_name=sr.DEVELOPMENT_PARSERS[0], parser_version="1",
            configuration={"dev": True}, configuration_sha256=configuration_identity({"dev": True})[1],
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(), record_count=0,
        )
        with self.assertRaises(AnalysisError) as err:
            self.build_fixture()
        self.assertEqual(err.exception.code, "development_database")
        self.assertEqual(self.current_runs()["SWPP"], (None, "development_database"))
        ImportRun.objects.filter(parser_name=sr.DEVELOPMENT_PARSERS[0]).delete()

        # Simulate concurrent watermark change right before commit -> changed_during_build rolls back all runs.
        orig_wm = sr._compute_live_watermarks
        calls = 0

        def mutate_wm(*args, **kwargs):
            nonlocal calls
            calls += 1
            res = orig_wm(*args, **kwargs)
            if calls == 1:
                res["demand_observations"]["count"] += 1
            return res

        with patch.object(sr, "_compute_live_watermarks", side_effect=mutate_wm), self.assertRaises(AnalysisError) as err:
            self.build_fixture()
        self.assertEqual(err.exception.code, "changed_during_build")
        self.assertEqual(AnalysisRun.objects.count(), 0)
        self.assertEqual(AnalysisHour.objects.count(), 0)


class StudyReliabilityCommandTests(StudyReliabilityFixtureMixin, TransactionTestCase):
    verify_study_runs = True

    def test_cli_build_replay_verify_only_and_outer_transaction_guard(self):
        with transaction.atomic(), self.assertRaises(AnalysisError) as err:
            sr.build_study_reliability(
                target_start=self.target_start, target_end=self.target_end, enforce_full_year=False,
            )
        self.assertEqual(err.exception.code, "outer_transaction")

        # Clean command verification using default parameter patching on the command imports.
        with patch(
            "gridforecast.management.commands.analyze_study_reliability.current_study_reliability_runs",
            side_effect=lambda **kw: sr.current_study_reliability_runs(
                target_start=self.target_start, target_end=self.target_end,
                enforce_full_year=False, verify_study_runs=True, **kw,
            ),
        ), patch(
            "gridforecast.management.commands.analyze_study_reliability.build_study_reliability",
            side_effect=lambda **kw: sr.build_study_reliability(
                target_start=self.target_start, target_end=self.target_end,
                enforce_full_year=False, verify_study_runs=True, **kw,
            ),
        ):
            # --verify-only fails before build.
            with self.assertRaises(CommandError):
                call_command("analyze_study_reliability", "--verify-only", stdout=io.StringIO())

            # Build single authority SWPP, then all, then replay, then verify-only.
            out_swpp = io.StringIO()
            call_command("analyze_study_reliability", "--authority", "SWPP", stdout=out_swpp)
            payload_swpp = json.loads(out_swpp.getvalue())
            self.assertEqual(payload_swpp["authorities"], ["SWPP"])
            self.assertFalse(payload_swpp["reused"])

            out_all = io.StringIO()
            call_command("analyze_study_reliability", stdout=out_all)
            payload_all = json.loads(out_all.getvalue())
            self.assertEqual(payload_all["authorities"], ["SWPP", "MISO", "ERCO"])
            self.assertTrue(payload_all["runs"]["SWPP"]["reused"])
            self.assertFalse(payload_all["runs"]["MISO"]["reused"])
            self.assertFalse(payload_all["runs"]["ERCO"]["reused"])

            out_replay = io.StringIO()
            call_command("analyze_study_reliability", stdout=out_replay)
            self.assertTrue(json.loads(out_replay.getvalue())["reused"])

            out_verify = io.StringIO()
            call_command("analyze_study_reliability", "--verify-only", stdout=out_verify)
            verify_payload = json.loads(out_verify.getvalue())
            self.assertTrue(verify_payload["verified"])
            self.assertEqual(verify_payload["authorities"], ["SWPP", "MISO", "ERCO"])


class DemandQualityReliabilityTests(StudyReliabilityFixtureMixin, TransactionTestCase):
    def test_stale_run_and_outlier_persistence_validation_and_filtering(self):
        # Inject a 6-hour stale run on SWPP (idx 10..15, D=1020, within normal 1000..1047 range) and a non-positive outlier on SWPP (idx 20, D=0).
        for idx in range(10, 16):
            cand = self.demand_cands["SWPP"][idx]
            DemandObservation.objects.filter(pk=cand.pk).update(value_mw=1020)
            SourceRecord.objects.filter(pk=cand.source_record_id).update(raw_payload={"Demand (MW)": "1020"})
        cand20 = self.demand_cands["SWPP"][20]
        DemandObservation.objects.filter(pk=cand20.pk).update(value_mw=0)
        SourceRecord.objects.filter(pk=cand20.source_record_id).update(raw_payload={"Demand (MW)": "0"})

        out = sr.build_study_reliability(
            target_start=self.target_start,
            target_end=self.target_end,
            enforce_full_year=False,
            verify_study_runs=False,
        )
        swpp_run = AnalysisRun.objects.get(pk=out["runs"]["SWPP"]["run_id"])
        da = swpp_run.results["demand_anomalies"]
        self.assertEqual(da["flagged_hours"], 7)
        self.assertEqual(da["paired_flagged_hours"], 7)
        self.assertEqual(da["stale_run_count"], 1)
        self.assertEqual(da["stale_run_hours"], 6)
        self.assertEqual(da["outlier_hours"], 1)
        self.assertEqual(da["clean_samples"]["paired"]["count"], 40)

        runs = {
            code: AnalysisRun.objects.get(pk=out["runs"][code]["run_id"])
            for code in AUTHORITIES
        }
        q_clean = sr.query_study_reliability(runs, filters={**sr.validate_filter_params()[0], "demand_quality": "clean"})
        q_all = sr.query_study_reliability(runs, filters={**sr.validate_filter_params()[0], "demand_quality": "all"})
        q_flagged = sr.query_study_reliability(runs, filters={**sr.validate_filter_params()[0], "demand_quality": "flagged"})

        self.assertEqual(q_clean["available_by_authority"]["SWPP"]["paired_hours"], 40)
        self.assertEqual(q_all["available_by_authority"]["SWPP"]["paired_hours"], 47)
        self.assertEqual(q_flagged["available_by_authority"]["SWPP"]["paired_hours"], 7)
        self.assertEqual(q_flagged["available_by_authority"]["MISO"]["paired_hours"], 0)
        self.assertEqual(len(q_flagged["top_errors"]), 7)
        self.assertTrue(all(row["demand_anomaly_flagged"] for row in q_flagged["top_errors"]))
        self.assertTrue(all(not row["demand_anomaly_flagged"] for row in q_clean["top_errors"]))

        # Verify AnalysisHour.clean() rejects mismatched flags/reasons and immutability tampering.
        swpp_hr = AnalysisHour.objects.get(run=swpp_run, interval_start_utc=self.instants[20])
        self.assertTrue(swpp_hr.demand_anomaly_flagged)
        self.assertEqual(swpp_hr.demand_anomaly_reasons, ["demand_outlier"])
        swpp_hr.demand_anomaly_flagged = False
        with self.assertRaises(ValidationError):
            swpp_hr.full_clean()

        excluded_hr = AnalysisHour.objects.get(run=swpp_run, interval_start_utc=self.instants[1])
        self.assertTrue(excluded_hr.demand_observation_id is not None)
        excluded_hr.demand_anomaly_reasons = ["bogus_reason"]
        with self.assertRaises(ValidationError):
            excluded_hr.full_clean()
