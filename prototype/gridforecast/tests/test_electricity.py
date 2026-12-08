"""Exact-MW, candidate-key and registration contracts (ADRs 0024/0025/0038/0041/0044/0047)."""

from datetime import UTC, datetime, timedelta
import gzip
import json
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase

from gridforecast.ingestion.eia_csv import csv_records, interval_start
from gridforecast.ingestion.eia_study import MANIFEST_NAME, PARENTS, STUDY_DIRECTORY
from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw, register_candidate
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, BilateralInterchangeObservation, DemandObservation,
    FuelGenerationObservation, ImportRun, PublishedForecastObservation, QualityIssue, SeriesDefinition, SourceArtifact,
    SourceRecord, TotalInterchangeObservation,
)
from gridforecast.models.electricity import (
    BILATERAL_COUNTERPARTY_FIELD, BILATERAL_INTERCHANGE_FIELD, EIA_API_VALUE_FIELD, FUEL_GENERATION_SOURCE_FIELDS,
)


def _study_swpp_july7_row():
    directory = settings.BASE_DIR / STUDY_DIRECTORY
    source = PARENTS[1]
    manifest = json.loads((directory / MANIFEST_NAME).read_bytes())
    entry = manifest["sources"][source.name]
    extract = entry["artifacts"][source.extract_name]
    target_hour = datetime(2025, 7, 7, tzinfo=UTC)
    with gzip.open(directory / source.extract_name, "rb") as csv_stream, \
            gzip.open(directory / source.locator_name, "rb") as loc_stream:
        csv_iter = csv_records(csv_stream)
        loc_iter = csv_records(loc_stream)
        header = next(csv_iter)[1]
        next(loc_iter)
        for (ordinal, fields, *_), (_, loc_fields, *_) in zip(csv_iter, loc_iter, strict=True):
            payload = dict(zip(header, fields, strict=True))
            if (payload["Balancing Authority"] == "SWPP"
                    and interval_start(payload["UTC Time at End of Hour"]) == target_hour):
                locator = f"{source.name}:extract-record:{ordinal}"
                original_locator = {
                    "parent_sha256": source.sha256,
                    "source_file": source.name,
                    "extract_record": loc_fields[0],
                    "parent_record": loc_fields[1],
                    "parent_line_start": loc_fields[2],
                    "parent_line_end": loc_fields[3],
                }
                return target_hour, payload, locator, original_locator, extract, source.sha256
    raise AssertionError("Expected SWPP 2025-07-07T00:00Z row not found in study EIA package.")


class WholeMWTests(SimpleTestCase):
    def test_exact_integral_text_and_signed_boundaries(self):
        for token, expected in [
            ("0", 0), ("-0.00", 0), ("-123", -123), (" +0012.000 ", 12),
            (str(-(2**63)), -(2**63)), (str(2**63 - 1), 2**63 - 1),
            ("9007199254740993", 9007199254740993), ("0" * 5000 + "17", 17),
        ]:
            with self.subTest(token=token[:30]):
                self.assertEqual(parse_whole_mw(token), expected)
                self.assertIs(type(parse_whole_mw(token)), int)

    def test_missing_is_not_zero(self):
        for token in (None, "", " \t\n"):
            with self.subTest(token=token), self.assertRaises(MWValueError) as error:
                parse_whole_mw(token)
            self.assertEqual(error.exception.code, "missing")

    def test_rejects_fractional_precision_without_rounding(self):
        for token in ("12.00001", "-0.1", "0.999999999999999999999"):
            with self.subTest(token=token), self.assertRaises(MWValueError) as error:
                parse_whole_mw(token)
            self.assertEqual(error.exception.code, "unsupported_precision")

    def test_rejects_malformed_nonfinite_and_nontext_input(self):
        for token in ("NaN", "Infinity", "-inf", "1e3", "1,000", "1_000", "abc", "1.",
                      "+", "1 2", "\u0661", 0, 1.5, True, [], {}):
            with self.subTest(token=token), self.assertRaises(MWValueError) as error:
                parse_whole_mw(token)
            self.assertEqual(error.exception.code, "invalid_numeric")

    def test_rejects_out_of_range_without_float_or_python_digit_limit(self):
        for token in (str(2**63), str(-(2**63) - 1), "9" * 5000):
            with self.subTest(token=token[:30]), self.assertRaises(MWValueError) as error:
                parse_whole_mw(token)
            self.assertEqual(error.exception.code, "invalid_numeric")


class ElectricityFixtures(TestCase):
    """Synthetic only: no downloaded rows, source claims or ordinary DB writes."""

    @classmethod
    def setUpTestData(cls):
        cls.swpp = Authority.objects.create(code="SWPP", name="Test SWPP", operating_clock="America/Chicago")
        cls.miso = Authority.objects.create(code="MISO", name="Test MISO", operating_clock="UTC-05:00")
        cls.hour = AuthorityHour.objects.create(
            authority=cls.swpp, interval_start_utc=datetime(2025, 11, 2, 6, tzinfo=UTC),
        )
        cls.next_hour = AuthorityHour.objects.create(
            authority=cls.swpp, interval_start_utc=cls.hour.interval_start_utc + timedelta(hours=1),
        )
        cls.other_hour = AuthorityHour.objects.create(authority=cls.miso, interval_start_utc=cls.hour.interval_start_utc)
        cls.demand_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="demand", product="D", units="MW", description="Synthetic demand",
        )
        cls.forecast_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="published_forecast", product="DF", units="MW", description="Synthetic DF",
        )
        cls.other_series = SeriesDefinition.objects.create(
            authority=cls.miso, family="demand", product="D", units="MW", description="Synthetic MISO demand",
        )
        cls.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=1)
        cls.import_run = ImportRun(
            artifact=cls.artifact, parser_name="synthetic", parser_version="1",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            status="succeeded", started_at=datetime(2026, 11, 13, 12, tzinfo=UTC),
            finished_at=datetime(2026, 11, 13, 13, tzinfo=UTC),
        )
        cls.import_run.full_clean()
        cls.import_run.save()

    def make_record(self, value="100", *, forecast="110", import_run=None, extra=None):
        payload = {"D": value, "DF": forecast, "ending": "synthetic UTC ending label"}
        payload.update(extra or {})
        record = SourceRecord(
            import_run=import_run or self.import_run,
            locator=f"synthetic:{SourceRecord.objects.count() + 1}",
            raw_payload=payload, original_locator={"kind": "synthetic"},
        )
        record.full_clean()
        record.save()
        return record

    def register(self, record=None, *, series=None, hour=None, field=None):
        series = series or self.demand_series
        return register_candidate(
            series=series, authority_hour=hour or self.hour,
            source_record=record or self.make_record(),
            source_value_field=field or ("D" if series.family == "demand" else "DF"),
        )

    def issue(self, *, series=None, hour=None, source_record=None, **overrides):
        fields = dict(
            series=series or self.demand_series, authority_hour=hour or self.hour,
            source_record=source_record, code="anomaly", message="Synthetic review evidence",
            created_at=datetime(2026, 11, 13, 14, tzinfo=UTC),
        )
        fields.update(overrides)
        issue = QualityIssue(**fields)
        issue.full_clean()
        issue.save()
        return issue


