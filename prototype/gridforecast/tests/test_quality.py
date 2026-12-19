"""Synthetic tests for ADR-0009 quality gates, >24h gaps, residuals, partial sums, and backup sensitivity."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from gridforecast import quality
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_study import STATIONS_13
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, AuthorityWeatherHour,
    BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation, ImportRun,
    PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition, SourceArtifact,
    SourceRecord, TotalInterchangeObservation, WeatherObservation, WeatherProxyDefinition,
    WeatherProxyMembership, WeatherProxyRun, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.quality import (
    DEVELOPMENT_PARSERS, StudyQualityError, evaluate_gate, evaluate_study_quality, find_contiguous_gaps,
    render_ingestion_summary_markdown, summarize_backup_sensitivity, summarize_component_sums,
    summarize_residuals,
)
from gridforecast.weather_proxies import STUDY_ALGORITHM, STUDY_PROXY_SPECS, proxy_value


class QualityHelperTests(SimpleTestCase):
    def test_evaluate_gate_uses_exact_fractional_thresholds(self):
        self.assertTrue(evaluate_gate(9900, 10000, 99)["passed"])
        self.assertFalse(evaluate_gate(9899, 10000, 99)["passed"])
        self.assertTrue(evaluate_gate(9500, 10000, 95)["passed"])
        self.assertFalse(evaluate_gate(9499, 10000, 95)["passed"])
        self.assertTrue(evaluate_gate(9800, 10000, 98)["passed"])
        self.assertFalse(evaluate_gate(9799, 10000, 98)["passed"])
        self.assertTrue(evaluate_gate(9000, 10000, 90)["passed"])
        self.assertFalse(evaluate_gate(8999, 10000, 90)["passed"])

        zero_denom = evaluate_gate(0, 0, 95)
        self.assertFalse(zero_denom["passed"])
        self.assertIsNone(zero_denom["coverage_pct"])

    def test_find_contiguous_gaps_enforces_strictly_greater_than_24_hours(self):
        start = datetime(2025, 3, 8, 0, tzinfo=UTC)
        expected = [start + timedelta(hours=i) for i in range(96)]

        # 24 consecutive missing hours at offsets 1..24 -> NOT flagged (>24h rule).
        present_exact_24 = {expected[i] for i in range(96) if not (1 <= i <= 24)}
        self.assertEqual(find_contiguous_gaps(expected, present_exact_24), [])

        # 25 consecutive missing hours at offsets 1..25 plus 26 tail hours 70..95 -> both flagged.
        present_gt_24 = {
            expected[i] for i in range(96)
            if not (1 <= i <= 25) and not (70 <= i <= 95)
        }
        gaps = find_contiguous_gaps(expected, present_gt_24)
        self.assertEqual(gaps, [
            {
                "start_utc": "2025-03-08T01:00:00Z",
                "end_utc": "2025-03-09T01:00:00Z",
                "end_exclusive_utc": "2025-03-09T02:00:00Z",
                "hours": 25,
            },
            {
                "start_utc": "2025-03-10T22:00:00Z",
                "end_utc": "2025-03-11T23:00:00Z",
                "end_exclusive_utc": "2025-03-12T00:00:00Z",
                "hours": 26,
            },
        ])

    def test_summarize_residuals_balance_sign_convention_and_empty(self):
        self.assertEqual(summarize_residuals([])["count"], 0)
        self.assertIsNone(summarize_residuals([])["median_mw"])

        # EIA-930 TI is net exports -> residual = D - (NG - TI).
        # Pair 1: D=40000, NG=39000, TI=-1000 (net import) -> 40000 - (39000 - (-1000)) = 0
        # Pair 2: D=41000, NG=42000, TI=500 -> 41000 - (42000 - 500) = -500
        # Pair 3: D=42000, NG=40000, TI=-1000 -> 42000 - (40000 - (-1000)) = +1000
        residuals = [
            40000 - (39000 - (-1000)),
            41000 - (42000 - 500),
            42000 - (40000 - (-1000)),
        ]
        summary = summarize_residuals(residuals)
        self.assertEqual(summary["count"], 3)
        self.assertEqual(summary["zero_count"], 1)
        self.assertEqual(summary["positive_count"], 1)
        self.assertEqual(summary["negative_count"], 1)
        self.assertEqual(summary["min_mw"], -500)
        self.assertEqual(summary["max_mw"], 1000)
        self.assertEqual(summary["median_mw"], 0.0)
        self.assertEqual(summary["median_abs_mw"], 500.0)
        self.assertEqual(summary["max_abs_mw"], 1000)

    def test_summarize_component_sums_keeps_missing_separate_without_zero_fill(self):
        h0 = datetime(2025, 5, 1, 0, tzinfo=UTC)
        h1 = h0 + timedelta(hours=1)
        h2 = h0 + timedelta(hours=2)
        agg = {h0: 100, h1: 200, h2: 300}
        components = {
            h0: {"A": 60, "B": 40},   # complete: sum = 100, diff = 0
            h1: {"A": 150},           # partial: B missing (not zero-filled!), sum = 150, diff = -50
            # h2: zero present components
        }
        result = summarize_component_sums(agg, components, ("A", "B"))
        self.assertEqual(result["aggregate_hours"], 3)
        self.assertEqual(result["active_series_count"], 2)
        self.assertEqual(result["complete_hours"], 1)
        self.assertEqual(result["partial_hours"], 1)
        self.assertEqual(result["zero_component_hours"], 1)
        self.assertEqual(result["complete_diff"]["min_mw"], 0)
        self.assertEqual(result["partial_diff"]["min_mw"], -50)

    def test_summarize_backup_sensitivity_thresholds_and_overlap_diffs(self):
        h0 = datetime(2025, 5, 1, 0, tzinfo=UTC)
        h0, h1, h2 = (h0 + timedelta(hours=i) for i in range(3))
        hours = [h0, h1, h2]
        # ERCO 4-primary / min-3:
        # h0: valid primary = 20.0 C (200/10), backup = 21.5 C (215 tenths) -> diff +1.5 C
        # h1: missing primary with 2/4 contributors, backup present -> recoverable with backup!
        # h2: missing primary with 1/4 contributors, backup present -> STILL unrecoverable (1 + 1 < 3)!
        sens = summarize_backup_sensitivity(
            hours,
            {h0: Fraction(20, 1), h1: None, h2: None},
            {h0: 4, h1: 2, h2: 1},
            {h0: 215, h1: 190, h2: 180},
            primary_count=4,
            minimum_stations=3,
            backup_icao="KAUS",
            backup_ghcnh_id="USW00013904",
        )
        self.assertTrue(sens["backup_excluded_from_primary_composite"])
        self.assertEqual(sens["backup_selected_hours"], 3)
        self.assertEqual(sens["primary_missing_hours"], 2)
        self.assertEqual(sens["backup_available_during_primary_missing_hours"], 2)
        self.assertEqual(sens["recoverable_hours_with_backup"], 1)
        self.assertEqual(sens["unrecoverable_hours_even_with_backup"], 1)
        self.assertEqual(sens["overlap_hours"], 1)
        self.assertEqual(sens["mean_diff_c"], 1.5)
        self.assertEqual(sens["max_abs_diff_c"], 1.5)


class StudyQualityServiceAndCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.warmup_start = datetime(2025, 5, 30, 22, tzinfo=UTC)
        cls.target_start = datetime(2025, 5, 31, 0, tzinfo=UTC)
        cls.target_end = datetime(2025, 6, 2, 0, tzinfo=UTC)
        cls.all_instants = [cls.warmup_start + timedelta(hours=i) for i in range(50)]

        cls.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=128)
        cls.homr_artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=64)
        cls.import_run = ImportRun.objects.create(
            artifact=cls.artifact,
            parser_name="eia930-study-demand-forecast",
            parser_version="1",
            configuration={"synthetic": True},
            configuration_sha256=configuration_identity({"synthetic": True})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=timezone.now(),
            finished_at=timezone.now(),
            record_count=1,
        )

        cls.authorities = {}
        cls.hours = {}
        for code in ("SWPP", "MISO", "ERCO"):
            clock = Authority.OperatingClock.FIXED_EST if code == "MISO" else Authority.OperatingClock.CENTRAL
            auth = Authority.objects.create(code=code, name=f"Test {code}", operating_clock=clock)
            cls.authorities[code] = auth
            AuthorityHour.objects.bulk_create([
                AuthorityHour(authority=auth, interval_start_utc=instant) for instant in cls.all_instants
            ])
            cls.hours[code] = {
                h.interval_start_utc: h for h in AuthorityHour.objects.filter(authority=auth).order_by("interval_start_utc")
            }

        cls._record_seq = 0

        def next_record(payload):
            cls._record_seq += 1
            return SourceRecord.objects.create(
                import_run=cls.import_run,
                locator=f"synthetic-record-{cls._record_seq}",
                raw_payload=payload,
                original_locator={"row": str(cls._record_seq)},
            )

        def select_cand(series, hour, model, field_name, value):
            rec = next_record({field_name: str(value)})
            cand = model.objects.create(
                series=series,
                authority_hour=hour,
                source_record=rec,
                source_value_field=field_name,
                value_mw=value,
            )
            SelectionDecision.objects.create(
                series=series,
                authority_hour=hour,
                sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED,
                reviewed_evidence={"candidate_ids": [cand.pk], "quality_issue_ids": []},
                reason="Synthetic quality fixture",
                reviewer="Test Suite",
                decided_at=timezone.now(),
                **{
                    {
                        SeriesDefinition.Family.DEMAND: "demand_candidate",
                        SeriesDefinition.Family.PUBLISHED_FORECAST: "forecast_candidate",
                        SeriesDefinition.Family.AGGREGATE_GENERATION: "aggregate_generation_candidate",
                        SeriesDefinition.Family.FUEL_GENERATION: "fuel_generation_candidate",
                        SeriesDefinition.Family.TOTAL_INTERCHANGE: "total_interchange_candidate",
                        SeriesDefinition.Family.BILATERAL_INTERCHANGE: "bilateral_interchange_candidate",
                    }[series.family]: cand
                },
            )

        def blank_issue(series, hour, field_name):
            rec = next_record({field_name: ""})
            QualityIssue.objects.create(
                series=series,
                authority_hour=hour,
                source_record=rec,
                code=QualityIssue.Code.MISSING,
                message=f"{field_name}: blank",
                created_at=timezone.now(),
            )

        cls.series = {}
        for code, auth in cls.authorities.items():
            cls.series[code, "D"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.DEMAND, product="D", units="MW", description="D",
            )
            cls.series[code, "DF"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.PUBLISHED_FORECAST, product="DF", units="MW", description="DF",
            )
            cls.series[code, "NG"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.AGGREGATE_GENERATION, product="NG", units="MW", description="NG",
            )
            cls.series[code, "TI"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.TOTAL_INTERCHANGE, product="TI", units="MW", description="TI",
            )
            cls.series[code, "FUEL_NG"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.FUEL_GENERATION, product="FUEL_NG", units="MW", description="NG fuel",
            )
            cls.series[code, "FUEL_GEO"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.FUEL_GENERATION, product="FUEL_GEO", units="MW", description="GEO fuel",
            )
            cls.series[code, "FUEL_UES"] = SeriesDefinition.objects.create(
                authority=auth, family=SeriesDefinition.Family.FUEL_GENERATION, product="FUEL_UES", units="MW", description="UES fuel",
            )

        cls.series["SWPP", "BI:MISO"] = SeriesDefinition.objects.create(
            authority=cls.authorities["SWPP"], family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            product="BI", counterparty_code="MISO", units="MW", description="SWPP->MISO",
        )
        cls.series["MISO", "BI:AECI"] = SeriesDefinition.objects.create(
            authority=cls.authorities["MISO"], family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            product="BI", counterparty_code="AECI", units="MW", description="MISO->AECI",
        )
        cls.series["MISO", "BI:SIKE"] = SeriesDefinition.objects.create(
            authority=cls.authorities["MISO"], family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            product="BI", counterparty_code="SIKE", units="MW", description="MISO->SIKE",
        )
        cls.series["ERCO", "BI:SWPP"] = SeriesDefinition.objects.create(
            authority=cls.authorities["ERCO"], family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            product="BI", counterparty_code="SWPP", units="MW", description="ERCO->SWPP",
        )

        # Populate electricity candidates:
        # - SWPP & MISO: 100% D, DF, NG, TI (with MISO TI negative = net imports -> residual check)
        # - ERCO: June 1 00Z..June 2 01Z (wait: offsets 2..27 in target = 26 hours in 2025-06) D/DF missing -> fails June <95% & 26h gap!
        # - FUEL_GEO: 100% MISSING blank issues across all 3 authorities (structural non-reporting)
        # - ERCO FUEL_UES: present 40/48 target hours (83.33% < 95%, fails active fuel gate)
        # - MISO-SIKE: absent before 2025-06-01T00:00Z, present with 1 selected + 23 blank from June 1 00Z..23Z
        june_start = datetime(2025, 6, 1, 0, tzinfo=UTC)
        for idx, instant in enumerate(cls.all_instants):
            for code in ("SWPP", "MISO", "ERCO"):
                hr = cls.hours[code][instant]
                # ERCO misses 26 consecutive June hours (indices 26..49 in all_instants = 24 target + wait: June 1 is indices 26..49 = 24 hours).
                # To test >24h gap clearly on ERCO D/DF, drop indices 22..47 (26 consecutive hours starting May 31 20Z).
                erco_missing = code == "ERCO" and (22 <= idx <= 47)
                if not erco_missing:
                    d_val = 40000 if code != "MISO" else 50000
                    select_cand(cls.series[code, "D"], hr, DemandObservation, "Demand (MW)", d_val)
                    select_cand(cls.series[code, "DF"], hr, PublishedForecastObservation, "Demand Forecast (MW)", d_val + 100)
                else:
                    blank_issue(cls.series[code, "D"], hr, "Demand (MW)")
                    blank_issue(cls.series[code, "DF"], hr, "Demand Forecast (MW)")

                ng_val = 39000 if code != "MISO" else 48000
                ti_val = -1000 if code != "MISO" else -2000  # MISO residual = 50000 - (48000 - (-2000)) = 0
                select_cand(cls.series[code, "NG"], hr, AggregateGenerationObservation, "Net Generation (MW)", ng_val)
                select_cand(cls.series[code, "TI"], hr, TotalInterchangeObservation, "Total Interchange (MW)", ti_val)

                select_cand(cls.series[code, "FUEL_NG"], hr, FuelGenerationObservation, "Net Generation (MW) from Natural Gas", ng_val - 10)
                blank_issue(cls.series[code, "FUEL_GEO"], hr, "Net Generation (MW) from Geothermal")
                if code == "ERCO" and instant >= cls.target_start and idx >= 42:
                    blank_issue(cls.series[code, "FUEL_UES"], hr, "Net Generation (MW) from Unknown Energy Storage")
                else:
                    select_cand(cls.series[code, "FUEL_UES"], hr, FuelGenerationObservation, "Net Generation (MW) from Unknown Energy Storage", -5)

            select_cand(cls.series["SWPP", "BI:MISO"], cls.hours["SWPP"][instant], BilateralInterchangeObservation, "Interchange (MW)", -1000)
            select_cand(cls.series["MISO", "BI:AECI"], cls.hours["MISO"][instant], BilateralInterchangeObservation, "Interchange (MW)", -2000)
            select_cand(cls.series["ERCO", "BI:SWPP"], cls.hours["ERCO"][instant], BilateralInterchangeObservation, "Interchange (MW)", -1000)

            # MISO-SIKE: pre-June absent (no record/issue), June 1: first hour selected, next 23 blanks (missing within present source).
            if instant >= june_start:
                if instant == june_start:
                    select_cand(cls.series["MISO", "BI:SIKE"], cls.hours["MISO"][instant], BilateralInterchangeObservation, "Interchange (MW)", 15)
                else:
                    blank_issue(cls.series["MISO", "BI:SIKE"], cls.hours["MISO"][instant], "Interchange (MW)")

        # Weather stations, selections, and proxies
        cls.stations = {}
        cls.backup_temp_tenths = 200
        erco_drop_instant = cls.target_start + timedelta(hours=5)  # Missing 2 primaries on ERCO at one hour -> 2/4 < 3!

        for st_spec in STATIONS_13:
            st = WeatherStation.objects.create(ghcnh_id=st_spec.ghcnh_id)
            cls.stations[st_spec.icao] = st
            for instant in cls.all_instants:
                excluded = (
                    st_spec.authority == "ERCO"
                    and st_spec.role == "primary"
                    and st_spec.icao in ("KSAT", "KMAF")
                    and instant == erco_drop_instant
                )
                if excluded:
                    ev = {
                        "schema_version": "gridforecast-weather-evidence-v1",
                        "station_id": st.pk,
                        "interval_start_utc": instant.isoformat().replace("+00:00", "Z"),
                        "context": {"synthetic": True},
                        "candidates": [],
                        "conflicting_keys": [],
                        "blockers": [],
                        "proposed_outcome": "excluded",
                        "proposed_candidate_id": None,
                    }
                    WeatherSelectionDecision.objects.create(
                        station=st,
                        interval_start_utc=instant,
                        sequence=1,
                        outcome="excluded",
                        candidate=None,
                        reviewed_evidence=ev,
                        evidence_sha256=configuration_identity(ev)[1],
                        reviewer="Test Suite",
                        reason="Synthetic exclusion",
                        decided_at=timezone.now(),
                    )
                    continue

                obs_instant = instant + timedelta(minutes=52)
                raw = {
                    "STATION": st.ghcnh_id,
                    "DATE": obs_instant.strftime("%Y-%m-%dT%H:%M:%S"),
                    "Year": f"{obs_instant.year:04d}",
                    "Month": f"{obs_instant.month:02d}",
                    "Day": f"{obs_instant.day:02d}",
                    "Hour": f"{obs_instant.hour:02d}",
                    "Minute": f"{obs_instant.minute:02d}",
                    "temperature": "20.0",
                    "temperature_Measurement_Code": "",
                    "temperature_Quality_Code": "1",
                    "temperature_Report_Type": "FM15",
                    "temperature_Source_Code": "343",
                    "temperature_Source_Station_ID": st_spec.icao,
                }
                rec = next_record(raw)
                cand = WeatherObservation.objects.create(
                    station=st,
                    source_record=rec,
                    observed_at_utc=obs_instant,
                    report_type="FM15",
                    source_code="343",
                    source_station_id=st_spec.icao,
                    temperature_tenths_c=200,
                )
                ev = {
                    "schema_version": "gridforecast-weather-evidence-v1",
                    "station_id": st.pk,
                    "interval_start_utc": instant.isoformat().replace("+00:00", "Z"),
                    "context": {"synthetic": True},
                    "candidates": [{"id": cand.pk}],
                    "conflicting_keys": [],
                    "blockers": [],
                    "proposed_outcome": "selected",
                    "proposed_candidate_id": cand.pk,
                }
                WeatherSelectionDecision.objects.create(
                    station=st,
                    interval_start_utc=instant,
                    sequence=1,
                    outcome="selected",
                    candidate=cand,
                    reviewed_evidence=ev,
                    evidence_sha256=configuration_identity(ev)[1],
                    reviewer="Test Suite",
                    reason="Synthetic selection",
                    decided_at=timezone.now(),
                )

        for code in ("SWPP", "MISO", "ERCO"):
            spec = STUDY_PROXY_SPECS[code]
            cfg = {
                "version": spec["version"],
                "scope": {
                    "authority": code,
                    "start_utc": cls.warmup_start.isoformat().replace("+00:00", "Z"),
                    "end_exclusive_utc": cls.target_end.isoformat().replace("+00:00", "Z"),
                },
                "primary_count": spec["primary_count"],
                "minimum_stations": spec["minimum_stations"],
                "algorithm_version": STUDY_ALGORITHM,
                "memberships": [],
            }
            defn = WeatherProxyDefinition.objects.create(
                authority=cls.authorities[code],
                version=spec["version"],
                start_utc=cls.warmup_start,
                end_utc=cls.target_end,
                primary_count=spec["primary_count"],
                minimum_stations=spec["minimum_stations"],
                configuration=cfg,
                configuration_sha256=configuration_identity(cfg)[1],
            )
            for ordinal, icao in enumerate(spec["primaries"], 1):
                WeatherProxyMembership.objects.create(
                    definition=defn,
                    station=cls.stations[icao],
                    homr_artifact=cls.homr_artifact,
                    icao=icao,
                    ordinal=ordinal,
                    fixed_weight_units=1,
                    mapping_evidence={"original": {"sha256": cls.homr_artifact.sha256, "byte_size": cls.homr_artifact.byte_size}},
                )
            inp = {
                "definition_id": defn.pk,
                "definition_sha256": defn.configuration_sha256,
                "scope": cfg["scope"],
                "algorithm_version": STUDY_ALGORITHM,
            }
            proxy_run = WeatherProxyRun.objects.create(
                definition=defn,
                input_evidence=inp,
                input_sha256=configuration_identity(inp)[1],
                algorithm_version=STUDY_ALGORITHM,
                created_at=timezone.now(),
                summary={"synthetic": True},
            )
            awh_rows = []
            for instant in cls.all_instants:
                excluded_count = 2 if (code == "ERCO" and instant == erco_drop_instant) else 0
                temps = [200] * (spec["primary_count"] - excluded_count)
                val = proxy_value(temps, primary_count=spec["primary_count"], minimum_stations=spec["minimum_stations"])
                awh_rows.append(AuthorityWeatherHour(run=proxy_run, authority_hour=cls.hours[code][instant], **val))
            AuthorityWeatherHour.objects.bulk_create(awh_rows)

    def test_evaluate_study_quality_reconciles_gates_gaps_residuals_and_backup_sensitivity(self):
        report = evaluate_study_quality(
            target_start=self.target_start,
            target_end=self.target_end,
            warmup_start=self.warmup_start,
            enforce_full_year=False,
            verify_study_runs=False,
        )
        self.assertFalse(report["all_gates_passed"])
        self.assertEqual(report["join_multiplicity_check"]["target_authority_hours"], 144)
        self.assertEqual(report["join_multiplicity_check"]["warmup_authority_hours"], 6)
        self.assertTrue(report["join_multiplicity_check"]["zero_duplication_verified"])

        # FUEL_GEO (all blank) classified as structural non-reporting, NOT a failed gate; ERCO FUEL_UES fails.
        self.assertEqual(report["fuel_generation"]["by_authority"]["SWPP"]["structurally_non_reporting_series"], ["FUEL_GEO"])
        failed_targets = {(g["category"], g["target"], g["scope"]) for g in report["failed_gates"]}
        self.assertNotIn(("fuel_generation", "SWPP FUEL_GEO", "annual"), failed_targets)
        self.assertIn(("fuel_generation", "ERCO FUEL_UES", "annual"), failed_targets)
        self.assertIn(("bilateral_interchange", "MISO-SIKE", "annual_source_present"), failed_targets)
        self.assertIn(("core_D", "ERCO D", "annual"), failed_targets)
        self.assertIn(("core_DF", "ERCO DF", "2025-06"), failed_targets)

        # MISO-SIKE pre-June absence is tracked separately under structural_absence_windows, not gaps_gt_24h.
        sike = report["bilateral_interchange"]["by_authority"]["MISO"]["counterparties"]["SIKE"]
        self.assertEqual(sike["absent_source_hours"], 24)
        self.assertEqual(sike["source_present_hours"], 24)
        self.assertEqual(sike["reported_blank_hours"], 23)
        self.assertEqual(len(sike["structural_absence_windows"]), 1)
        self.assertEqual(sike["gaps_gt_24h"], [])

        # ERCO D/DF 26h gap appears in >24h gap inventory.
        gap_targets = {(g["target"], g["hours"]) for g in report["gaps_gt_24h"]}
        self.assertIn(("ERCO:D", 26), gap_targets)
        self.assertIn(("ERCO:DF", 26), gap_targets)

        # MISO accounting residual: 50000 - (48000 - (-2000)) = 0 across all 48 target hours.
        self.assertEqual(report["accounting_residuals"]["MISO"]["summary"]["zero_count"], 48)
        self.assertEqual(report["accounting_residuals"]["MISO"]["summary"]["max_abs_mw"], 0)

        # Partial fuel/bilateral sums never zero-fill missing components.
        self.assertEqual(report["component_sums"]["fuel_sum_vs_ng"]["ERCO"]["partial_hours"], 8)
        self.assertEqual(report["component_sums"]["bilateral_sum_vs_ti"]["MISO"]["partial_hours"], 47)

        # ERCO backup KAUS can recover the 1 hour where ERCO dropped from 4 to 2 primaries, without mutating AWH.
        erco_sens = report["backup_station_sensitivity"]["ERCO"]
        self.assertEqual(erco_sens["primary_missing_hours"], 1)
        self.assertEqual(erco_sens["recoverable_hours_with_backup"], 1)
        self.assertEqual(erco_sens["mean_diff_c"], 0.0)
        self.assertFalse(WeatherProxyMembership.objects.filter(icao__in=("KAMA", "KIND", "KAUS")).exists())

        # ADR-0064 demand anomaly diagnostics flag constant synthetic runs without altering raw ADR-0009 failed_gates.
        self.assertEqual(report["schema_version"], "gridforecast-study-quality-report-v2")
        da = report["demand_anomalies"]
        self.assertEqual(da["by_authority"]["SWPP"]["stale_run_count"], 1)
        self.assertEqual(da["by_authority"]["SWPP"]["stale_run_hours"], 48)
        self.assertEqual(da["by_authority"]["MISO"]["stale_run_hours"], 48)
        self.assertEqual(da["by_authority"]["ERCO"]["stale_run_hours"], 20)
        self.assertEqual(da["total_outlier_hours"], 0)
        md = render_ingestion_summary_markdown(report)
        self.assertIn("## 10. Reported-Demand Stale-Run & Outlier Diagnostics (ADR-0064", md)
        self.assertIn("## 11. Honest Limitations & Analytical Scope Caveats", md)

    def test_guards_development_db_unresolved_selection_and_stale_weather_proxy(self):
        with self.subTest("rejects development import runs"):
            ImportRun.objects.create(
                artifact=self.artifact,
                parser_name=DEVELOPMENT_PARSERS[0],
                parser_version="1",
                configuration={},
                configuration_sha256="c" * 64,
                status=ImportRun.Status.SUCCEEDED,
                started_at=timezone.now(),
                finished_at=timezone.now(),
            )
            with self.assertRaises(StudyQualityError) as err:
                evaluate_study_quality(
                    target_start=self.target_start, target_end=self.target_end,
                    warmup_start=self.warmup_start, enforce_full_year=False, verify_study_runs=False,
                )
            self.assertEqual(err.exception.code, "development_database")
            ImportRun.objects.filter(parser_name=DEVELOPMENT_PARSERS[0]).delete()

        with self.subTest("rejects unresolved decision"):
            swpp_d = self.series["SWPP", "D"]
            hr = self.hours["SWPP"][self.target_start]
            SelectionDecision.objects.create(
                series=swpp_d,
                authority_hour=hr,
                sequence=2,
                outcome=SelectionDecision.Outcome.UNRESOLVED,
                reviewed_evidence={"candidate_ids": [], "quality_issue_ids": []},
                reason="Synthetic unresolved",
                reviewer="Test Suite",
                decided_at=timezone.now(),
            )
            with self.assertRaises(StudyQualityError) as err:
                evaluate_study_quality(
                    target_start=self.target_start, target_end=self.target_end,
                    warmup_start=self.warmup_start, enforce_full_year=False, verify_study_runs=False,
                )
            self.assertEqual(err.exception.code, "unresolved_selection")
            SelectionDecision.objects.filter(series=swpp_d, authority_hour=hr, sequence=2).delete()

        with self.subTest("rejects stale AuthorityWeatherHour"):
            awh = AuthorityWeatherHour.objects.filter(
                run__definition__authority=self.authorities["SWPP"],
                authority_hour=self.hours["SWPP"][self.target_start],
            ).first()
            AuthorityWeatherHour.objects.filter(pk=awh.pk).update(temperature_numerator=999)
            with self.assertRaises(StudyQualityError) as err:
                evaluate_study_quality(
                    target_start=self.target_start, target_end=self.target_end,
                    warmup_start=self.warmup_start, enforce_full_year=False, verify_study_runs=False,
                )
            self.assertEqual(err.exception.code, "stale_weather_proxy_run")

    def test_management_command_outputs_json_and_deterministic_markdown_safely(self):
        patched_report = evaluate_study_quality(
            target_start=self.target_start, target_end=self.target_end,
            warmup_start=self.warmup_start, enforce_full_year=False, verify_study_runs=False,
        )
        markdown_expected = render_ingestion_summary_markdown(patched_report)
        self.assertIn("FAILED", markdown_expected)
        self.assertIn("`D - (NG - TI)`", markdown_expected)
        self.assertIn("`KAUS`", markdown_expected)

        with TemporaryDirectory(prefix="gf-quality-cli-") as tmp_dir, patch(
            "gridforecast.management.commands.generate_study_quality_report.evaluate_study_quality",
            return_value=patched_report,
        ):
            out_md = Path(tmp_dir) / "reports" / "ingestion_summary.md"
            stdout = io.StringIO()
            call_command("generate_study_quality_report", output_markdown=str(out_md), stdout=stdout)
            payload = json.loads(stdout.getvalue())
            self.assertFalse(payload["all_gates_passed"])
            self.assertTrue(out_md.exists())
            self.assertEqual(out_md.read_text(encoding="utf-8"), markdown_expected)

            # Identical rerun succeeds without --overwrite.
            call_command("generate_study_quality_report", output_markdown=str(out_md), stdout=io.StringIO())

            # Different contents refuse overwrite unless --overwrite is passed.
            out_md.write_text("tampered\n", encoding="utf-8")
            with self.assertRaises(CommandError):
                call_command("generate_study_quality_report", output_markdown=str(out_md), stdout=io.StringIO())
            call_command("generate_study_quality_report", output_markdown=str(out_md), overwrite=True, stdout=io.StringIO())
            self.assertEqual(out_md.read_text(encoding="utf-8"), markdown_expected)
