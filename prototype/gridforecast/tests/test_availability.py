"""Tests for Phase 4 modeling schema, constituent availability ledger, and ADR-0004 features (ADR-0058)."""

from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
import math

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from gridforecast import availability as av
from gridforecast.ingestion.eia_study_demand import DEVELOPMENT_D_PARSER
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.models import (
    AggregateGenerationObservation,
    Authority,
    AuthorityHour,
    AuthorityWeatherHour,
    AvailabilityCheck,
    DemandObservation,
    FuelGenerationObservation,
    ImportRun,
    ModelRun,
    Prediction,
    PublishedForecastObservation,
    QualityIssue,
    SelectionDecision,
    SeriesDefinition,
    SourceArtifact,
    SourceRecord,
    StationHour,
    TotalInterchangeObservation,
    WeatherContributor,
    WeatherObservation,
    WeatherProxyDefinition,
    WeatherProxyMembership,
    WeatherProxyRun,
    WeatherSelectionDecision,
    WeatherStation,
)
from gridforecast.weather_proxies import STUDY_ALGORITHM as WEATHER_ALGORITHM, STUDY_PROXY_SPECS, proxy_value


class PureAvailabilityAndFeatureTests(SimpleTestCase):
    def setUp(self):
        self.swpp = Authority(code="SWPP", name="SWPP", operating_clock=Authority.OperatingClock.CENTRAL)
        self.miso = Authority(code="MISO", name="MISO", operating_clock=Authority.OperatingClock.FIXED_EST)

    def _complete_grid_and_weather_lookups(self, target_utc, *, weather_obs_dt=None, weather_72_obs_dt=None):
        grid_lookup = {
            ("D", target_utc): {"eligible": True, "value_mw": 35000, "reason": ""},
        }
        for lag_h in range(168, 192):
            dt = target_utc - timedelta(hours=lag_h)
            grid_lookup[("D", dt)] = {"eligible": True, "value_mw": 30000 + lag_h, "reason": ""}
        lag_168 = target_utc - timedelta(hours=168)
        lag_96 = target_utc - timedelta(hours=96)
        lag_72 = target_utc - timedelta(hours=72)
        grid_lookup[("D", lag_96)] = {"eligible": True, "value_mw": 31200, "reason": ""}
        grid_lookup[("NG", lag_168)] = {"eligible": True, "value_mw": 40000, "reason": ""}
        grid_lookup[("FUEL_NG", lag_168)] = {"eligible": True, "value_mw": 15000, "reason": ""}
        grid_lookup[("FUEL_WND", lag_168)] = {"eligible": True, "value_mw": 5000, "reason": ""}
        grid_lookup[("TI", lag_168)] = {"eligible": True, "value_mw": -250, "reason": ""}

        obs_dt = weather_obs_dt or (lag_168 + timedelta(minutes=52))
        obs_72_dt = weather_72_obs_dt or (lag_72 + timedelta(minutes=52))
        weather_lookup = {
            lag_168: {
                "eligible": True,
                "temperature_c": Fraction(205, 10),
                "contributors": [
                    {"ghcnh_id": "USW00013967", "observed_at_utc": obs_dt},
                    {"ghcnh_id": "USW00003928", "observed_at_utc": lag_168 + timedelta(minutes=50)},
                ],
                "reason": "",
            },
            lag_72: {
                "eligible": True,
                "temperature_c": Fraction(225, 10),
                "contributors": [
                    {"ghcnh_id": "USW00013967", "observed_at_utc": obs_72_dt},
                    {"ghcnh_id": "USW00003928", "observed_at_utc": lag_72 + timedelta(minutes=50)},
                ],
                "reason": "",
            },
        }
        return grid_lookup, weather_lookup

    def test_cutoff_equality_and_strict_rejection_after_origin(self):
        origin = datetime(2025, 7, 5, 17, 0, tzinfo=UTC)
        # Grid interval [2025-07-03T15:00Z, 16:00Z) ends 16:00Z -> +48h = 2025-07-05T16:00Z <= 17:00Z (passes).
        # Grid interval [2025-07-03T16:00Z, 17:00Z) ends 17:00Z -> +48h = 2025-07-05T17:00Z == origin (passes).
        # Grid interval [2025-07-03T17:00Z, 18:00Z) ends 18:00Z -> +48h = 2025-07-05T18:00Z > origin (fails).
        self.assertTrue(av.check_constituent_cutoff("D", datetime(2025, 7, 3, 16, tzinfo=UTC), origin, kind="grid")["passed"])
        self.assertFalse(av.check_constituent_cutoff("D", datetime(2025, 7, 3, 17, tzinfo=UTC), origin, kind="grid")["passed"])

        # Weather observed at 2025-07-04T17:00:00Z -> +24h = 2025-07-05T17:00:00Z == origin (passes).
        # 1 minute later (17:01Z) -> +24h = 2025-07-05T17:01:00Z > origin (fails).
        self.assertTrue(
            av.check_constituent_cutoff("NOAA", datetime(2025, 7, 4, 17, 0, tzinfo=UTC), origin, kind="weather")["passed"]
        )
        self.assertFalse(
            av.check_constituent_cutoff("NOAA", datetime(2025, 7, 4, 17, 1, tzinfo=UTC), origin, kind="weather")["passed"]
        )

    def test_every_rolling_window_constituent_and_weather_contributor_checked(self):
        target = datetime(2025, 7, 10, 12, tzinfo=UTC)
        # Complete inputs pass.
        grid, weather = self._complete_grid_and_weather_lookups(target)
        res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=grid, weather_lookup=weather)
        self.assertTrue(res["common_eligible"])
        self.assertEqual(res["rejection_reasons"], [])
        self.assertEqual(res["constituent_summary"]["calendar_availability"], "calendar_known_ahead")
        self.assertEqual(res["constituent_summary"]["demand_window_resolved_count"], 24)
        self.assertEqual(res["constituent_summary"]["weather_contributor_count"], 2)

        # Missing earliest (t-191h), middle (t-180h), or latest (t-168h) rolling demand constituent rejects without interpolation.
        for missing_lag in (191, 180, 168):
            with self.subTest(missing_lag=missing_lag):
                g_bad, w_ok = self._complete_grid_and_weather_lookups(target)
                del g_bad[("D", target - timedelta(hours=missing_lag))]
                bad = av.evaluate_hour_availability(target, self.swpp, grid_lookup=g_bad, weather_lookup=w_ok)
                self.assertFalse(bad["ols_feature_eligible"])
                self.assertFalse(bad["common_eligible"])
                self.assertIsNone(bad["feature_values"])
                self.assertIn("missing_demand_window_191h_168h", bad["rejection_reasons"])

        # A single WeatherContributor whose observed_at_utc + 24h > origin_utc fails even if another contributor passes.
        origin = av.prediction_origin_utc(target, self.swpp)  # 2025-07-09T17:00:00Z
        g_ok, w_late = self._complete_grid_and_weather_lookups(
            target, weather_obs_dt=origin - timedelta(hours=23, minutes=59),
        )
        late_res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=g_ok, weather_lookup=w_late)
        self.assertFalse(late_res["ols_feature_eligible"])
        self.assertFalse(late_res["common_eligible"])
        self.assertIn("weather_constituent_after_origin", late_res["rejection_reasons"])

        # Missing D(t-96h) or WeatherProxy(t-72h), or late lag-72h WeatherContributor fails availability.
        g_no96, w_ok = self._complete_grid_and_weather_lookups(target)
        del g_no96[("D", target - timedelta(hours=96))]
        no96_res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=g_no96, weather_lookup=w_ok)
        self.assertFalse(no96_res["ols_feature_eligible"])
        self.assertIn("missing_demand_lag_96h", no96_res["rejection_reasons"])

        g_ok, w_no72 = self._complete_grid_and_weather_lookups(target)
        del w_no72[target - timedelta(hours=72)]
        no72_res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=g_ok, weather_lookup=w_no72)
        self.assertFalse(no72_res["ols_feature_eligible"])
        self.assertIn("missing_weather_proxy_lag_72h", no72_res["rejection_reasons"])

        g_ok, w_late72 = self._complete_grid_and_weather_lookups(
            target, weather_72_obs_dt=origin - timedelta(hours=23, minutes=59),
        )
        late72_res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=g_ok, weather_lookup=w_late72)
        self.assertFalse(late72_res["ols_feature_eligible"])
        self.assertIn("weather_constituent_after_origin", late72_res["rejection_reasons"])

    def test_causal_demand_anomaly_checks_preserve_features(self):
        target = datetime(2025, 7, 10, 12, tzinfo=UTC)
        grid, weather = self._complete_grid_and_weather_lookups(target)
        lag_96 = target - timedelta(hours=96)
        for offset in range(6):
            grid[("D", lag_96 - timedelta(hours=offset))] = {"eligible": True, "value_mw": 31200, "reason": ""}

        res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=grid, weather_lookup=weather)
        self.assertTrue(res["ols_feature_eligible"])
        self.assertFalse(res["demand_quality_eligible"])
        self.assertFalse(res["common_eligible"])
        self.assertIsNotNone(res["feature_values"])
        self.assertIn("causal_demand_lag_96h_anomaly", res["rejection_reasons"])

    def test_nonpositive_ng_rejected_while_negative_ti_allowed(self):
        target = datetime(2025, 7, 10, 12, tzinfo=UTC)
        for bad_ng in (0, -50):
            with self.subTest(bad_ng=bad_ng):
                grid, weather = self._complete_grid_and_weather_lookups(target)
                grid[("NG", target - timedelta(hours=168))]["value_mw"] = bad_ng
                res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=grid, weather_lookup=weather)
                self.assertFalse(res["ols_feature_eligible"])
                self.assertIn("nonpositive_aggregate_ng_lag_168h", res["rejection_reasons"])

        # Negative TI is physically meaningful (net imports) and preserved.
        grid, weather = self._complete_grid_and_weather_lookups(target)
        res = av.evaluate_hour_availability(target, self.swpp, grid_lookup=grid, weather_lookup=weather)
        self.assertTrue(res["common_eligible"])
        self.assertEqual(res["feature_values"]["total_interchange_lag_168h_mw"], -250.0)

    def test_exact_adr0004_17_feature_vector_excludes_df_and_computes_exact_values(self):
        self.assertEqual(len(av.FEATURE_NAMES), 17)
        self.assertFalse(any("df" in name.lower() or "forecast" in name.lower() for name in av.FEATURE_NAMES))
        self.assertNotIn("DF", [spec[0] for spec in av.MODELING_SERIES_SPECS])

        # 2025-01-01T00:00Z -> SWPP local 2024-12-31 18:00 (Tuesday, leap year 2024 day 366/366).
        jan1_00z = datetime(2025, 1, 1, 0, tzinfo=UTC)
        window_vals = [1000 + i for i in range(24)]
        row_leap = av.build_feature_row(
            jan1_00z,
            self.swpp,
            demand_lag_168h_mw=2000,
            demand_window_24h_mw=window_vals,
            ng_lag_168h_mw=4000,
            fuel_ng_lag_168h_mw=1000,
            fuel_wnd_lag_168h_mw=500,
            ti_lag_168h_mw=-125,
            temperature_c_lag_168h=Fraction(105, 10),  # 10.5 C -> HDD=7.5, CDD=0.0
        )
        self.assertEqual(tuple(row_leap.keys()), av.FEATURE_NAMES)
        self.assertAlmostEqual(row_leap["hour_sin"], math.sin(2 * math.pi * 18 / 24), places=12)
        self.assertAlmostEqual(row_leap["hour_cos"], math.cos(2 * math.pi * 18 / 24), places=12)
        self.assertAlmostEqual(row_leap["annual_sin"], math.sin(2 * math.pi * 365 / 366), places=12)
        self.assertAlmostEqual(row_leap["annual_cos"], math.cos(2 * math.pi * 365 / 366), places=12)
        self.assertEqual(row_leap["dow_tue"], 1.0)
        self.assertEqual(sum(row_leap[f"dow_{d}"] for d in ("wed", "thu", "fri", "sat", "sun")), 0.0)
        self.assertEqual(row_leap["demand_lag_168h_mw"], 2000.0)
        self.assertAlmostEqual(row_leap["demand_mean_191h_168h_mw"], 1011.5, places=12)
        self.assertAlmostEqual(row_leap["gas_share_lag_168h"], 0.25, places=12)
        self.assertAlmostEqual(row_leap["wind_share_lag_168h"], 0.125, places=12)
        self.assertEqual(row_leap["total_interchange_lag_168h_mw"], -125.0)
        self.assertAlmostEqual(row_leap["hdd_18c_lag_168h"], 7.5, places=12)
        self.assertEqual(row_leap["cdd_18c_lag_168h"], 0.0)

        # Monday reference level & hot temperature > 18C -> Monday all 0, HDD=0, CDD=T-18.
        mon_dt = datetime(2025, 7, 7, 12, tzinfo=UTC)  # local 07:00 CDT Monday
        row_mon = av.build_feature_row(
            mon_dt,
            self.swpp,
            demand_lag_168h_mw=3000,
            demand_window_24h_mw=[3000] * 24,
            ng_lag_168h_mw=5000,
            fuel_ng_lag_168h_mw=2500,
            fuel_wnd_lag_168h_mw=1000,
            ti_lag_168h_mw=400,
            temperature_c_lag_168h=Fraction(285, 10),  # 28.5 C -> HDD=0, CDD=10.5
        )
        self.assertEqual(sum(row_mon[f"dow_{d}"] for d in ("tue", "wed", "thu", "fri", "sat", "sun")), 0.0)
        self.assertEqual(row_mon["hdd_18c_lag_168h"], 0.0)
        self.assertAlmostEqual(row_mon["cdd_18c_lag_168h"], 10.5, places=12)

        # Exactly 18.0 C yields 0.0 for both HDD and CDD.
        row_18 = av.build_feature_row(
            mon_dt,
            self.miso,
            demand_lag_168h_mw=3000,
            demand_window_24h_mw=[3000] * 24,
            ng_lag_168h_mw=5000,
            fuel_ng_lag_168h_mw=2500,
            fuel_wnd_lag_168h_mw=1000,
            ti_lag_168h_mw=0,
            temperature_c_lag_168h=Fraction(180, 10),
        )
        self.assertEqual(row_18["hdd_18c_lag_168h"], 0.0)
        self.assertEqual(row_18["cdd_18c_lag_168h"], 0.0)
        self.assertEqual(len(av.feature_vector_tuple(row_18)), 17)
        self.assertEqual(len(av.NO_ANNUAL_FEATURE_NAMES), 15)
        self.assertNotIn("annual_sin", av.NO_ANNUAL_FEATURE_NAMES)
        self.assertNotIn("annual_cos", av.NO_ANNUAL_FEATURE_NAMES)
        vec_15 = av.feature_vector_tuple(row_18, av.NO_ANNUAL_FEATURE_NAMES)
        self.assertEqual(len(vec_15), 15)
        self.assertEqual(
            vec_15,
            tuple(float(row_18[name]) for name in av.FEATURE_NAMES if name not in av.OMITTED_ANNUAL_FEATURES),
        )

        # Closer-lag 18-feature projection adds demand_diff_96h_168h_mw, hdd_18c_lag_72h, cdd_18c_lag_72h.
        row_closer = av.build_feature_row(
            mon_dt,
            self.miso,
            demand_lag_168h_mw=3000,
            demand_window_24h_mw=[3000] * 24,
            ng_lag_168h_mw=5000,
            fuel_ng_lag_168h_mw=2500,
            fuel_wnd_lag_168h_mw=1000,
            ti_lag_168h_mw=0,
            temperature_c_lag_168h=Fraction(180, 10),
            demand_lag_96h_mw=3450,
            temperature_c_lag_72h=Fraction(235, 10),  # 23.5 C -> HDD=0, CDD=5.5
        )
        self.assertEqual(len(av.CLOSER_LAG_FEATURE_NAMES), 18)
        self.assertNotIn("annual_sin", av.CLOSER_LAG_FEATURE_NAMES)
        self.assertNotIn("annual_cos", av.CLOSER_LAG_FEATURE_NAMES)
        self.assertEqual(row_closer["demand_diff_96h_168h_mw"], 450.0)
        self.assertEqual(row_closer["hdd_18c_lag_72h"], 0.0)
        self.assertAlmostEqual(row_closer["cdd_18c_lag_72h"], 5.5, places=12)
        self.assertEqual(len(av.feature_vector_tuple(row_closer, av.CLOSER_LAG_FEATURE_NAMES)), 18)