class ElectricityTests(ElectricityFixtures):
    def test_series_database_key_and_family_product_unit_checks(self):
        for fields in [
            dict(authority=self.swpp, family="demand", product="D", units="MW"),
            dict(authority=self.miso, family="demand", product="DF", units="MW"),
            dict(authority=self.miso, family="unknown", product="D", units="MW"),
            dict(authority=self.miso, family="published_forecast", product="DF", units="kW"),
        ]:
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SeriesDefinition.objects.create(**fields, description="Synthetic invalid/duplicate")

    def test_series_validation_and_evidence_immutability(self):
        series = SeriesDefinition.objects.get(pk=self.demand_series.pk)
        series.product = "DF"
        with self.assertRaises(ValidationError):
            series.full_clean()
        series.refresh_from_db()
        series.description = "Changed scientific definition"
        with self.assertRaises(ValidationError):
            series.full_clean()
        series.refresh_from_db()
        series.description = "  "
        with self.assertRaises(ValidationError):
            series.full_clean()

    def test_original_source_text_and_both_families_survive_registration(self):
        record = self.make_record(" +0012.000 ", forecast="-15.00")
        demand = self.register(record)
        forecast = self.register(record, series=self.forecast_series)
        self.assertEqual((demand.value_mw, forecast.value_mw), (12, -15))
        self.assertIsInstance(forecast, PublishedForecastObservation)
        self.assertEqual(demand.source_record_id, forecast.source_record_id)
        record.refresh_from_db()
        self.assertEqual(record.raw_payload["D"], " +0012.000 ")
        self.assertEqual(record.raw_payload["ending"], "synthetic UTC ending label")
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_numeric_boundaries_roundtrip_in_sqlite(self):
        for value in (0, -17, -(2**63), 2**63 - 1, 9007199254740993):
            with self.subTest(value=value):
                candidate = self.register(self.make_record(str(value)))
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)

    def test_same_candidate_reuses_identity(self):
        record = self.make_record()
        first = self.register(record)
        self.assertEqual(self.register(record).pk, first.pk)
        self.assertEqual(DemandObservation.objects.count(), 1)

    def test_database_candidate_uniqueness_and_separate_keys(self):
        record = self.make_record()
        first = self.register(record)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DemandObservation.objects.create(
                series=first.series, authority_hour=first.authority_hour,
                source_record=record, source_value_field="D", value_mw=100,
            )
        self.register(record, hour=self.next_hour)
        self.register(record, series=self.other_series, hour=self.other_hour)
        self.assertEqual(DemandObservation.objects.count(), 3)
        self.assertEqual(AuthorityHour.objects.count(), 3)

    def test_distinct_source_records_and_transform_versions_retain_candidates(self):
        first_record = self.make_record()
        first = self.register(first_record)
        second = self.register(self.make_record())
        revised_run = ImportRun(
            artifact=self.artifact, parser_name="synthetic", parser_version="2",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            status="succeeded", started_at=self.import_run.started_at,
            finished_at=self.import_run.finished_at,
        )
        revised_run.full_clean()
        revised_run.save()
        third = self.register(self.make_record(import_run=revised_run))
        self.assertEqual(len({first.pk, second.pk, third.pk}), 3)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_different_values_create_conflict_issue_without_overwriting(self):
        first = self.register(self.make_record("100"))
        second_record = self.make_record("101")
        second = self.register(second_record)
        self.register(second_record)
        first.refresh_from_db()
        self.assertEqual((first.value_mw, second.value_mw), (100, 101))
        issue = QualityIssue.objects.get()
        self.assertEqual((issue.code, issue.source_record_id), ("conflict", second_record.pk))

    def test_rejected_values_keep_raw_evidence_and_idempotent_issues(self):
        for token, code in [(None, "missing"), ("", "missing"), ("broken", "invalid_numeric"),
                            ("12.5", "unsupported_precision"), (str(2**63), "invalid_numeric")]:
            with self.subTest(token=token):
                record = self.make_record(token)
                self.assertIsNone(self.register(record))
                self.assertIsNone(self.register(record))
                issue = QualityIssue.objects.get(source_record=record)
                self.assertEqual(issue.code, code)
                self.assertEqual(record.raw_payload["D"], token)
        self.assertEqual(DemandObservation.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.count(), 5)
        self.assertEqual(SourceRecord.objects.count(), 5)

    def test_wrong_field_and_wrong_authority_are_errors_without_partial_writes(self):
        record = self.make_record()
        for fields in [dict(field="no_such_column"), dict(field=" D "), dict(field="x" * 129),
                       dict(hour=self.other_hour)]:
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.register(record, **fields)
        self.assertEqual(DemandObservation.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_array_payload_is_preserved_but_not_a_named_column_candidate(self):
        record = SourceRecord(import_run=self.import_run, locator="array", raw_payload=["100"], original_locator={})
        record.full_clean()
        record.save()
        with self.assertRaises(ValidationError):
            self.register(record)
        self.assertEqual(SourceRecord.objects.get(pk=record.pk).raw_payload, ["100"])

    def test_contradictory_identity_reuse_is_an_error(self):
        record = self.make_record(extra={"other": "100"})
        first = self.register(record)
        with self.assertRaises(ValidationError):
            self.register(record, field="other")
        first.refresh_from_db()
        self.assertEqual(first.source_value_field, "D")
        self.assertEqual(DemandObservation.objects.count(), 1)

    def test_registration_reloads_persisted_inputs(self):
        record = self.make_record()
        record.raw_payload["D"] = "999"
        self.assertEqual(self.register(record).value_mw, 100)
        self.assertEqual(SourceRecord.objects.get(pk=record.pk).raw_payload["D"], "100")

    def test_candidate_full_clean_checks_family_authority_source_and_immutability(self):
        record = self.make_record()
        for fields in [dict(series=self.forecast_series), dict(authority_hour=self.other_hour),
                       dict(source_value_field="missing"), dict(value_mw=99)]:
            base = dict(series=self.demand_series, authority_hour=self.hour, source_record=record,
                        source_value_field="D", value_mw=100)
            base.update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                DemandObservation(**base).full_clean()
        candidate = self.register(record)
        candidate.source_value_field = "DF"
        candidate.value_mw = 110
        with self.assertRaises(ValidationError):
            candidate.full_clean()

    def test_full_clean_does_not_automatically_run_on_save(self):
        # Deliberately unsupported direct write: SQL cannot check a cross-table family.
        bad = DemandObservation.objects.create(
            series=self.forecast_series, authority_hour=self.other_hour,
            source_record=self.make_record(), source_value_field="missing", value_mw=7,
        )
        with self.assertRaises(ValidationError):
            bad.full_clean()
        self.assertEqual(DemandObservation.objects.get(pk=bad.pk).value_mw, 7)

    def test_quality_issue_validation_and_database_code_check(self):
        issue = self.issue()
        issue.message = "Rewritten evidence"
        with self.assertRaises(ValidationError):
            issue.full_clean()
        with self.assertRaises(ValidationError):
            self.issue(created_at=datetime(2026, 11, 13, 14))
        with self.assertRaises(ValidationError):
            self.issue(hour=self.other_hour)
        with self.assertRaises(ValidationError):
            self.issue(message=" ")
        with self.assertRaises(IntegrityError), transaction.atomic():
            QualityIssue.objects.create(
                series=self.demand_series, authority_hour=self.hour,
                code="unknown", message="Invalid code", created_at=issue.created_at,
            )

    def test_candidate_and_issue_lineage_is_protected(self):
        record = self.make_record()
        self.register(record)
        self.issue(source_record=record)
        for parent in (record, self.hour, self.demand_series, self.import_run, self.artifact):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_conflict_issue_failure_rolls_back_new_candidate(self):
        self.register(self.make_record("100"))
        record = self.make_record("101")
        with patch("gridforecast.ingestion.electricity._record_issue", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                self.register(record)
        self.assertEqual(list(DemandObservation.objects.values_list("value_mw", flat=True)), [100])
        self.assertEqual(QualityIssue.objects.count(), 0)
        self.assertTrue(SourceRecord.objects.filter(pk=record.pk).exists())

    def test_pending_import_registration_does_not_mark_it_succeeded(self):
        self.import_run.status = "pending"
        self.import_run.finished_at = None
        self.import_run.full_clean()
        self.import_run.save()
        self.register(self.make_record())
        self.import_run.refresh_from_db()
        self.assertEqual(self.import_run.status, "pending")


class AggregateGenerationTests(ElectricityFixtures):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.generation_series = SeriesDefinition(
            authority=cls.swpp, family=SeriesDefinition.Family.AGGREGATE_GENERATION,
            product="NG", units="MW", description="Synthetic aggregate net generation",
        )
        cls.generation_series.full_clean()
        cls.generation_series.save()

    def candidate(self, *, token="100", value_mw=100, field="Net Generation (MW)"):
        return AggregateGenerationObservation(
            series=self.generation_series, authority_hour=self.hour,
            source_record=self.make_record(extra={field: token}),
            source_value_field=field, value_mw=value_mw,
        )

    def test_generation_series_requires_matching_product_and_units(self):
        for family, product, units in [
            ("aggregate_generation", "D", "MW"),
            ("published_forecast", "NG", "MW"),
            ("aggregate_generation", "NG", "kW"),
        ]:
            with self.subTest(family=family, product=product, units=units):
                series = SeriesDefinition(
                    authority=self.miso, family=family, product=product, units=units,
                    description="Synthetic series with the wrong product or units",
                )
                with self.assertRaises(ValidationError):
                    series.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    series.save()

    def test_reported_fields_and_signed_values_roundtrip_exactly(self):
        for field, token, value in [
            ("Net Generation (MW)", " +0012.000 ", 12),
            ("Net generation", "-0.00", 0),
            ("Net generation", "-17", -17),
            ("Net Generation (MW)", str(-(2**63)), -(2**63)),
            ("Net Generation (MW)", str(2**63 - 1), 2**63 - 1),
        ]:
            with self.subTest(field=field, token=token):
                candidate = self.candidate(token=token, value_mw=value, field=field)
                candidate.full_clean()
                candidate.save()
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)
                self.assertEqual(candidate.source_record.raw_payload[field], token)

    def test_adjusted_and_imputed_fields_cannot_be_stored_as_reported_values(self):
        for field in ("Net Generation (MW) (Adjusted)", "Imputed net generation"):
            with self.subTest(field=field):
                candidate = self.candidate(field=field)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("source_value_field", error.exception.message_dict)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    candidate.save()

    def test_invalid_source_tokens_are_preserved_without_candidates(self):
        for token in ("", "12.5", "broken", str(2**63)):
            with self.subTest(token=token):
                candidate = self.candidate(token=token)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("value_mw", error.exception.message_dict)
                candidate.source_record.refresh_from_db()
                self.assertEqual(candidate.source_record.raw_payload[candidate.source_value_field], token)
        self.assertEqual(AggregateGenerationObservation.objects.count(), 0)

    def test_candidate_validates_links_and_agreement_with_raw_value(self):
        for field, value in [
            ("series", self.demand_series),
            ("authority_hour", self.other_hour),
            ("source_value_field", "Net generation"),
            ("value_mw", 200),
        ]:
            with self.subTest(field=field):
                candidate = self.candidate()
                setattr(candidate, field, value)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn(field, error.exception.message_dict)

    def test_candidate_revisions_are_unique_by_source_and_keep_the_same_hour(self):
        first = self.candidate()
        first.full_clean()
        first.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            AggregateGenerationObservation.objects.create(
                series=first.series, authority_hour=first.authority_hour, source_record=first.source_record,
                source_value_field=first.source_value_field, value_mw=first.value_mw,
            )
        revision = self.candidate(token="101", value_mw=101)
        revision.full_clean()
        revision.save()
        self.assertEqual(
            list(AggregateGenerationObservation.objects.filter(
                series=self.generation_series, authority_hour=self.hour,
            ).order_by("pk").values_list("value_mw", flat=True)),
            [100, 101],
        )
        self.assertEqual(AuthorityHour.objects.count(), 3)

    def test_stored_candidate_is_immutable_and_protects_its_lineage(self):
        candidate = self.candidate()
        candidate.full_clean()
        candidate.save()
        candidate.source_record = self.candidate().source_record
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("source_record_id", error.exception.message_dict)
        candidate.refresh_from_db()
        for parent in (candidate.source_record, self.hour, self.generation_series):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_registration_reuses_valid_reported_fields_and_rejects_substitutes(self):
        record = self.make_record(extra={"Net generation": "-17", "Imputed net generation": ""})
        arguments = dict(series=self.generation_series, authority_hour=self.hour, source_record=record)
        candidate = register_candidate(**arguments, source_value_field="Net generation")
        self.assertEqual(candidate.value_mw, -17)
        self.assertEqual(register_candidate(**arguments, source_value_field="Net generation"), candidate)
        with self.assertRaises(ValidationError) as error:
            register_candidate(**arguments, source_value_field="Imputed net generation")
        self.assertIn("source_value_field", error.exception.message_dict)
        self.assertEqual(AggregateGenerationObservation.objects.count(), 1)
        self.assertFalse(QualityIssue.objects.exists())


class FuelGenerationTests(ElectricityFixtures):
    gas_field = "Net Generation (MW) from Natural Gas"
    wind_field = "Net Generation (MW) from Wind without Integrated Battery Storage"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gas_series = cls.make_series("FUEL_NG")
        cls.wind_series = cls.make_series("FUEL_WND")
        cls.battery_series = cls.make_series("FUEL_BAT")

    @classmethod
    def make_series(cls, product):
        series = SeriesDefinition(
            authority=cls.swpp, family=SeriesDefinition.Family.FUEL_GENERATION,
            product=product, units="MW", description=f"Test series {product}",
        )
        series.full_clean()
        series.save()
        return series

    def candidate(self, *, field=None, token="100", value_mw=100, series=None, authority_hour=None, source_record=None):
        field = self.gas_field if field is None else field
        if source_record is None:
            source_record = self.make_record(extra={field: token})
        return FuelGenerationObservation(
            series=series or self.gas_series, authority_hour=authority_hour or self.hour,
            source_record=source_record, source_value_field=field, value_mw=value_mw,
        )

    def test_registration_checks_fuel_product_before_creating_numeric_diagnostics(self):
        for field, token in ((self.wind_field, "8"), ("NG: WND", ""), (f"{self.gas_field} (Adjusted)", "bad")):
            with self.subTest(field=field):
                record = self.make_record(extra={field: token})
                with self.assertRaises(ValidationError) as error:
                    self.register(record, series=self.gas_series, field=field)
                self.assertIn("source_value_field", error.exception.message_dict)
        self.assertFalse(FuelGenerationObservation.objects.exists())
        self.assertFalse(QualityIssue.objects.exists())

        record = self.make_record(extra={self.gas_field: "", self.wind_field: "-8"})
        self.assertIsNone(self.register(record, series=self.gas_series, field=self.gas_field))
        self.assertIsNone(self.register(record, series=self.gas_series, field=self.gas_field))
        issue = QualityIssue.objects.get()
        self.assertEqual((issue.series, issue.authority_hour, issue.source_record, issue.code),
                         (self.gas_series, self.hour, record, "missing"))
        candidate = self.register(record, series=self.wind_series, field=self.wind_field)
        self.assertIsInstance(candidate, FuelGenerationObservation)
        self.assertEqual((candidate.value_mw, candidate.source_record), (-8, record))
        self.assertEqual(self.register(record, series=self.wind_series, field=self.wind_field), candidate)

    def test_series_requires_a_known_fuel_product_and_mw_units(self):
        for family, product, units in [
            ("fuel_generation", "NG", "MW"),
            ("fuel_generation", "FUEL_NEW", "MW"),
            ("fuel_generation", "FUEL_WND", "kW"),
            ("aggregate_generation", "FUEL_NG", "MW"),
            ("fuel_generation", "FUEL_NG", "MW"),  # Already exists for SWPP.
        ]:
            with self.subTest(family=family, product=product, units=units):
                series = SeriesDefinition(
                    authority=self.swpp, family=family, product=product, units=units,
                    description="Test series",
                )
                with self.assertRaises(ValidationError):
                    series.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    series.save()

    def test_authentic_fuel_candidates_share_the_hour_and_original_source_row(self):
        start, payload, locator, original_locator, extract, _ = _study_swpp_july7_row()
        self.assertEqual(start, datetime(2025, 7, 7, tzinfo=UTC))
        self.assertEqual(original_locator["parent_record"], "216567")
        published_fields = {
            field for field in payload
            if field.startswith("Net Generation (MW) from ") and not field.endswith(("(Imputed)", "(Adjusted)"))
        }
        self.assertEqual(len(FUEL_GENERATION_SOURCE_FIELDS), 16)
        self.assertEqual({bulk for bulk, _ in FUEL_GENERATION_SOURCE_FIELDS.values()}, published_fields)

        artifact = SourceArtifact.objects.create(sha256=extract["sha256"], byte_size=extract["byte_size"])
        run = ImportRun.objects.create(
            artifact=artifact, parser_name="fuel-model-test", parser_version="1",
            configuration_sha256=configuration_identity({})[1],
            status=ImportRun.Status.SUCCEEDED, started_at=start, finished_at=start, record_count=1,
        )
        record = SourceRecord(import_run=run, locator=locator, raw_payload=payload, original_locator=original_locator)
        record.full_clean()
        record.save()
        hour = AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=start)
        for series, field, value in (
            (self.gas_series, self.gas_field, 17636),
            (self.wind_series, self.wind_field, 5766),
        ):
            with self.subTest(product=series.product):
                candidate = self.candidate(
                    series=series, authority_hour=hour, source_record=record, field=field, value_mw=value,
                )
                candidate.full_clean()
                candidate.save()
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)
                self.assertEqual(candidate.source_record.raw_payload[field], str(value))
                self.assertEqual(candidate.source_record.original_locator["parent_record"], "216567")
        self.assertEqual(FuelGenerationObservation.objects.filter(
            authority_hour=hour, source_record=record,
        ).count(), 2)

    def test_reported_workbook_values_preserve_sign_and_zero(self):
        for token, value in [("-17", -17), ("-0.00", 0), ("+0012.000", 12),
                             (str(-(2**63)), -(2**63)), (str(2**63 - 1), 2**63 - 1)]:
            with self.subTest(token=token):
                candidate = self.candidate(series=self.battery_series, field="NG: BAT", token=token, value_mw=value)
                candidate.full_clean()
                candidate.save()
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)
                self.assertEqual(candidate.source_record.raw_payload["NG: BAT"], token)

    def test_adjusted_imputed_and_aggregate_fields_cannot_be_fuel_values(self):
        for field in (f"{self.gas_field} (Adjusted)", "Imputed NG Gen", "Net Generation (MW)"):
            with self.subTest(field=field):
                candidate = self.candidate(field=field)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("source_value_field", error.exception.message_dict)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    candidate.save()

    def test_candidate_matches_its_series_hour_source_field_and_raw_value(self):
        for invalid_field, overrides in [
            ("series", {"series": self.demand_series}),
            ("authority_hour", {"authority_hour": self.other_hour}),
            ("source_value_field", {"field": self.wind_field}),
            ("source_value_field", {"field": "NG: WND"}),
            ("source_value_field", {"source_record": self.make_record()}),
            ("value_mw", {"value_mw": 200}),
        ]:
            with self.subTest(invalid_field=invalid_field, overrides=overrides):
                candidate = self.candidate(**overrides)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn(invalid_field, error.exception.message_dict)

    def test_invalid_source_text_remains_available_without_a_numeric_candidate(self):
        for token in ("", "-12.5", "broken", str(2**63)):
            with self.subTest(token=token):
                candidate = self.candidate(token=token)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("value_mw", error.exception.message_dict)
                candidate.source_record.refresh_from_db()
                self.assertEqual(candidate.source_record.raw_payload[self.gas_field], token)
        self.assertFalse(FuelGenerationObservation.objects.exists())

    def test_equal_and_conflicting_revisions_keep_distinct_sources(self):
        original = self.candidate()
        original.full_clean()
        original.save()
        duplicate = self.candidate(source_record=original.source_record)
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()

        for value in (100, 101):
            revision = self.candidate(token=str(value), value_mw=value)
            revision.full_clean()
            revision.save()
        revisions = FuelGenerationObservation.objects.filter(series=self.gas_series, authority_hour=self.hour)
        self.assertEqual(list(revisions.order_by("pk").values_list("value_mw", flat=True)), [100, 100, 101])
        self.assertEqual(revisions.values("source_record_id").distinct().count(), 3)
        self.assertEqual(AuthorityHour.objects.count(), 3)

    def test_candidate_evidence_is_immutable_and_protected(self):
        candidate = self.candidate()
        candidate.full_clean()
        candidate.save()
        candidate.source_record = self.make_record(extra={self.gas_field: "100"})
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("source_record_id", error.exception.message_dict)
        candidate.refresh_from_db()
        for parent in (candidate.source_record, candidate.authority_hour, candidate.series):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()


