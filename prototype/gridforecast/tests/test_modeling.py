"""Tests for Phase 4 single-fit OLS, Ridge, Huber, residual Quantile & HistGBR, 168h seasonal-naive baseline, peak metrics, and /models/ view (ADRs 0058, 0060, 0061)."""

from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from gridforecast import availability as av
from gridforecast import modeling as md
from gridforecast.ingestion.eia_study_demand import DEVELOPMENT_D_PARSER
from gridforecast.ingestion.eia_study import AUTHORITIES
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
from gridforecast.tests.test_study_dashboard import SqlWriteBlocker
from gridforecast.views import study_models
from gridforecast.weather_proxies import STUDY_ALGORITHM as WEATHER_ALGORITHM, STUDY_PROXY_SPECS, proxy_value


def _forbid_modeling_preparation():
    stack = ExitStack()
    for target in (
        "gridforecast.modeling.build_study_modeling",
        "gridforecast.availability.prepare_authority_availability_and_features",
    ):
        stack.enter_context(patch(target, side_effect=AssertionError("HTTP must never prepare or refit models")))
    return stack


class PureModelingUnitTests(SimpleTestCase):
    def setUp(self):
        self.swpp = Authority(code="SWPP", name="SWPP", operating_clock=Authority.OperatingClock.CENTRAL)
        self.miso = Authority(code="MISO", name="MISO", operating_clock=Authority.OperatingClock.FIXED_EST)

    def test_training_only_scaler_isolated_from_validation_and_holdout_outliers(self):
        base_dt = datetime(2025, 7, 1, 0, tzinfo=UTC)
        rows = []
        for idx in range(24):
            dt = base_dt + timedelta(hours=idx)
            feat = av.build_feature_row(
                dt,
                self.swpp,
                demand_lag_168h_mw=20000 + idx * 100,
                demand_window_24h_mw=[20000 + idx * 50] * 24,
                ng_lag_168h_mw=25000,
                fuel_ng_lag_168h_mw=10000 + idx * 20,
                fuel_wnd_lag_168h_mw=3000 + idx * 10,
                ti_lag_168h_mw=-100 + idx,
                temperature_c_lag_168h=15 + (idx % 10),
                demand_lag_96h_mw=20200 + idx * 110,
                temperature_c_lag_72h=17 + (idx % 8),
            )
            rows.append({
                "interval_start_utc": dt,
                "partition": "train",
                "common_eligible": True,
                "feature_values": feat,
                "target_demand_mw": 20500 + idx * 120,
            })

        # Add huge validation & holdout outliers and an ineligible train row; scaler/fit must ignore all of them.
        outlier_feat = av.build_feature_row(
            datetime(2025, 9, 10, 12, tzinfo=UTC),
            self.swpp,
            demand_lag_168h_mw=9999999,
            demand_window_24h_mw=[9999999] * 24,
            ng_lag_168h_mw=9999999,
            fuel_ng_lag_168h_mw=5000000,
            fuel_wnd_lag_168h_mw=1000000,
            ti_lag_168h_mw=500000,
            temperature_c_lag_168h=45,
            demand_lag_96h_mw=9999999,
            temperature_c_lag_72h=45,
        )
        mixed_rows = [
            *rows,
            {"interval_start_utc": datetime(2025, 7, 2, 1, tzinfo=UTC), "partition": "train", "common_eligible": False, "feature_values": outlier_feat, "target_demand_mw": 9999999},
            {"interval_start_utc": datetime(2025, 9, 10, 12, tzinfo=UTC), "partition": "validation", "common_eligible": True, "feature_values": outlier_feat, "target_demand_mw": 9999999},
            {"interval_start_utc": datetime(2025, 11, 10, 12, tzinfo=UTC), "partition": "holdout", "common_eligible": True, "feature_values": outlier_feat, "target_demand_mw": 9999999},
        ]

        scaler_a, model_a, prep_a, coef_a = md.fit_authority_ols(rows)
        scaler_b, model_b, prep_b, coef_b = md.fit_authority_ols(mixed_rows)
        self.assertEqual(prep_a, prep_b)
        self.assertEqual(coef_a, coef_b)

        # Multi-model fitter (OLS 17f, Ridge/Huber 15f, Quantile/HistGBR 18f) is equally isolated from val/holdout.
        fitted_a, m_prep_a, m_coef_a = md.fit_authority_models(rows)
        fitted_b, m_prep_b, m_coef_b = md.fit_authority_models(mixed_rows)
        self.assertEqual(m_prep_a, m_prep_b)
        self.assertEqual(m_coef_a, m_coef_b)
        self.assertEqual(m_prep_a["ridge_cv"]["mode"], "time_series_split_5fold_mae")
        self.assertEqual(m_prep_a["quantile_cv"]["mode"], "time_series_split_5fold_mae")

        # Feature counts and annual harmonic omissions match ADR-0060/ADR-0061.
        self.assertEqual(len(m_coef_a["models"]["ols_lagged"]["original_unit_coefficients"]), 17)
        for comp in ("ridge_lagged", "huber_lagged"):
            coefs = m_coef_a["models"][comp]["original_unit_coefficients"]
            self.assertEqual(len(coefs), 15)
            self.assertNotIn("annual_sin", coefs)
            self.assertNotIn("annual_cos", coefs)
        q_coefs = m_coef_a["models"]["quantile_delta_lagged"]["original_unit_coefficients"]
        self.assertEqual(len(q_coefs), 18)
        self.assertNotIn("annual_sin", q_coefs)
        self.assertIn("demand_diff_96h_168h_mw", q_coefs)
        self.assertEqual(len(m_coef_a["models"]["hist_gbr_delta_lagged"]["permutation_importance_mean_mae_mw"]), 18)

        # Small-sample fallback (<12 train rows) still fits deterministically without CV errors.
        _, small_prep, _ = md.fit_authority_models(rows[:8])
        self.assertEqual(small_prep["ridge_cv"]["mode"], "default_small_sample")
        self.assertEqual(small_prep["ridge_cv"]["selected_alpha"], md.RIDGE_DEFAULT_ALPHA)
        self.assertEqual(small_prep["quantile_cv"]["mode"], "default_small_sample")
        self.assertEqual(small_prep["quantile_cv"]["selected_alpha"], md.QUANTILE_DEFAULT_ALPHA)

        # Back-transformed original-unit coefficients match standardized prediction on arbitrary row for all 4 linear models.
        for comp, (comp_scaler, comp_model, comp_features, target_mode) in fitted_a.items():
            x_probe = av.feature_vector_tuple(rows[5]["feature_values"], comp_features)
            pred_raw_model = float(comp_model.predict(comp_scaler.transform([x_probe]))[0])
            if comp == "hist_gbr_delta_lagged":
                # Verify deterministic prediction for HistGBR across identical fits.
                b_scaler, b_model, _, _ = fitted_b[comp]
                self.assertEqual(pred_raw_model, float(b_model.predict(b_scaler.transform([x_probe]))[0]))
                continue
            comp_meta = m_coef_a["models"][comp]
            if target_mode == "delta_168h":
                # Implied raw-Dt coefficients equal demand_lag_168h_mw + delta prediction.
                pred_expected = float(rows[5]["feature_values"]["demand_lag_168h_mw"]) + pred_raw_model
            else:
                pred_expected = pred_raw_model
            pred_coef = float(Decimal(comp_meta["original_unit_intercept"])) + sum(
                float(Decimal(comp_meta["original_unit_coefficients"][name])) * val
                for name, val in zip(comp_features, x_probe)
            )
            self.assertAlmostEqual(pred_expected, pred_coef, places=4)

    def test_hourly_summary_handles_zero_denominator_wape_and_empty_mask(self):
        empty = md.summarize_hourly_predictions([])
        self.assertEqual(empty["count"], 0)
        self.assertIsNone(empty["mae_mw"])
        self.assertIsNone(empty["wape_percent"])
        self.assertEqual(empty["wape_reason"], "no_eligible_rows")

        zero_denom = md.summarize_hourly_predictions([(0, 15.0), (0, -5.0)])
        self.assertEqual(zero_denom["count"], 2)
        self.assertEqual(zero_denom["mae_mw"], "10.000000")
        self.assertEqual(zero_denom["bias_mw"], "5.000000")
        self.assertIsNone(zero_denom["wape_percent"])
        self.assertEqual(zero_denom["wape_reason"], "zero_actual_denominator")

    def test_complete_local_day_peak_metrics_dst_ties_and_boundaries(self):
        # Test Central Nov 2 (25h fall-back day) + trailing partial Nov 3 day.
        day_start = datetime(2025, 11, 2, 5, tzinfo=UTC)
        hours_25 = [day_start + timedelta(hours=i) for i in range(25)]
        self.assertEqual(md.expected_local_day_utc_hours(date(2025, 11, 2), self.swpp), hours_25)
        self.assertEqual(len(md.expected_local_day_utc_hours(date(2025, 3, 9), self.swpp)), 23)
        self.assertEqual(len(md.expected_local_day_utc_hours(date(2025, 11, 2), self.miso)), 24)

        checks_by_utc = {}
        preds = {"ols_lagged": {}, "seasonal_naive_168h": {}}
        for idx, hr in enumerate(hours_25):
            # Tie actual peak (500 MW) at idx=1 (06:00Z, fold=0) and idx=2 (07:00Z, fold=1) -> earliest 06:00Z wins!
            actual = 500 if idx in (1, 2) else 200
            checks_by_utc[hr] = {
                "local_date": date(2025, 11, 2),
                "common_eligible": True,
                "target_demand_mw": actual,
            }
            # OLS ties peak (530 MW) at idx=3 (08:00Z) and idx=4 (09:00Z) -> earliest 08:00Z wins (2h timing err).
            # At t_act (06:00Z, idx=1), OLS predicts 440 -> at-peak err = |440 - 500| = 60.
            preds["ols_lagged"][hr] = 530.0 if idx in (3, 4) else (440.0 if idx == 1 else 200.0)
            # Seasonal-naive peaks at idx=1 (06:00Z) with 510 -> mag err 10, at-peak err 10, timing err 0h.
            preds["seasonal_naive_168h"][hr] = 510.0 if idx == 1 else 200.0

        # Add 1 hour of Nov 3 (partial day at trailing boundary -> must be excluded).
        nov3_hr = datetime(2025, 11, 3, 6, tzinfo=UTC)
        checks_by_utc[nov3_hr] = {"local_date": date(2025, 11, 3), "common_eligible": True, "target_demand_mw": 300}
        preds["ols_lagged"][nov3_hr] = 300.0
        preds["seasonal_naive_168h"][nov3_hr] = 300.0

        res = md.evaluate_complete_local_day_peaks(
            checks_by_utc,
            preds,
            self.swpp,
            partition_start_utc=day_start,
            partition_end_utc=nov3_hr + timedelta(hours=1),
            comparators=("ols_lagged", "seasonal_naive_168h"),
        )
        self.assertEqual(res["expected_local_days"], 2)
        self.assertEqual(res["eligible_days"], 1)
        self.assertEqual(res["excluded_days"], 1)
        self.assertEqual(res["exclusion_reason_counts"], {"incomplete_local_day_trailing_boundary": 1})

        ols_pk = res["comparators"]["ols_lagged"]
        self.assertEqual(ols_pk["mean_peak_magnitude_error_mw"], "30.000000")
        self.assertEqual(ols_pk["mean_error_at_actual_peak_mw"], "60.000000")
        self.assertEqual(ols_pk["mean_peak_timing_error_hours"], "2.000000")

        naive_pk = res["comparators"]["seasonal_naive_168h"]
        self.assertEqual(naive_pk["mean_peak_magnitude_error_mw"], "10.000000")
        self.assertEqual(naive_pk["mean_error_at_actual_peak_mw"], "10.000000")
        self.assertEqual(naive_pk["mean_peak_timing_error_hours"], "0.000000")