class ModelingSchemaAndDatabaseAvailabilityTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.swpp = Authority.objects.create(
            code="SWPP", name="Test SWPP", operating_clock=Authority.OperatingClock.CENTRAL,
        )
        self.erco = Authority.objects.create(
            code="ERCO", name="Test ERCO", operating_clock=Authority.OperatingClock.CENTRAL,
        )
        self.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=256)
        self.homr_artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=128)
        cfg = {"fixture": "phase4-availability"}
        self.import_run = ImportRun.objects.create(
            artifact=self.artifact,
            parser_name="synthetic-eia-study",
            parser_version="1",
            configuration=cfg,
            configuration_sha256=configuration_identity(cfg)[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=self.now,
            finished_at=self.now,
            record_count=1,
        )
        self.noaa_import_run = ImportRun.objects.create(
            artifact=self.homr_artifact,
            parser_name="synthetic-noaa-study",
            parser_version="1",
            configuration={"fixture": "noaa"},
            configuration_sha256=configuration_identity({"fixture": "noaa"})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=self.now,
            finished_at=self.now,
            record_count=1,
        )
        self._seq = 0

        # Build 200-hour spine [2024-12-24T00:00Z, 2025-01-01T08:00Z) so 2025-01-01T00..07Z have 191h lag history.
        self.spine_start = datetime(2024, 12, 24, 0, tzinfo=UTC)
        self.target_start = datetime(2025, 1, 1, 0, tzinfo=UTC)
        self.target_end = datetime(2025, 1, 1, 8, tzinfo=UTC)
        self.instants = [self.spine_start + timedelta(hours=i) for i in range(200)]
        self.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=self.swpp, interval_start_utc=iv) for iv in self.instants
        ])

        self.series = {
            "D": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.DEMAND, product="D", units="MW", description="D",
            ),
            "DF": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.PUBLISHED_FORECAST, product="DF", units="MW", description="DF",
            ),
            "NG": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.AGGREGATE_GENERATION, product="NG", units="MW", description="NG",
            ),
            "FUEL_NG": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.FUEL_GENERATION, product="FUEL_NG", units="MW", description="FUEL_NG",
            ),
            "FUEL_WND": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.FUEL_GENERATION, product="FUEL_WND", units="MW", description="FUEL_WND",
            ),
            "TI": SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.TOTAL_INTERCHANGE, product="TI", units="MW", description="TI",
            ),
        }

        self._populate_electricity_and_weather()

    def _new_record(self, payload, *, import_run=None):
        self._seq += 1
        return SourceRecord.objects.create(
            import_run=import_run or self.import_run,
            locator=f"synthetic-modeling:{self._seq}",
            original_locator={"row": str(self._seq)},
            raw_payload=payload,
        )

    def _populate_electricity_and_weather(self):
        # Leave 2025-01-01T02:00Z (168h after 2024-12-25T02:00Z) with a CONFLICT on D at lag 2024-12-25T02:00Z?
        # Instead, put a CONFLICT on D at 2024-12-25T03:00Z so target 2025-01-01T03:00Z (lag 168h) fails!
        conflict_lag_dt = datetime(2024, 12, 25, 3, tzinfo=UTC)
        # Put non-positive NG=0 at 2024-12-25T04:00Z so target 2025-01-01T04:00Z fails nonpositive NG!
        zero_ng_lag_dt = datetime(2024, 12, 25, 4, tzinfo=UTC)
        # Put DF=999999 everywhere to verify DF is ignored completely by availability/features.

        for idx, hr in enumerate(self.hours):
            iv = hr.interval_start_utc
            d_val = 30000 + idx
            ng_val = 0 if iv == zero_ng_lag_dt else (32000 + idx)
            fuel_ng_val = 12000 + idx
            fuel_wnd_val = 4000 + idx
            ti_val = -500 + idx

            # D
            d_rec = self._new_record({"Demand (MW)": str(d_val)})
            d_cand = DemandObservation.objects.create(
                series=self.series["D"], authority_hour=hr, source_record=d_rec,
                source_value_field="Demand (MW)", value_mw=d_val,
            )
            d_qids = []
            if iv == conflict_lag_dt:
                q_conf = QualityIssue.objects.create(
                    series=self.series["D"], authority_hour=hr, source_record=d_rec,
                    code=QualityIssue.Code.CONFLICT, message="Lag conflict", created_at=self.now,
                )
                d_qids.append(q_conf.pk)
            SelectionDecision.objects.create(
                series=self.series["D"], authority_hour=hr, sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED, demand_candidate=d_cand,
                reviewed_evidence={"candidate_ids": [d_cand.pk], "quality_issue_ids": d_qids},
                reviewer="Fixture", reason="D", decided_at=self.now,
            )

            # DF (deliberately present; never used by modeling)
            df_rec = self._new_record({"Demand Forecast (MW)": "999999"})
            df_cand = PublishedForecastObservation.objects.create(
                series=self.series["DF"], authority_hour=hr, source_record=df_rec,
                source_value_field="Demand Forecast (MW)", value_mw=999999,
            )
            SelectionDecision.objects.create(
                series=self.series["DF"], authority_hour=hr, sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED, forecast_candidate=df_cand,
                reviewed_evidence={"candidate_ids": [df_cand.pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="DF", decided_at=self.now,
            )

            # NG
            ng_rec = self._new_record({"Net Generation (MW)": str(ng_val)})
            ng_cand = AggregateGenerationObservation.objects.create(
                series=self.series["NG"], authority_hour=hr, source_record=ng_rec,
                source_value_field="Net Generation (MW)", value_mw=ng_val,
            )
            SelectionDecision.objects.create(
                series=self.series["NG"], authority_hour=hr, sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED, aggregate_generation_candidate=ng_cand,
                reviewed_evidence={"candidate_ids": [ng_cand.pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="NG", decided_at=self.now,
            )

            # FUEL_NG & FUEL_WND
            for prod, field, val in (
                ("FUEL_NG", "Net Generation (MW) from Natural Gas", fuel_ng_val),
                ("FUEL_WND", "Net Generation (MW) from Wind without Integrated Battery Storage", fuel_wnd_val),
            ):
                f_rec = self._new_record({field: str(val)})
                f_cand = FuelGenerationObservation.objects.create(
                    series=self.series[prod], authority_hour=hr, source_record=f_rec,
                    source_value_field=field, value_mw=val,
                )
                SelectionDecision.objects.create(
                    series=self.series[prod], authority_hour=hr, sequence=1,
                    outcome=SelectionDecision.Outcome.SELECTED, fuel_generation_candidate=f_cand,
                    reviewed_evidence={"candidate_ids": [f_cand.pk], "quality_issue_ids": []},
                    reviewer="Fixture", reason=prod, decided_at=self.now,
                )

            # TI
            ti_rec = self._new_record({"Total Interchange (MW)": str(ti_val)})
            ti_cand = TotalInterchangeObservation.objects.create(
                series=self.series["TI"], authority_hour=hr, source_record=ti_rec,
                source_value_field="Total Interchange (MW)", value_mw=ti_val,
            )
            SelectionDecision.objects.create(
                series=self.series["TI"], authority_hour=hr, sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED, total_interchange_candidate=ti_cand,
                reviewed_evidence={"candidate_ids": [ti_cand.pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="TI", decided_at=self.now,
            )

        # Weather proxy graph for SWPP primaries.
        spec = STUDY_PROXY_SPECS["SWPP"]
        swpp_specs = [s for s in STATIONS_13 if s.authority == "SWPP" and s.role == "primary"]
        stations = [WeatherStation.objects.create(ghcnh_id=s.ghcnh_id) for s in swpp_specs]
        memberships_cfg = [
            {
                "icao": s.icao,
                "ghcnh_id": s.ghcnh_id,
                "ordinal": ordinal,
                "fixed_weight_units": 1,
                "mapping_evidence": {
                    "original": {"sha256": self.homr_artifact.sha256, "byte_size": self.homr_artifact.byte_size},
                },
            }
            for ordinal, s in enumerate(swpp_specs, 1)
        ]
        cfg = {
            "version": spec["version"],
            "scope": {
                "authority": "SWPP",
                "start_utc": self.spine_start.isoformat().replace("+00:00", "Z"),
                "end_exclusive_utc": self.target_end.isoformat().replace("+00:00", "Z"),
            },
            "primary_count": spec["primary_count"],
            "minimum_stations": spec["minimum_stations"],
            "algorithm_version": WEATHER_ALGORITHM,
            "memberships": memberships_cfg,
        }
        defn = WeatherProxyDefinition.objects.create(
            authority=self.swpp, version=spec["version"],
            start_utc=self.spine_start, end_utc=self.target_end,
            primary_count=spec["primary_count"], minimum_stations=spec["minimum_stations"],
            configuration=cfg, configuration_sha256=configuration_identity(cfg)[1],
        )
        for st, item in zip(stations, memberships_cfg):
            WeatherProxyMembership.objects.create(
                definition=defn, station=st, homr_artifact=self.homr_artifact,
                icao=item["icao"], ordinal=item["ordinal"], fixed_weight_units=1,
                mapping_evidence=item["mapping_evidence"],
            )
        inp = {
            "definition_id": defn.pk,
            "definition_sha256": defn.configuration_sha256,
            "scope": cfg["scope"],
            "algorithm_version": WEATHER_ALGORITHM,
        }
        self.weather_run = WeatherProxyRun.objects.create(
            definition=defn, input_evidence=inp, input_sha256=configuration_identity(inp)[1],
            algorithm_version=WEATHER_ALGORITHM, created_at=self.now, summary={"synthetic": True},
        )

        # Make 2024-12-25T05:00Z insufficient primaries -> target 2025-01-01T05:00Z fails missing_weather_proxy_lag_168h.
        missing_weather_lag_dt = datetime(2024, 12, 25, 5, tzinfo=UTC)
        for hr in self.hours:
            iv = hr.interval_start_utc
            insufficient = iv == missing_weather_lag_dt
            temps = [150] if insufficient else [150, 150, 150]
            pval = proxy_value(temps, primary_count=3, minimum_stations=2)
            awh = AuthorityWeatherHour.objects.create(run=self.weather_run, authority_hour=hr, **pval)

            for idx, (st, s_spec) in enumerate(zip(stations, swpp_specs)):
                if insufficient and idx > 0:
                    ev = {"synthetic_excluded": True}
                    dec = WeatherSelectionDecision.objects.create(
                        station=st, interval_start_utc=iv, sequence=1, outcome="excluded", candidate=None,
                        reviewed_evidence=ev, evidence_sha256=configuration_identity(ev)[1],
                        reviewer="Fixture", reason="Missing station", decided_at=self.now,
                    )
                    StationHour.objects.create(
                        run=self.weather_run, station=st, authority_hour=hr, review_decision=dec,
                        candidate=None, outcome="excluded", exclusion_reasons=["missing"],
                    )
                    continue

                obs_dt = iv + timedelta(minutes=52)
                w_rec = self._new_record({
                    "STATION": st.ghcnh_id,
                    "DATE": obs_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    "temperature": "15.0",
                }, import_run=self.noaa_import_run)
                w_cand = WeatherObservation.objects.create(
                    station=st, source_record=w_rec, observed_at_utc=obs_dt,
                    report_type="FM15", source_code="343", source_station_id=s_spec.icao,
                    temperature_tenths_c=150,
                )
                ev = {"synthetic_selected": w_cand.pk}
                dec = WeatherSelectionDecision.objects.create(
                    station=st, interval_start_utc=iv, sequence=1, outcome="selected", candidate=w_cand,
                    reviewed_evidence=ev, evidence_sha256=configuration_identity(ev)[1],
                    reviewer="Fixture", reason="Selected", decided_at=self.now,
                )
                sh = StationHour.objects.create(
                    run=self.weather_run, station=st, authority_hour=hr, review_decision=dec,
                    candidate=w_cand, outcome="selected", exclusion_reasons=[],
                )
                if not insufficient:
                    WeatherContributor.objects.create(
                        authority_weather_hour=awh,
                        station_hour=sh,
                        effective_weight_numerator=1,
                        effective_weight_denominator=3,
                    )

    def _make_model_run(self):
        cfg = {"schema": "test", "authority": "SWPP"}
        inp = {"schema": "test-inp"}
        res = {"schema": "test-res"}
        return ModelRun.objects.create(
            authority=self.swpp,
            weather_proxy_run=self.weather_run,
            start_utc=self.target_start,
            end_utc=self.target_end,
            fit_cutoff_utc=datetime(2025, 1, 1, 4, tzinfo=UTC),
            algorithm_version="test-modeling-v1",
            configuration=cfg,
            configuration_sha256=configuration_identity(cfg)[1],
            input_evidence=inp,
            input_sha256=configuration_identity(inp)[1],
            preprocessing={"mean": ["0.0"]},
            coefficients={"intercept": "0.0"},
            results=res,
            result_sha256=configuration_identity(res)[1],
            created_at=self.now,
        )

    def test_modeling_models_validation_constraints_and_immutability(self):
        run = self._make_model_run()
        run.full_clean()

        # Experiment label cannot be changed or overridden in DB.
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelRun.objects.filter(pk=run.pk).update(experiment_label="as_issued_backtest")

        # Mutating persisted JSON fails full_clean immutability guard.
        run.algorithm_version = "tampered-v2"
        with self.assertRaises(ValidationError) as err:
            run.full_clean()
        self.assertIn("algorithm_version", err.exception.message_dict)
        run.refresh_from_db()

        # WeatherProxyRun belonging to wrong authority is rejected.
        bad_run = ModelRun(
            authority=self.erco,
            weather_proxy_run=self.weather_run,
            start_utc=self.target_start,
            end_utc=self.target_end,
            fit_cutoff_utc=datetime(2025, 1, 1, 4, tzinfo=UTC),
            algorithm_version="test-modeling-v1",
            configuration=run.configuration,
            configuration_sha256=run.configuration_sha256,
            input_evidence=run.input_evidence,
            input_sha256=run.input_sha256,
            preprocessing=run.preprocessing,
            coefficients=run.coefficients,
            results=run.results,
            result_sha256=run.result_sha256,
            created_at=self.now,
        )
        with self.assertRaises(ValidationError) as err:
            bad_run.full_clean()
        self.assertIn("weather_proxy_run", err.exception.message_dict)

        # Persist an eligible AvailabilityCheck and Prediction and verify immutability + PROTECT.
        target_hr = AuthorityHour.objects.get(authority=self.swpp, interval_start_utc=datetime(2025, 1, 1, 0, tzinfo=UTC))
        ac = AvailabilityCheck.objects.create(
            run=run,
            authority_hour=target_hr,
            interval_start_utc=target_hr.interval_start_utc,
            partition="validation",
            local_date=date(2024, 12, 31),
            local_hour=18,
            local_fold=0,
            origin_utc=datetime(2024, 12, 30, 18, tzinfo=UTC),
            target_label_available_at_utc=datetime(2025, 1, 3, 1, tzinfo=UTC),
            latest_grid_available_at_utc=datetime(2024, 12, 27, 1, tzinfo=UTC),
            latest_weather_observed_at_utc=datetime(2024, 12, 25, 0, 52, tzinfo=UTC),
            latest_weather_available_at_utc=datetime(2024, 12, 26, 0, 52, tzinfo=UTC),
            structural_eligible=True,
            target_demand_present=True,
            baseline_eligible=True,
            ols_feature_eligible=True,
            common_eligible=True,
            rejection_reasons=[],
            constituent_summary={"calendar_availability": "calendar_known_ahead"},
        )
        ac.full_clean()

        pred = Prediction.objects.create(
            run=run,
            availability_check=ac,
            authority_hour=target_hr,
            comparator="ols_lagged",
            interval_start_utc=target_hr.interval_start_utc,
            partition="validation",
            local_date=date(2024, 12, 31),
            actual_mw=30100,
            predicted_mw=30250.5,
            error_mw=150.5,
            absolute_error_mw=150.5,
        )
        pred.full_clean()

        for extra_comp in ("ridge_lagged", "huber_lagged", "quantile_delta_lagged", "hist_gbr_delta_lagged"):
            extra_pred = Prediction.objects.create(
                run=run,
                availability_check=ac,
                authority_hour=target_hr,
                comparator=extra_comp,
                interval_start_utc=target_hr.interval_start_utc,
                partition="validation",
                local_date=date(2024, 12, 31),
                actual_mw=30100,
                predicted_mw=30200.0,
                error_mw=100.0,
                absolute_error_mw=100.0,
            )
            extra_pred.full_clean()

        bad_pred = Prediction(
            run=run,
            availability_check=ac,
            authority_hour=target_hr,
            comparator="xgboost_lagged",
            interval_start_utc=target_hr.interval_start_utc,
            partition="validation",
            local_date=date(2024, 12, 31),
            actual_mw=30100,
            predicted_mw=30200.0,
            error_mw=100.0,
            absolute_error_mw=100.0,
        )
        with self.assertRaises(ValidationError) as err:
            bad_pred.full_clean()
        self.assertIn("comparator", err.exception.message_dict)
        with self.assertRaises(IntegrityError), transaction.atomic():
            bad_pred.save()

        # Non-finite or inconsistent Prediction values fail clean().
        pred.error_mw = 999.0
        with self.assertRaises(ValidationError) as err:
            pred.full_clean()
        self.assertIn("error_mw", err.exception.message_dict)
        pred.refresh_from_db()

        with self.assertRaises(ProtectedError):
            run.delete()

    def test_prepare_authority_availability_and_features_from_db(self):
        result = av.prepare_authority_availability_and_features(
            "SWPP",
            target_start=self.target_start,
            target_end=self.target_end,
            fit_cutoff_utc=datetime(2025, 1, 3, 12, tzinfo=UTC),
            validation_start=datetime(2025, 2, 1, 0, tzinfo=UTC),
            holdout_start=datetime(2025, 3, 1, 0, tzinfo=UTC),
            enforce_full_year=False,
            verify_study_runs=False,
        )
        checks = result["checks"]
        self.assertEqual(len(checks), 8)
        self.assertEqual(result["loss_summary"]["total_target_hours"], 8)

        # Hour 0..2 (2025-01-01T00..02Z) -> all eligible!
        for offset in (0, 1, 2):
            self.assertTrue(checks[offset]["common_eligible"])
            self.assertIsNotNone(checks[offset]["feature_values"])

        # Hour 3 (2025-01-01T03:00Z): lag 168h is 2024-12-25T03:00Z which has CONFLICT on D.
        self.assertFalse(checks[3]["common_eligible"])
        self.assertIn("missing_demand_lag_168h", checks[3]["rejection_reasons"])
        self.assertIn("missing_demand_window_191h_168h", checks[3]["rejection_reasons"])
        self.assertIsNone(checks[3]["feature_values"])

        # Hour 4 (2025-01-01T04:00Z): lag 168h has NG=0 AND rolling window contains conflicted 2024-12-25T03:00Z.
        self.assertFalse(checks[4]["common_eligible"])
        self.assertIn("nonpositive_aggregate_ng_lag_168h", checks[4]["rejection_reasons"])
        self.assertIn("missing_demand_window_191h_168h", checks[4]["rejection_reasons"])

        # Hour 5 (2025-01-01T05:00Z): lag 168h has insufficient weather primaries AND rolling window contains conflicted 2024-12-25T03:00Z.
        self.assertFalse(checks[5]["common_eligible"])
        self.assertIn("missing_weather_proxy_lag_168h", checks[5]["rejection_reasons"])

        # Persist all 8 AvailabilityCheck rows via full_clean() under a ModelRun.
        run = self._make_model_run()
        for item in checks:
            ac = AvailabilityCheck(
                run=run,
                authority_hour_id=item["authority_hour_id"],
                interval_start_utc=item["interval_start_utc"],
                partition=item["partition"],
                local_date=item["local_date"],
                local_hour=item["local_hour"],
                local_fold=item["local_fold"],
                origin_utc=item["origin_utc"],
                target_label_available_at_utc=item["target_label_available_at_utc"],
                latest_grid_available_at_utc=item["latest_grid_available_at_utc"],
                latest_weather_observed_at_utc=item["latest_weather_observed_at_utc"],
                latest_weather_available_at_utc=item["latest_weather_available_at_utc"],
                grid_delay_hours=item["grid_delay_hours"],
                weather_delay_hours=item["weather_delay_hours"],
                structural_eligible=item["structural_eligible"],
                target_demand_present=item["target_demand_present"],
                baseline_eligible=item["baseline_eligible"],
                ols_feature_eligible=item["ols_feature_eligible"],
                demand_quality_eligible=item["demand_quality_eligible"],
                common_eligible=item["common_eligible"],
                rejection_reasons=item["rejection_reasons"],
                constituent_summary=item["constituent_summary"],
            )
            ac.full_clean()
            ac.save()
        self.assertEqual(run.availability_checks.count(), 8)

    def test_development_database_guard_blocks_phase1_import_runs(self):
        ImportRun.objects.create(
            artifact=self.artifact,
            parser_name=DEVELOPMENT_D_PARSER,
            parser_version="1",
            configuration={"dev": True},
            configuration_sha256=configuration_identity({"dev": True})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=self.now,
            finished_at=self.now,
            record_count=1,
        )
        with self.assertRaises(av.AvailabilityError) as err:
            av.prepare_authority_availability_and_features(
                "SWPP",
                target_start=self.target_start,
                target_end=self.target_end,
                enforce_full_year=False,
                verify_study_runs=False,
            )
        self.assertEqual(err.exception.code, "development_database")

    def test_demand_quality_eligible_model_validation(self):
        run = self._make_model_run()
        bad_ac = AvailabilityCheck(
            run=run,
            authority_hour=self.hours[0],
            interval_start_utc=self.hours[0].interval_start_utc,
            partition="train",
            local_date=date(2025, 1, 1),
            local_hour=0,
            local_fold=0,
            origin_utc=av.prediction_origin_utc(self.hours[0].interval_start_utc, self.swpp),
            target_label_available_at_utc=self.hours[0].interval_start_utc + timedelta(hours=49),
            latest_grid_available_at_utc=self.hours[0].interval_start_utc,
            latest_weather_observed_at_utc=self.hours[0].interval_start_utc,
            latest_weather_available_at_utc=self.hours[0].interval_start_utc + timedelta(hours=24),
            structural_eligible=True,
            target_demand_present=True,
            baseline_eligible=True,
            ols_feature_eligible=True,
            demand_quality_eligible=False,
            common_eligible=True,
            rejection_reasons=[],
            constituent_summary={},
        )
        with self.assertRaises(ValidationError):
            bad_ac.full_clean()