class TotalInterchangeTests(ElectricityFixtures):
    bulk_field = "Total Interchange (MW)"
    workbook_field = "Total interchange"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.interchange_series = SeriesDefinition(
            authority=cls.swpp, family=SeriesDefinition.Family.TOTAL_INTERCHANGE,
            product="TI", units="MW", description="Test reported total interchange",
        )
        cls.interchange_series.full_clean()
        cls.interchange_series.save()

    def candidate(self, token="-18", value_mw=-18, *, field=bulk_field):
        return TotalInterchangeObservation(
            series=self.interchange_series, authority_hour=self.hour,
            source_record=self.make_record(extra={field: token}),
            source_value_field=field, value_mw=value_mw,
        )

    def test_registration_accepts_reported_fields_and_links_blank_issues(self):
        for field in (self.bulk_field, self.workbook_field):
            with self.subTest(field=field):
                record = self.make_record(extra={field: "-18.00"})
                candidate = self.register(record, series=self.interchange_series, field=field)
                self.assertEqual((candidate.value_mw, candidate.source_value_field), (-18, field))
                self.assertEqual(self.register(record, series=self.interchange_series, field=field), candidate)

                blank = self.make_record(extra={field: ""})
                self.assertIsNone(self.register(blank, series=self.interchange_series, field=field))
                issue = QualityIssue.objects.get(source_record=blank)
                self.assertEqual((issue.series, issue.authority_hour, issue.code),
                                 (self.interchange_series, self.hour, "missing"))
                self.assertTrue(issue.message.startswith(f"{field}:"))
        self.assertEqual(TotalInterchangeObservation.objects.count(), 2)

    def test_registration_rejects_substitute_fields_before_numeric_validation(self):
        for field in ("Total Interchange (MW) (Adjusted)", "Total Interchange (MW) (Imputed)", "Sum(Valid DIBAs) (MW)"):
            for token in ("17", ""):
                with self.subTest(field=field, token=token):
                    record = self.make_record(extra={self.bulk_field: "-18", field: token})
                    with self.assertRaises(ValidationError) as error:
                        self.register(record, series=self.interchange_series, field=field)
                    self.assertIn("source_value_field", error.exception.message_dict)
        self.assertFalse(TotalInterchangeObservation.objects.exists())
        self.assertFalse(QualityIssue.objects.exists())

    def test_series_requires_ti_and_mw_units(self):
        for family, product, units in (
            ("total_interchange", "NG", "MW"),
            ("aggregate_generation", "TI", "MW"),
            ("total_interchange", "TI", "kW"),
            ("total_interchange", "TI", "MW"),  # Already defined for SWPP.
        ):
            with self.subTest(family=family, product=product, units=units):
                series = SeriesDefinition(
                    authority=self.swpp, family=family, product=product, units=units, description="Test series",
                )
                with self.assertRaises(ValidationError):
                    series.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    series.save()

    def test_reported_fields_preserve_both_signs_zero_and_exact_bounds(self):
        for field, token, value in (
            (self.bulk_field, "-18", -18),
            (self.workbook_field, "+12.000", 12),
            (self.workbook_field, "-0.00", 0),
            (self.bulk_field, str(-(2**63)), -(2**63)),
            (self.bulk_field, str(2**63 - 1), 2**63 - 1),
        ):
            with self.subTest(field=field, token=token):
                candidate = self.candidate(token, value, field=field)
                candidate.full_clean()
                candidate.save()
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)
                self.assertEqual(candidate.source_record.raw_payload[field], token)

    def test_adjusted_imputed_and_neighbor_values_cannot_be_reported_totals(self):
        for field in ("Total Interchange (MW) (Adjusted)", "Imputed total interchange", "Sum(Valid DIBAs) (MW)", "MISO"):
            with self.subTest(field=field):
                candidate = self.candidate(field=field)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("source_value_field", error.exception.message_dict)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    candidate.save()

    def test_invalid_source_text_stays_in_the_raw_record(self):
        for token in ("", "-12.5", "broken", str(2**63), str(-(2**63) - 1)):
            with self.subTest(token=token):
                candidate = self.candidate(token)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("value_mw", error.exception.message_dict)
                candidate.source_record.refresh_from_db()
                self.assertEqual(candidate.source_record.raw_payload[self.bulk_field], token)
        self.assertFalse(TotalInterchangeObservation.objects.exists())

    def test_candidate_requires_matching_family_authority_field_and_value(self):
        for field, invalid_value in (
            ("series", self.demand_series),
            ("authority_hour", self.other_hour),
            ("source_value_field", self.workbook_field),  # Missing from the raw record.
            ("value_mw", 18),
        ):
            with self.subTest(field=field):
                candidate = self.candidate()
                setattr(candidate, field, invalid_value)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn(field, error.exception.message_dict)

    def test_equal_and_conflicting_revisions_retain_distinct_source_records(self):
        for value in (-18, -18, 18):
            candidate = self.candidate(str(value), value)
            candidate.full_clean()
            candidate.save()
        revisions = TotalInterchangeObservation.objects.filter(series=self.interchange_series, authority_hour=self.hour)
        self.assertEqual(list(revisions.order_by("pk").values_list("value_mw", flat=True)), [-18, -18, 18])
        self.assertEqual(revisions.values("source_record_id").distinct().count(), 3)
        self.assertEqual(AuthorityHour.objects.count(), 3)

        with self.assertRaises(IntegrityError), transaction.atomic():
            TotalInterchangeObservation.objects.create(
                series=candidate.series, authority_hour=candidate.authority_hour,
                source_record=candidate.source_record, source_value_field=candidate.source_value_field,
                value_mw=candidate.value_mw,
            )

    def test_stored_candidate_is_immutable_and_protects_its_evidence(self):
        candidate = self.candidate()
        candidate.full_clean()
        candidate.save()
        candidate.source_record = self.make_record(extra={self.bulk_field: "-18"})
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("source_record_id", error.exception.message_dict)
        candidate.refresh_from_db()
        for parent in (candidate.source_record, candidate.authority_hour, candidate.series):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_authentic_reported_total_retains_its_parent_record_and_utc_hour(self):
        start, payload, locator, original_locator, extract, parent_sha256 = _study_swpp_july7_row()
        artifact = SourceArtifact.objects.create(sha256=extract["sha256"], byte_size=extract["byte_size"])
        run = ImportRun.objects.create(
            artifact=artifact, parser_name="interchange-model-test", parser_version="1",
            configuration_sha256=configuration_identity({})[1],
            status=ImportRun.Status.SUCCEEDED, started_at=start, finished_at=start, record_count=1,
        )
        record = SourceRecord(import_run=run, locator=locator, raw_payload=payload, original_locator=original_locator)
        record.full_clean()
        record.save()
        hour = AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=start)
        candidate = TotalInterchangeObservation(
            series=self.interchange_series, authority_hour=hour, source_record=record,
            source_value_field=self.bulk_field, value_mw=15,
        )
        candidate.full_clean()
        candidate.save()
        candidate.refresh_from_db()

        self.assertEqual(candidate.value_mw, 15)
        self.assertEqual(candidate.authority_hour.interval_start_utc, datetime(2025, 7, 7, tzinfo=UTC))
        original = candidate.source_record
        self.assertEqual(original.raw_payload[self.bulk_field], "15")
        self.assertEqual(original.raw_payload["UTC Time at End of Hour"], "07/07/2025 1:00:00 AM")
        self.assertEqual(original.original_locator["parent_record"], "216567")
        self.assertEqual(original.original_locator["parent_sha256"], parent_sha256)


