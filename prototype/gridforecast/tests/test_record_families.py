"""Tests for separate ADR-0005 electricity/weather record families, join safety, and negatives."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from gridforecast.ingestion.electricity import register_candidate
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, AuthorityWeatherHour,
    BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation, ImportRun,
    PublishedForecastObservation, SelectionDecision, SeriesDefinition, SourceArtifact, SourceRecord,
    TotalInterchangeObservation, WeatherObservation, WeatherProxyDefinition, WeatherProxyRun, WeatherStation,
)
from gridforecast.models.electricity import FUEL_GENERATION_SOURCE_FIELDS
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


class RecordFamiliesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.swpp = Authority.objects.create(code="SWPP", name="Southwest Power Pool", operating_clock="America/Chicago")
        cls.erco = Authority.objects.create(code="ERCO", name="ERCOT", operating_clock="America/Chicago")
        cls.hour = AuthorityHour.objects.create(authority=cls.swpp, interval_start_utc=datetime(2025, 7, 7, 0, tzinfo=UTC))

        cls.art1 = SourceArtifact.objects.create(sha256="1" * 64, byte_size=100)
        cls.art2 = SourceArtifact.objects.create(sha256="2" * 64, byte_size=100)
        cls.run1 = ImportRun.objects.create(
            artifact=cls.art1, parser_name="p", parser_version="1",
            configuration={"run": 1}, configuration_sha256="3" * 64,
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(),
        )
        cls.run2 = ImportRun.objects.create(
            artifact=cls.art2, parser_name="p", parser_version="1",
            configuration={"run": 2}, configuration_sha256="4" * 64,
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(),
        )

    def _raw_balance_payload(self, d="43926", df="46798", ng="-25", ti="-388", ps="-120"):
        payload = {
            "Balancing Authority": "SWPP",
            "UTC Time at End of Hour": "07/07/2025 1:00:00 AM",
            "Demand (MW)": d,
            "Demand Forecast (MW)": df,
            "Net Generation (MW)": ng,
            "Total Interchange (MW)": ti,
        }
        for _, (col, _) in FUEL_GENERATION_SOURCE_FIELDS.items():
            payload[col] = ps if col.endswith("Pumped Storage") else "10"
        return payload

    def test_series_definition_enforces_family_product_and_counterparty_rules(self):
        bad_product = SeriesDefinition(
            authority=self.swpp, family=SeriesDefinition.Family.DEMAND, product="DF", units="MW", description="bad",
        )
        with self.assertRaises(ValidationError):
            bad_product.full_clean()

        self_counterparty = SeriesDefinition(
            authority=self.swpp, family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
            product="BI", counterparty_code="SWPP", units="MW", description="self",
        )
        with self.assertRaises(ValidationError):
            self_counterparty.full_clean()

        non_bilateral_counterparty = SeriesDefinition(
            authority=self.swpp, family=SeriesDefinition.Family.TOTAL_INTERCHANGE,
            product="TI", counterparty_code="MISO", units="MW", description="invalid",
        )
        with self.assertRaises(ValidationError):
            non_bilateral_counterparty.full_clean()

    def test_all_six_electricity_families_and_negatives_persist_without_spine_multiplication(self):
        rec = SourceRecord.objects.create(
            import_run=self.run1, locator="bal-1", raw_payload=self._raw_balance_payload(), original_locator={"r": "1"},
        )
        d_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.DEMAND, product="D", units="MW", description="D",
        )
        df_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.PUBLISHED_FORECAST, product="DF", units="MW", description="DF",
        )
        ng_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.AGGREGATE_GENERATION, product="NG", units="MW", description="NG",
        )
        ti_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.TOTAL_INTERCHANGE, product="TI", units="MW", description="TI",
        )

        d_cand = register_candidate(series=d_series, authority_hour=self.hour, source_record=rec, source_value_field="Demand (MW)")
        df_cand = register_candidate(series=df_series, authority_hour=self.hour, source_record=rec, source_value_field="Demand Forecast (MW)")
        ng_cand = register_candidate(series=ng_series, authority_hour=self.hour, source_record=rec, source_value_field="Net Generation (MW)")
        ti_cand = register_candidate(series=ti_series, authority_hour=self.hour, source_record=rec, source_value_field="Total Interchange (MW)")

        fuel_cands = {}
        for prod, (col, _) in FUEL_GENERATION_SOURCE_FIELDS.items():
            f_series = SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.FUEL_GENERATION, product=prod, units="MW", description=prod,
            )
            fuel_cands[prod] = register_candidate(series=f_series, authority_hour=self.hour, source_record=rec, source_value_field=col)

        bi_cands = {}
        for idx, (cp, val) in enumerate((("MISO", "-157"), ("ERCO", "0"), ("AECI", "210")), 1):
            bi_rec = SourceRecord.objects.create(
                import_run=self.run1,
                locator=f"bi-{idx}",
                raw_payload={
                    "Balancing Authority": "SWPP",
                    "Directly Interconnected Balancing Authority": cp,
                    "UTC Time at End of Hour": "07/07/2025 1:00:00 AM",
                    "Interchange (MW)": val,
                },
                original_locator={"r": str(idx)},
            )
            bi_series = SeriesDefinition.objects.create(
                authority=self.swpp, family=SeriesDefinition.Family.BILATERAL_INTERCHANGE,
                product="BI", counterparty_code=cp, units="MW", description=cp,
            )
            bi_cands[cp] = register_candidate(series=bi_series, authority_hour=self.hour, source_record=bi_rec, source_value_field="Interchange (MW)")

        # Meaningful negatives preserved across NG, Fuel (PS), TI, and BI without multiplying AuthorityHour!
        self.assertEqual(AuthorityHour.objects.count(), 1)
        self.assertEqual(DemandObservation.objects.count(), 1)
        self.assertEqual(PublishedForecastObservation.objects.count(), 1)
        self.assertEqual(AggregateGenerationObservation.objects.get(pk=ng_cand.pk).value_mw, -25)
        self.assertEqual(FuelGenerationObservation.objects.count(), 16)
        self.assertEqual(FuelGenerationObservation.objects.get(pk=fuel_cands["FUEL_PS"].pk).value_mw, -120)
        self.assertEqual(TotalInterchangeObservation.objects.get(pk=ti_cand.pk).value_mw, -388)
        self.assertEqual(BilateralInterchangeObservation.objects.count(), 3)
        self.assertEqual(BilateralInterchangeObservation.objects.get(pk=bi_cands["MISO"].pk).value_mw, -157)
        self.assertEqual(d_cand.value_mw, 43926)
        self.assertEqual(df_cand.value_mw, 46798)

    def test_selection_pointer_shape_revisions_and_unrelated_weather_isolation(self):
        d_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.DEMAND, product="D", units="MW", description="D",
        )
        ti_series = SeriesDefinition.objects.create(
            authority=self.swpp, family=SeriesDefinition.Family.TOTAL_INTERCHANGE, product="TI", units="MW", description="TI",
        )
        rec1 = SourceRecord.objects.create(
            import_run=self.run1, locator="r1", raw_payload=self._raw_balance_payload(d="100", ti="-50"),
        )
        rec2 = SourceRecord.objects.create(
            import_run=self.run2, locator="r2", raw_payload=self._raw_balance_payload(d="105", ti="-50"),
        )
        d1 = register_candidate(series=d_series, authority_hour=self.hour, source_record=rec1, source_value_field="Demand (MW)")
        d2 = register_candidate(series=d_series, authority_hour=self.hour, source_record=rec2, source_value_field="Demand (MW)")
        ti1 = register_candidate(series=ti_series, authority_hour=self.hour, source_record=rec1, source_value_field="Total Interchange (MW)")

        # Cross-family candidate rejected by SelectionDecision.clean() and DB constraints reject multiple pointers.
        bad_sel = SelectionDecision(
            series=d_series,
            authority_hour=self.hour,
            sequence=1,
            outcome=SelectionDecision.Outcome.SELECTED,
            total_interchange_candidate=ti1,
            reviewed_evidence=evidence_snapshot(series=d_series, authority_hour=self.hour),
            reason="Wrong family pointer",
            reviewer="Test",
            decided_at=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            bad_sel.full_clean()

        with self.assertRaises(IntegrityError), transaction.atomic():
            SelectionDecision.objects.create(
                series=d_series,
                authority_hour=self.hour,
                sequence=1,
                outcome=SelectionDecision.Outcome.SELECTED,
                demand_candidate=d1,
                total_interchange_candidate=ti1,
                reviewed_evidence=evidence_snapshot(series=d_series, authority_hour=self.hour),
                reason="Two pointers violate check constraint",
                reviewer="Test",
                decided_at=timezone.now(),
            )

        # Valid explicit revision selection retains both candidates and chooses d2.
        snap = evidence_snapshot(series=d_series, authority_hour=self.hour)
        record_decision(
            series=d_series, authority_hour=self.hour, outcome=SelectionDecision.Outcome.SELECTED,
            reviewed_evidence=snap, reason="Reviewed latest revision", reviewer="Test", candidate=d2,
        )
        chosen, status = current_selection(series=d_series, authority_hour=self.hour)
        self.assertEqual((chosen.pk, status), (d2.pk, "selected"))
        self.assertEqual(DemandObservation.objects.filter(series=d_series, authority_hour=self.hour).count(), 2)

        # Unrelated weather candidate / proxy run on another table does not alter demand selection or multiply AuthorityHour.
        st = WeatherStation.objects.create(ghcnh_id="USW00013967")
        w_rec = SourceRecord.objects.create(
            import_run=self.run1,
            locator="w1",
            raw_payload={
                "STATION": "USW00013967", "DATE": "2025-07-07T00:52:00",
                "Year": "2025", "Month": "07", "Day": "07", "Hour": "00", "Minute": "52",
                "temperature": "27.8", "temperature_Measurement_Code": "", "temperature_Quality_Code": "1",
                "temperature_Report_Type": "FM15", "temperature_Source_Code": "343", "temperature_Source_Station_ID": "KOKC",
            },
        )
        WeatherObservation.objects.create(
            station=st, source_record=w_rec, observed_at_utc=self.hour.interval_start_utc + timedelta(minutes=52),
            report_type="FM15", source_code="343", source_station_id="KOKC", temperature_tenths_c=278,
        )
        self.assertEqual(AuthorityHour.objects.count(), 1)
        self.assertEqual(current_selection(series=d_series, authority_hour=self.hour)[0].pk, d2.pk)