class StudyModelingFixtureMixin:
    """3-authority contiguous synthetic fixture spanning train, 55h embargo, validation, and holdout."""

    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.spine_start = datetime(2025, 8, 12, 0, tzinfo=UTC)
        self.target_start = datetime(2025, 8, 20, 0, tzinfo=UTC)
        self.fit_cutoff_utc = datetime(2025, 8, 31, 17, tzinfo=UTC)
        self.validation_start = datetime(2025, 9, 1, 0, tzinfo=UTC)
        self.holdout_start = datetime(2025, 9, 3, 0, tzinfo=UTC)
        self.target_end = datetime(2025, 9, 6, 0, tzinfo=UTC)

        total_spine_hours = int((self.target_end - self.spine_start).total_seconds() // 3600)  # 600h
        self.instants = [self.spine_start + timedelta(hours=i) for i in range(total_spine_hours)]

        self.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=256)
        self.homr_artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=128)
        self.import_run = ImportRun.objects.create(
            artifact=self.artifact,
            parser_name="synthetic-eia-modeling",
            parser_version="1",
            configuration={"fixture": "modeling"},
            configuration_sha256=configuration_identity({"fixture": "modeling"})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=self.now,
            finished_at=self.now,
            record_count=1,
        )
        self.noaa_run = ImportRun.objects.create(
            artifact=self.homr_artifact,
            parser_name="synthetic-noaa-modeling",
            parser_version="1",
            configuration={"fixture": "noaa-modeling"},
            configuration_sha256=configuration_identity({"fixture": "noaa-modeling"})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=self.now,
            finished_at=self.now,
            record_count=1,
        )

        self.authorities = {}
        self.series = {}
        self.hours = {}
        self.weather_runs = {}
        self.stations = {
            s.icao: WeatherStation.objects.create(ghcnh_id=s.ghcnh_id)
            for s in STATIONS_13 if s.role == "primary"
        }

        for code in AUTHORITIES:
            clock = Authority.OperatingClock.FIXED_EST if code == "MISO" else Authority.OperatingClock.CENTRAL
            auth = Authority.objects.create(code=code, name=f"Test {code}", operating_clock=clock)
            self.authorities[code] = auth
            hrs = AuthorityHour.objects.bulk_create([
                AuthorityHour(authority=auth, interval_start_utc=iv) for iv in self.instants
            ])
            self.hours[code] = hrs

            for prod, fam in (
                ("D", SeriesDefinition.Family.DEMAND),
                ("DF", SeriesDefinition.Family.PUBLISHED_FORECAST),
                ("NG", SeriesDefinition.Family.AGGREGATE_GENERATION),
                ("FUEL_NG", SeriesDefinition.Family.FUEL_GENERATION),
                ("FUEL_WND", SeriesDefinition.Family.FUEL_GENERATION),
                ("TI", SeriesDefinition.Family.TOTAL_INTERCHANGE),
            ):
                self.series[code, prod] = SeriesDefinition.objects.create(
                    authority=auth, family=fam, product=prod, units="MW", description=prod,
                )

            self._populate_authority_records(code, auth, hrs)

    def _populate_authority_records(self, code, auth, hrs):
        # Batch SourceRecords and observations for fast test execution (<1s for 600h * 3 authorities).
        spec = STUDY_PROXY_SPECS[code]
        primaries = [self.stations[icao] for icao in spec["primaries"]]
        missing_df_target = datetime(2025, 9, 4, 12, tzinfo=UTC)

        def _val_for_hour(idx, iv):
            # Make MISO strictly periodic (168h cycle) in validation/holdout while varying NG/TI/temp
            # so seasonal-naive gets ~0 error and OLS can lose or differ cleanly!
            hod = idx % 24
            if code == "MISO":
                d_val = 20000 + (hod * 150) + (500 if iv < self.validation_start else 0)
                temp_t = 180 + (120 if iv >= self.validation_start else 0)
            else:
                d_val = (30000 if code == "SWPP" else 40000) + (hod * 200) + ((idx // 24) * 10)
                temp_t = 220 + (hod % 6) * 10
            return d_val, d_val + 100, d_val + 2000, 10000 + hod * 50, 3000 + hod * 30, -200 + hod * 5, temp_t

        # 1. Create SourceRecords in bulk per family.
        d_recs, df_recs, ng_recs, fng_recs, fwnd_recs, ti_recs = [], [], [], [], [], []
        vals = [_val_for_hour(idx, hr.interval_start_utc) for idx, hr in enumerate(hrs)]
        for idx, hr in enumerate(hrs):
            d_v, df_v, ng_v, fng_v, fwnd_v, ti_v, _ = vals[idx]
            d_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:D:{idx}", raw_payload={"Demand (MW)": str(d_v)}))
            df_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:DF:{idx}", raw_payload={"Demand Forecast (MW)": str(df_v)}))
            ng_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:NG:{idx}", raw_payload={"Net Generation (MW)": str(ng_v)}))
            fng_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:FNG:{idx}", raw_payload={"Net Generation (MW) from Natural Gas": str(fng_v)}))
            fwnd_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:FWND:{idx}", raw_payload={"Net Generation (MW) from Wind without Integrated Battery Storage": str(fwnd_v)}))
            ti_recs.append(SourceRecord(import_run=self.import_run, locator=f"{code}:TI:{idx}", raw_payload={"Total Interchange (MW)": str(ti_v)}))

        for batch_list in (d_recs, df_recs, ng_recs, fng_recs, fwnd_recs, ti_recs):
            SourceRecord.objects.bulk_create(batch_list)

        d_cands = DemandObservation.objects.bulk_create([
            DemandObservation(series=self.series[code, "D"], authority_hour=hr, source_record=rec, source_value_field="Demand (MW)", value_mw=vals[i][0])
            for i, (hr, rec) in enumerate(zip(hrs, d_recs))
        ])
        df_cands = PublishedForecastObservation.objects.bulk_create([
            PublishedForecastObservation(series=self.series[code, "DF"], authority_hour=hr, source_record=rec, source_value_field="Demand Forecast (MW)", value_mw=vals[i][1])
            for i, (hr, rec) in enumerate(zip(hrs, df_recs))
        ])
        ng_cands = AggregateGenerationObservation.objects.bulk_create([
            AggregateGenerationObservation(series=self.series[code, "NG"], authority_hour=hr, source_record=rec, source_value_field="Net Generation (MW)", value_mw=vals[i][2])
            for i, (hr, rec) in enumerate(zip(hrs, ng_recs))
        ])
        fng_cands = FuelGenerationObservation.objects.bulk_create([
            FuelGenerationObservation(series=self.series[code, "FUEL_NG"], authority_hour=hr, source_record=rec, source_value_field="Net Generation (MW) from Natural Gas", value_mw=vals[i][3])
            for i, (hr, rec) in enumerate(zip(hrs, fng_recs))
        ])
        fwnd_cands = FuelGenerationObservation.objects.bulk_create([
            FuelGenerationObservation(series=self.series[code, "FUEL_WND"], authority_hour=hr, source_record=rec, source_value_field="Net Generation (MW) from Wind without Integrated Battery Storage", value_mw=vals[i][4])
            for i, (hr, rec) in enumerate(zip(hrs, fwnd_recs))
        ])
        ti_cands = TotalInterchangeObservation.objects.bulk_create([
            TotalInterchangeObservation(series=self.series[code, "TI"], authority_hour=hr, source_record=rec, source_value_field="Total Interchange (MW)", value_mw=vals[i][5])
            for i, (hr, rec) in enumerate(zip(hrs, ti_recs))
        ])

        decs = []
        for i, hr in enumerate(hrs):
            decs.append(SelectionDecision(
                series=self.series[code, "D"], authority_hour=hr, sequence=1,
                outcome="selected", demand_candidate=d_cands[i],
                reviewed_evidence={"candidate_ids": [d_cands[i].pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="D", decided_at=self.now,
            ))
            # Deliberately drop DF decision on missing_df_target for SWPP to test 3-way DF drop count.
            if not (code == "SWPP" and hr.interval_start_utc == missing_df_target):
                decs.append(SelectionDecision(
                    series=self.series[code, "DF"], authority_hour=hr, sequence=1,
                    outcome="selected", forecast_candidate=df_cands[i],
                    reviewed_evidence={"candidate_ids": [df_cands[i].pk], "quality_issue_ids": []},
                    reviewer="Fixture", reason="DF", decided_at=self.now,
                ))
            decs.append(SelectionDecision(
                series=self.series[code, "NG"], authority_hour=hr, sequence=1,
                outcome="selected", aggregate_generation_candidate=ng_cands[i],
                reviewed_evidence={"candidate_ids": [ng_cands[i].pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="NG", decided_at=self.now,
            ))
            decs.append(SelectionDecision(
                series=self.series[code, "FUEL_NG"], authority_hour=hr, sequence=1,
                outcome="selected", fuel_generation_candidate=fng_cands[i],
                reviewed_evidence={"candidate_ids": [fng_cands[i].pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="FNG", decided_at=self.now,
            ))
            decs.append(SelectionDecision(
                series=self.series[code, "FUEL_WND"], authority_hour=hr, sequence=1,
                outcome="selected", fuel_generation_candidate=fwnd_cands[i],
                reviewed_evidence={"candidate_ids": [fwnd_cands[i].pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="FWND", decided_at=self.now,
            ))
            decs.append(SelectionDecision(
                series=self.series[code, "TI"], authority_hour=hr, sequence=1,
                outcome="selected", total_interchange_candidate=ti_cands[i],
                reviewed_evidence={"candidate_ids": [ti_cands[i].pk], "quality_issue_ids": []},
                reviewer="Fixture", reason="TI", decided_at=self.now,
            ))
        SelectionDecision.objects.bulk_create(decs, batch_size=2000)

        # 2. Weather proxy graph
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
                "start_utc": self.spine_start.isoformat().replace("+00:00", "Z"),
                "end_exclusive_utc": self.target_end.isoformat().replace("+00:00", "Z"),
            },
            "primary_count": spec["primary_count"],
            "minimum_stations": spec["minimum_stations"],
            "algorithm_version": WEATHER_ALGORITHM,
            "memberships": memberships_cfg,
        }
        defn = WeatherProxyDefinition.objects.create(
            authority=auth, version=spec["version"],
            start_utc=self.spine_start, end_utc=self.target_end,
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
            algorithm_version=WEATHER_ALGORITHM, created_at=self.now, summary={"synthetic": True},
        )
        self.weather_runs[code] = w_run

        awh_rows = AuthorityWeatherHour.objects.bulk_create([
            AuthorityWeatherHour(
                run=w_run,
                authority_hour=hr,
                **proxy_value(
                    [vals[i][6]] * spec["primary_count"],
                    primary_count=spec["primary_count"],
                    minimum_stations=spec["minimum_stations"],
                ),
            )
            for i, hr in enumerate(hrs)
        ])

        w_recs, w_obs_Meta = [], []
        for i, hr in enumerate(hrs):
            obs_dt = hr.interval_start_utc + timedelta(minutes=52)
            t_str = f"{vals[i][6] / 10:.1f}"
            for st in primaries:
                w_recs.append(SourceRecord(
                    import_run=self.noaa_run,
                    locator=f"{code}:{st.ghcnh_id}:{i}",
                    raw_payload={"STATION": st.ghcnh_id, "DATE": obs_dt.strftime("%Y-%m-%dT%H:%M:%S"), "temperature": t_str},
                ))
                w_obs_Meta.append((st, obs_dt, vals[i][6], hr, awh_rows[i]))
        SourceRecord.objects.bulk_create(w_recs, batch_size=2000)

        w_cands = WeatherObservation.objects.bulk_create([
            WeatherObservation(
                station=meta[0], source_record=rec, observed_at_utc=meta[1],
                report_type="FM15", source_code="343", source_station_id="SYN",
                temperature_tenths_c=meta[2],
            )
            for rec, meta in zip(w_recs, w_obs_Meta)
        ], batch_size=2000)

        w_ev = {"synthetic": True}
        w_ev_sha = configuration_identity(w_ev)[1]
        w_decs = WeatherSelectionDecision.objects.bulk_create([
            WeatherSelectionDecision(
                station=meta[0], interval_start_utc=meta[3].interval_start_utc, sequence=1,
                outcome="selected", candidate=cand,
                reviewed_evidence=w_ev, evidence_sha256=w_ev_sha,
                reviewer="Fixture", reason="Weather", decided_at=self.now,
            )
            for cand, meta in zip(w_cands, w_obs_Meta)
        ], batch_size=2000)

        sh_rows = StationHour.objects.bulk_create([
            StationHour(
                run=w_run, station=meta[0], authority_hour=meta[3],
                review_decision=dec, candidate=cand, outcome="selected", exclusion_reasons=[],
            )
            for cand, dec, meta in zip(w_cands, w_decs, w_obs_Meta)
        ], batch_size=2000)

        WeatherContributor.objects.bulk_create([
            WeatherContributor(
                authority_weather_hour=meta[4],
                station_hour=sh,
                effective_weight_numerator=1,
                effective_weight_denominator=spec["primary_count"],
            )
            for sh, meta in zip(sh_rows, w_obs_Meta)
        ], batch_size=2000)


class StudyModelingLifecycleAndViewTests(StudyModelingFixtureMixin, TransactionTestCase):
    def _build_fixture(self):
        return md.build_study_modeling(
            target_start=self.target_start,
            target_end=self.target_end,
            fit_cutoff_utc=self.fit_cutoff_utc,
            validation_start=self.validation_start,
            holdout_start=self.holdout_start,
            enforce_full_year=False,
            verify_study_runs=False,
        )

    def _current_kwargs(self):
        return {
            "target_start": self.target_start,
            "target_end": self.target_end,
            "fit_cutoff_utc": self.fit_cutoff_utc,
            "validation_start": self.validation_start,
            "holdout_start": self.holdout_start,
            "enforce_full_year": False,
            "verify_study_runs": False,
        }

    def test_build_replay_staleness_corruption_and_honest_ols_loss(self):
        # Before build: /models/ returns 503 with zero DB writes.
        orig_current = md.current_study_modeling_runs
        with _forbid_modeling_preparation(), patch(
            "gridforecast.modeling.current_study_modeling_runs",
            side_effect=lambda *args, **kwargs: orig_current(*args, **self._current_kwargs()),
        ):
            blocker = SqlWriteBlocker()
            with connection.execute_wrapper(blocker):
                resp_503 = self.client.get(reverse("study-models"))
            self.assertEqual(resp_503.status_code, 503)
            self.assertEqual(blocker.writes, [])
            self.assertContains(resp_503, "Prepared modeling results unavailable", status_code=503)

        # Build runs across all 3 authorities.
        res1 = self._build_fixture()
        self.assertEqual(ModelRun.objects.count(), 3)
        self.assertEqual(AvailabilityCheck.objects.count(), 3 * 408)  # 17 days * 24h = 408h/BA
        self.assertFalse(any(r["reused"] for r in res1["runs"].values()))

        # Validate persisted ModelRun, sampled AvailabilityCheck, and Prediction rows via full_clean().
        for run in ModelRun.objects.all():
            run.full_clean()
            for ac in AvailabilityCheck.objects.filter(run=run)[:5]:
                ac.full_clean()
            for pred in Prediction.objects.filter(run=run)[:5]:
                pred.full_clean()

        # Exact replay reuses all 3 runs without adding rows.
        res2 = self._build_fixture()
        self.assertTrue(all(r["reused"] for r in res2["runs"].values()))
        self.assertEqual(ModelRun.objects.count(), 3)

        # Verify all 6 comparators were persisted identically on common-eligible evaluation rows.
        miso_run = ModelRun.objects.get(authority=self.authorities["MISO"])
        self.assertEqual(
            set(Prediction.objects.filter(run=miso_run).values_list("comparator", flat=True).distinct()),
            {
                "ols_lagged",
                "ridge_lagged",
                "huber_lagged",
                "quantile_delta_lagged",
                "hist_gbr_delta_lagged",
                "seasonal_naive_168h",
            },
        )
        miso_eval_common = AvailabilityCheck.objects.filter(
            run=miso_run, partition__in=("validation", "holdout"), common_eligible=True,
        ).count()
        self.assertEqual(Prediction.objects.filter(run=miso_run).count(), 6 * miso_eval_common)

        # Check MISO honest OLS loss is retained in results (periodic 168h cycle -> Naive beats OLS).
        self.assertIs(miso_run.results["partitions"]["holdout"]["ols_beats_seasonal_naive_hourly_mae"], False)
        self.assertIs(
            miso_run.results["partitions"]["holdout"]["vs_seasonal_naive"]["ols_lagged"]["beats_seasonal_naive_hourly_mae"],
            False,
        )

        # Check SWPP 7-way intersection dropped 1 hour for missing DF.
        swpp_run = ModelRun.objects.get(authority=self.authorities["SWPP"])
        self.assertEqual(
            swpp_run.results["partitions"]["holdout"]["archived_df_intersection"]["dropped_common_hours_missing_df"],
            1,
        )

        # Both fast and live verification report "verified".
        fast_statuses = md.current_study_modeling_runs(**self._current_kwargs(), verify_live_inputs=False)
        live_statuses = md.current_study_modeling_runs(**self._current_kwargs(), verify_live_inputs=True)
        for code in AUTHORITIES:
            self.assertEqual(fast_statuses[code][1], "verified")
            self.assertEqual(live_statuses[code][1], "verified")

        # HTTP 200 on /models/ with SqlWriteBlocker, 6-comparator headers, and required caveats.
        with _forbid_modeling_preparation(), patch(
            "gridforecast.modeling.current_study_modeling_runs",
            side_effect=lambda *args, **kwargs: orig_current(*args, **self._current_kwargs()),
        ):
            blocker = SqlWriteBlocker()
            with connection.execute_wrapper(blocker):
                resp_200 = self.client.get(reverse("study-models"))
                resp_head = self.client.head(reverse("study-models"))
            self.assertEqual(resp_200.status_code, 200)
            self.assertEqual(resp_head.status_code, 200)
            self.assertEqual(blocker.writes, [])
            self.assertContains(resp_200, md.EXPERIMENT_DISPLAY_LABEL)
            self.assertContains(resp_200, "Ridge MAE (MW)")
            self.assertContains(resp_200, "Huber MAE (MW)")
            self.assertContains(resp_200, "Quantile &Delta;D MAE (MW)")
            self.assertContains(resp_200, "HistGBR &Delta;D MAE (MW)")
            self.assertContains(resp_200, "Permutation Feature Importances")
            self.assertContains(resp_200, "— (omitted)")
            self.assertContains(resp_200, "Complete-local-day peak errors")
            self.assertContains(resp_200, "Separately qualified 7-way intersection")
            self.assertEqual(self.client.post(reverse("study-models")).status_code, 405)

        # Appending a new SelectionDecision makes SWPP stale.
        target_hr = AuthorityHour.objects.get(authority=self.authorities["SWPP"], interval_start_utc=self.target_start)
        SelectionDecision.objects.create(
            series=self.series["SWPP", "D"], authority_hour=target_hr, sequence=2,
            outcome="excluded", demand_candidate=None,
            reviewed_evidence={"candidate_ids": [DemandObservation.objects.get(series=self.series["SWPP", "D"], authority_hour=target_hr).pk], "quality_issue_ids": []},
            reviewer="Reviewer", reason="Exclude", decided_at=self.now,
        )
        stale_fast = md.current_study_modeling_runs(authorities="SWPP", **self._current_kwargs(), verify_live_inputs=False)
        self.assertEqual(stale_fast["SWPP"][1], "stale_run")

        # Corrupting a Prediction row fails live hash verification ("corrupt_run").
        first_pred_id = Prediction.objects.filter(run=miso_run).order_by("id").values_list("id", flat=True).first()
        Prediction.objects.filter(pk=first_pred_id).update(predicted_mw=999999.0)
        corrupt_live = md.current_study_modeling_runs(authorities="MISO", **self._current_kwargs(), verify_live_inputs=True)
        self.assertEqual(corrupt_live["MISO"][1], "corrupt_run")

    def test_management_command_verify_only_and_markdown_overwrite_guard(self):
        self._build_fixture()
        with TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "model_eval.md"
            runs = {
                code: ModelRun.objects.get(authority=self.authorities[code])
                for code in AUTHORITIES
            }
            content = md.render_model_evaluation_markdown(runs)
            md_path.write_text(content, encoding="utf-8")
            self.assertIn(md.EXPERIMENT_DISPLAY_LABEL, content)
            self.assertIn("Ridge MAE", content)
            self.assertIn("Huber MAE", content)
            self.assertIn("Quantile ΔD MAE", content)
            self.assertIn("HistGBR ΔD MAE", content)
            self.assertIn("HistGBR ΔD (18f) Training Permutation Feature Importances", content)
            self.assertIn("— (omitted)", content)

            # Matching file succeeds without --overwrite; differing file fails without --overwrite.
            md_path.write_text("stale content", encoding="utf-8")
            with patch("gridforecast.modeling.AUTHORITIES", AUTHORITIES):
                # Also verify CLI overwrite refusal directly using mocked current_study_modeling_runs.
                orig_current = md.current_study_modeling_runs
                with patch(
                    "gridforecast.management.commands.run_study_modeling.current_study_modeling_runs",
                    side_effect=lambda *args, **kwargs: orig_current(*args, **self._current_kwargs()),
                ):
                    with self.assertRaises(CommandError):
                        call_command("run_study_modeling", "--verify-only", "--output-markdown", str(md_path))
                    out = io.StringIO()
                    call_command(
                        "run_study_modeling", "--verify-only", "--output-markdown", str(md_path),
                        "--overwrite", stdout=out,
                    )
                    payload = json.loads(out.getvalue())
                    self.assertTrue(payload["verified"])
                    self.assertEqual(md_path.read_text(encoding="utf-8"), content)

    def test_development_database_guard_blocks_modeling(self):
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
        with self.assertRaises(md.ModelingError) as err:
            self._build_fixture()
        self.assertEqual(err.exception.code, "development_database")
        statuses = md.current_study_modeling_runs(**self._current_kwargs())
        self.assertEqual(statuses["SWPP"], (None, "development_database"))

    @override_settings(GRIDFORECAST_DASHBOARD_MODE="study")
    def test_study_dashboard_includes_models_navigation_link(self):
        match = resolve("/models/")
        self.assertIs(match.func, study_models)
        resp = self.client.get(reverse("reliability-results"))
        self.assertEqual(resp.status_code, 503)  # unbuilt dashboard, still renders header nav
        self.assertContains(resp, reverse("study-models"), status_code=503)

    @override_settings(GRIDFORECAST_DASHBOARD_MODE="study")
    def test_causal_demand_anomaly_exclusions_and_unfiltered_sensitivity_on_models(self):
        # Inject a 6-hour stale run in SWPP validation (2025-09-01T10Z..15Z, D=31200)
        # so eval targets and subsequent lags are flagged, while raw_count > clean_count.
        stale_start = datetime(2025, 9, 1, 10, tzinfo=UTC)
        stale_instants = {stale_start + timedelta(hours=i) for i in range(6)}
        swpp_d_series = self.series["SWPP", "D"]
        for cand in DemandObservation.objects.filter(
            series=swpp_d_series, authority_hour__interval_start_utc__in=stale_instants,
        ):
            cand.value_mw = 31200
            cand.save(update_fields=["value_mw"])
            SourceRecord.objects.filter(pk=cand.source_record_id).update(raw_payload={"Demand (MW)": "31200"})

        self._build_fixture()
        swpp_run = ModelRun.objects.get(authority=self.authorities["SWPP"])
        self.assertEqual(swpp_run.algorithm_version, md.STUDY_MODEL_ALGORITHM)
        sens_val = swpp_run.results["unfiltered_eval_sensitivity"]["validation"]
        self.assertGreater(sens_val["raw_count"], sens_val["clean_count"])
        self.assertEqual(sens_val["excluded_demand_anomaly_count"], sens_val["raw_count"] - sens_val["clean_count"])
        self.assertGreater(swpp_run.results["demand_quality_summary"]["by_partition"]["validation"]["demand_quality_excluded"], 0)

        with patch("gridforecast.selectors.modeling.current_study_modeling_runs", return_value={
            code: (ModelRun.objects.get(authority=self.authorities[code]), "verified")
            for code in AUTHORITIES
        }):
            resp = self.client.get(reverse("study-models"))
        self.assertContains(resp, "Unfiltered-evaluation sensitivity (ADR-0065", status_code=200)
        self.assertContains(resp, "Demand-Anomaly Excl.", status_code=200)