class BilateralInterchangeTests(ElectricityFixtures):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.swpp_aeci = cls.series_for(cls.swpp, "AECI")
        cls.swpp_miso = cls.series_for(cls.swpp, "MISO")
        cls.miso_swpp = cls.series_for(cls.miso, "SWPP")

    @staticmethod
    def series_for(authority, counterparty):
        series = SeriesDefinition(
            authority=authority, family=SeriesDefinition.Family.BILATERAL_INTERCHANGE, product="BI", units="MW",
            counterparty_code=counterparty, description="Reported bilateral interchange",
        )
        series.full_clean()
        series.save()
        return series

    def candidate(self, token="-18", value_mw=-18, *, series=None, hour=None, extra=None):
        series = series or self.swpp_aeci
        payload = {
            "Balancing Authority": series.authority.code,
            BILATERAL_COUNTERPARTY_FIELD: series.counterparty_code,
            BILATERAL_INTERCHANGE_FIELD: token,
            "UTC Time at End of Hour": "11/02/2025 7:00:00 AM",
        }
        payload.update(extra or {})
        return BilateralInterchangeObservation(
            series=series, authority_hour=hour or self.hour, source_record=self.make_record(extra=payload),
            source_value_field=BILATERAL_INTERCHANGE_FIELD, value_mw=value_mw,
        )

    def test_series_database_shape_and_identity(self):
        for overrides in (
            {},  # Duplicate SWPP–AECI series.
            {"counterparty_code": ""},
            {"counterparty_code": "PNM", "product": "TI"},
            {"counterparty_code": "PNM", "units": "kW"},
            {"family": "total_interchange", "product": "TI"},
            {"counterparty_code": "", "family": "total_interchange"},
        ):
            with self.subTest(overrides=overrides):
                fields = {"family": "bilateral_interchange", "product": "BI", "units": "MW",
                          "counterparty_code": "AECI", **overrides}
                series = SeriesDefinition(authority=self.swpp, description="Test series", **fields)
                with self.assertRaises(ValidationError):
                    series.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    series.save()

        self.assertEqual(self.demand_series.counterparty_code, "")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SeriesDefinition.objects.filter(pk=self.demand_series.pk).update(counterparty_code="AECI")

    def test_series_requires_a_distinct_canonical_code_and_protects_the_key(self):
        for code in ("", "A", "aeci", "A C", "ÅECI", "ABCDE", "SWPP"):
            with self.subTest(code=code), self.assertRaises(ValidationError) as error:
                self.series_for(self.swpp, code)
            self.assertIn("counterparty_code", error.exception.message_dict)

        self.assertFalse(Authority.objects.filter(code="AECI").exists())
        self.assertIn("SWPP to AECI", str(self.swpp_aeci))
        self.swpp_aeci.counterparty_code = "PNM"
        with self.assertRaises(ValidationError) as error:
            self.swpp_aeci.full_clean()
        self.assertIn("counterparty_code", error.exception.message_dict)

    def test_neighbors_and_reporting_perspectives_share_the_existing_hour_spine(self):
        for series, hour, value in (
            (self.swpp_aeci, self.hour, -18), (self.swpp_miso, self.hour, 0),
            (self.miso_swpp, self.other_hour, 21),
        ):
            candidate = self.candidate(str(value), value, series=series, hour=hour)
            candidate.full_clean()
            candidate.save()

        self.assertEqual(
            set(BilateralInterchangeObservation.objects.values_list(
                "series__authority__code", "series__counterparty_code", "value_mw",
            )),
            {("SWPP", "AECI", -18), ("SWPP", "MISO", 0), ("MISO", "SWPP", 21)},
        )
        self.assertEqual(BilateralInterchangeObservation.objects.filter(authority_hour=self.hour).count(), 2)
        self.assertEqual(AuthorityHour.objects.count(), 3)

    def test_exact_signed_bounds_and_workbook_neighbor_columns(self):
        for value in (-(2**63), 2**63 - 1, 0, 19):
            with self.subTest(value=value):
                token = f"{value}.00"
                source = self.make_record(extra={
                    "BA": "SWPP", "UTC time": "2025-11-02T07:00:00", "AECI": token, "MISO": "22",
                })
                candidate = BilateralInterchangeObservation(
                    series=self.swpp_aeci, authority_hour=self.hour, source_record=source,
                    source_value_field="AECI", value_mw=value,
                )
                candidate.full_clean()
                candidate.save()
                candidate.refresh_from_db()
                self.assertEqual(candidate.value_mw, value)
                self.assertEqual(candidate.source_record.raw_payload["AECI"], token)

    def test_bulk_candidate_validates_source_and_foreign_key_alignment(self):
        for field, changes in (
            ("source_record", {"extra": {"Balancing Authority": "MISO"}}),
            ("source_record", {"extra": {BILATERAL_COUNTERPARTY_FIELD: "ERCO"}}),
            ("authority_hour", {"extra": {"UTC Time at End of Hour": "11/02/2025 7:30:00 AM"}}),
            ("authority_hour", {"hour": self.next_hour}),
            ("authority_hour", {"hour": self.other_hour}),
            ("value_mw", {"value_mw": 18}),
        ):
            with self.subTest(field=field, changes=changes), self.assertRaises(ValidationError) as error:
                self.candidate(**changes).full_clean()
            self.assertIn(field, error.exception.message_dict)

        candidate = self.candidate()
        candidate.series = self.demand_series
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("series", error.exception.message_dict)

    def test_rejects_substitute_fields_including_a_different_workbook_neighbor(self):
        for field in ("Total Interchange (MW)", "Sum(Valid DIBAs) (MW)", "Interchange (MW) (Adjusted)", "AECI"):
            with self.subTest(field=field), self.assertRaises(ValidationError) as error:
                candidate = self.candidate(extra={field: "-18"})
                candidate.source_value_field = field
                candidate.full_clean()
            self.assertIn("source_value_field", error.exception.message_dict)

        candidate = BilateralInterchangeObservation(
            series=self.swpp_aeci, authority_hour=self.hour,
            source_record=self.make_record(extra={
                "BA": "SWPP", "UTC time": "2025-11-02T07:00:00", "AECI": "-18", "MISO": "-18",
            }),
            source_value_field="MISO", value_mw=-18,
        )
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("source_value_field", error.exception.message_dict)

    def test_workbook_requires_its_reporter_and_original_utc_hour_ending(self):
        for reporter, label, expected_error in (
            ("MISO", "2025-11-02T07:00:00", "source_record"),
            ("SWPP", "2025-11-02T06:00:00", "authority_hour"),
            ("SWPP", "2025-11-02T07:00:00-05:00", "authority_hour"),
            ("SWPP", "2025-02-30T07:00:00", "authority_hour"),
            ("SWPP", "0001-01-01T00:00:00", "authority_hour"),
        ):
            with self.subTest(reporter=reporter, label=label):
                candidate = BilateralInterchangeObservation(
                    series=self.swpp_aeci, authority_hour=self.hour,
                    source_record=self.make_record(extra={"BA": reporter, "UTC time": label, "AECI": "-18"}),
                    source_value_field="AECI", value_mw=-18,
                )
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn(expected_error, error.exception.message_dict)

    def test_invalid_numeric_tokens_remain_source_evidence(self):
        for token in (None, "", "-12.5", "broken", str(2**63), str(-(2**63) - 1)):
            with self.subTest(token=token):
                candidate = self.candidate(token)
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn("value_mw", error.exception.message_dict)
                candidate.source_record.refresh_from_db()
                self.assertEqual(candidate.source_record.raw_payload[BILATERAL_INTERCHANGE_FIELD], token)
        self.assertFalse(BilateralInterchangeObservation.objects.exists())

    def test_revisions_with_distinct_sources_coexist_and_duplicate_keys_fail(self):
        for value in (-18, -18, 25):
            candidate = self.candidate(str(value), value)
            candidate.full_clean()
            candidate.save()

        revisions = BilateralInterchangeObservation.objects.filter(series=self.swpp_aeci, authority_hour=self.hour)
        self.assertEqual(list(revisions.order_by("pk").values_list("value_mw", flat=True)), [-18, -18, 25])
        self.assertEqual(revisions.values("source_record_id").distinct().count(), 3)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BilateralInterchangeObservation.objects.create(
                series=candidate.series, authority_hour=candidate.authority_hour, source_record=candidate.source_record,
                source_value_field=candidate.source_value_field, value_mw=candidate.value_mw,
            )

    def test_candidate_evidence_is_immutable_and_protected(self):
        candidate = self.candidate()
        candidate.full_clean()
        candidate.save()
        candidate.source_record = self.candidate().source_record
        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()
        self.assertIn("source_record_id", error.exception.message_dict)
        candidate.refresh_from_db()
        for parent in (candidate.series, candidate.authority_hour, candidate.source_record):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_archived_swpp_miso_anchor_retains_original_row_and_signed_flow(self):
        # Captured from the verified 2025 July–December INTERCHANGE parent at record 1085892 (ADR-0047).
        payload = {
            "Balancing Authority": "SWPP", "Data Date": "07/06/2025", "Hour Number": "20",
            "Directly Interconnected Balancing Authority": "MISO", "Interchange (MW)": "-157",
            "Local Time at End of Hour": "07/06/2025 8:00:00 PM", "UTC Time at End of Hour": "07/07/2025 1:00:00 AM",
            "Region": "CENT", "DIBA_Region": "MIDW",
        }
        parent_sha256 = "6e9a627d9266975a65cf6a14f39a532332288d06c0ec1c228200585beecf13be"
        instant = datetime(2025, 7, 7, tzinfo=UTC)
        artifact = SourceArtifact.objects.create(sha256=parent_sha256, byte_size=104382552)
        run = ImportRun.objects.create(
            artifact=artifact, parser_name="bilateral-model-test", parser_version="1",
            configuration_sha256=configuration_identity({})[1], status=ImportRun.Status.SUCCEEDED,
            started_at=instant, finished_at=instant, record_count=1,
        )
        record = SourceRecord(
            import_run=run, locator="eia-test:1085892", raw_payload=payload,
            original_locator={"parent_record": "1085892", "parent_sha256": parent_sha256},
        )
        record.full_clean()
        record.save()
        hour = AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)
        candidate = BilateralInterchangeObservation(
            series=self.swpp_miso, authority_hour=hour, source_record=record,
            source_value_field=BILATERAL_INTERCHANGE_FIELD, value_mw=-157,
        )
        candidate.full_clean()
        candidate.save()
        candidate.refresh_from_db()

        self.assertEqual(candidate.value_mw, -157)
        self.assertEqual(candidate.authority_hour.interval_start_utc, instant)
        self.assertEqual(candidate.series.counterparty_code, "MISO")
        original = candidate.source_record
        self.assertEqual(original.raw_payload, payload)
        self.assertEqual(original.original_locator,
                         {"parent_record": "1085892", "parent_sha256": original.import_run.artifact.sha256})

    def test_workbook_accepts_excel_utc_serial_when_import_epoch_recorded(self):
        instant = datetime(2025, 1, 1, tzinfo=UTC)
        jan1_hour = AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)
        artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=128)
        run = ImportRun.objects.create(
            artifact=artifact, parser_name="bilateral-wb-serial-test", parser_version="1",
            configuration={"source_format": {"epoch": "1900"}},
            configuration_sha256=configuration_identity({"source_format": {"epoch": "1900"}})[1],
            status=ImportRun.Status.SUCCEEDED, started_at=instant, finished_at=instant, record_count=1,
        )
        record = SourceRecord.objects.create(
            import_run=run, locator="SWPP.xlsx:Published Hourly Data:row:83325",
            raw_payload={"BA": "SWPP", "UTC time": "45658.041666666664", "MISO": "-1095"},
            original_locator={"row": "83325"},
        )
        candidate = BilateralInterchangeObservation(
            series=self.swpp_miso, authority_hour=jan1_hour, source_record=record,
            source_value_field="MISO", value_mw=-1095,
        )
        candidate.full_clean()

        for bad_label in ("45658.083333333336", "not-a-serial"):
            bad_record = SourceRecord.objects.create(
                import_run=run, locator=f"bad-{bad_label}",
                raw_payload={"BA": "SWPP", "UTC time": bad_label, "MISO": "-1095"},
            )
            bad = BilateralInterchangeObservation(
                series=self.swpp_miso, authority_hour=jan1_hour, source_record=bad_record,
                source_value_field="MISO", value_mw=-1095,
            )
            with self.assertRaises(ValidationError) as error:
                bad.full_clean()
            self.assertIn("authority_hour", error.exception.message_dict)


class EIAApiSourceFieldTests(ElectricityFixtures):
    """Verify Migration 0023 'value' source field and EIA API v2 candidate validators."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ng_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="aggregate_generation", product="NG", units="MW", description="API NG",
        )
        cls.fuel_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="fuel_generation", product="FUEL_WND", units="MW", description="API WND",
        )
        cls.ti_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="total_interchange", product="TI", units="MW", description="API TI",
        )
        cls.bi_series = SeriesDefinition.objects.create(
            authority=cls.swpp,
            family="bilateral_interchange",
            product="BI",
            counterparty_code="MISO",
            units="MW",
            description="API BI",
        )

    def _api_record(self, payload):
        return self.make_record(extra=payload)

    def test_accepts_authentic_eia_api_v2_payloads_across_all_six_families(self):
        # self.hour is 2025-11-02T06:00Z, so UTC hour-ending period is 2025-11-02T07.
        period = "2025-11-02T07"
        cases = [
            (self.demand_series, {"period": period, "respondent": "SWPP", "type": "D", "value": "31200"}),
            (self.forecast_series, {"period": period, "respondent": "SWPP", "type": "DF", "value": "31050"}),
            (self.ng_series, {"period": period, "respondent": "SWPP", "type": "NG", "value": "30800"}),
            (self.fuel_series, {"period": period, "respondent": "SWPP", "fueltype": "WND", "value": "11400"}),
            (self.ti_series, {"period": period, "respondent": "SWPP", "type": "TI", "value": "-400"}),
            (self.bi_series, {"period": period, "fromba": "SWPP", "toba": "MISO", "value": "-157"}),
        ]
        for series, payload in cases:
            with self.subTest(family=series.family, product=series.product):
                record = SourceRecord.objects.create(
                    import_run=self.import_run,
                    locator=f"api:{series.family}:{series.product}",
                    raw_payload=payload,
                    original_locator={"kind": "synthetic-api"},
                )
                candidate = register_candidate(
                    series=series,
                    authority_hour=self.hour,
                    source_record=record,
                    source_value_field=EIA_API_VALUE_FIELD,
                )
                self.assertIsNotNone(candidate)
                self.assertEqual(candidate.source_value_field, "value")
                candidate.full_clean()

    def test_rejects_mismatched_api_metadata_and_enforces_check_constraints(self):
        period = "2025-11-02T07"
        bad_cases = [
            (self.ng_series, {"period": period, "respondent": "MISO", "type": "NG", "value": "100"}, "source_record"),
            (self.ng_series, {"period": period, "respondent": "SWPP", "type": "D", "value": "100"}, "source_record"),
            (self.fuel_series, {"period": period, "respondent": "SWPP", "fueltype": "COL", "value": "100"}, "source_record"),
            (self.ti_series, {"period": "2025-11-02T08", "respondent": "SWPP", "type": "TI", "value": "100"}, "authority_hour"),
            (self.bi_series, {"period": period, "fromba": "SWPP", "toba": "ERCO", "value": "100"}, "source_record"),
            (self.bi_series, {"period": "bad-period", "fromba": "SWPP", "toba": "MISO", "value": "100"}, "authority_hour"),
        ]
        for idx, (series, payload, expected_error_field) in enumerate(bad_cases):
            with self.subTest(case=idx):
                record = SourceRecord.objects.create(
                    import_run=self.import_run,
                    locator=f"api-bad:{idx}",
                    raw_payload=payload,
                    original_locator={"kind": "synthetic-api"},
                )
                with self.assertRaises(ValidationError) as error:
                    register_candidate(
                        series=series,
                        authority_hour=self.hour,
                        source_record=record,
                        source_value_field=EIA_API_VALUE_FIELD,
                    )
                self.assertIn(expected_error_field, error.exception.message_dict)

        bad_record = SourceRecord.objects.create(
            import_run=self.import_run,
            locator="api-bad-constraint",
            raw_payload={"period": period, "respondent": "SWPP", "type": "NG", "other": "100"},
            original_locator={"kind": "synthetic-api"},
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            AggregateGenerationObservation.objects.create(
                series=self.ng_series,
                authority_hour=self.hour,
                source_record=bad_record,
                source_value_field="other",
                value_mw=100,
            )
