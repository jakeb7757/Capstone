"""Synthetic report identity/lineage checks, not NOAA/QC findings (ADR-0029)."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
import hashlib
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    AuthorityHour, ImportRun, QualityIssue, SelectionDecision, SourceArtifact,
    SourceRecord, WeatherObservation, WeatherStation,
)


class WeatherReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        content = b"synthetic weather reports, not NOAA source bytes"
        cls.artifact = SourceArtifact.objects.create(
            sha256=hashlib.sha256(content).hexdigest(), byte_size=len(content),
        )
        cls.import_run = ImportRun.objects.create(
            artifact=cls.artifact, parser_name="synthetic-weather", parser_version="1",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            started_at=datetime(2026, 11, 16, tzinfo=UTC),
        )
        cls.station = WeatherStation.objects.create(ghcnh_id="TEST-WEATHER-1")

    def record(self, *, instant=None, **raw_overrides):
        instant = instant or datetime(2025, 7, 7, 0, 53, tzinfo=UTC)
        raw = {
            "STATION": self.station.ghcnh_id,
            "Station_name": "Synthetic station", "Latitude": "0.00",
            "Longitude": "0.00", "Elevation": "0.0",
            "Year": str(instant.year), "Month": f"{instant.month:02d}",
            "Day": f"{instant.day:02d}", "Hour": f"{instant.hour:02d}",
            "Minute": f"{instant.minute:02d}",
            "temperature": "21.70", "temperature_Measurement_Code": "",
            "temperature_Quality_Code": "1", "temperature_Report_Type": "FM15",
            "temperature_Source_Code": "TEST", "temperature_Source_Station_ID": "TEST-SOURCE",
            "other_variable": "uninterpreted source text",
        }
        raw.update(raw_overrides)
        record = SourceRecord(
            import_run=self.import_run, locator=f"synthetic:row:{SourceRecord.objects.count() + 1}",
            raw_payload=raw, original_locator={"row": str(SourceRecord.objects.count() + 1)},
        )
        record.full_clean()
        record.save()
        return record

    def observation(self, record=None, **overrides):
        record = record or self.record()
        raw = record.raw_payload
        fields = {
            "station": self.station, "source_record": record,
            "observed_at_utc": datetime(
                *(int(raw[v]) for v in ("Year", "Month", "Day", "Hour", "Minute")), tzinfo=UTC,
            ),
            "report_type": raw["temperature_Report_Type"],
            "source_code": raw["temperature_Source_Code"],
            "source_station_id": raw["temperature_Source_Station_ID"],
            "temperature_tenths_c": parse_temperature_tenths(raw["temperature"])[0],
        }
        fields.update(overrides)
        return WeatherObservation(**fields)

    def save_valid(self, observation):
        observation.full_clean()
        observation.save()
        return observation

    def assert_invalid_field(self, instance, field):
        with self.assertRaises(ValidationError) as error:
            instance.full_clean()
        self.assertIn(field, error.exception.message_dict)

    def test_station_identity_is_unique_at_database_boundary(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            WeatherStation.objects.create(ghcnh_id=self.station.ghcnh_id)

    def test_station_identifier_requires_nonblank_unpadded_text(self):
        for value in ("", " ", " TEST", "TEST ", "x" * 33):
            with self.subTest(value=value):
                self.assert_invalid_field(WeatherStation(ghcnh_id=value), "ghcnh_id")

    def test_station_identifier_cannot_change_through_validation(self):
        self.station.ghcnh_id = "TEST-CHANGED"
        self.assert_invalid_field(self.station, "ghcnh_id")

    def test_one_source_row_cannot_have_two_temperature_candidates(self):
        record = self.record()
        self.save_valid(self.observation(record))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.observation(record).save()

    def test_station_and_source_record_are_protected(self):
        observation = self.save_valid(self.observation())
        for parent in (self.station, observation.source_record):
            with self.subTest(model=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_raw_fields_and_full_provenance_round_trip_without_raw_rewriting(self):
        record = self.record()
        raw, locator = deepcopy(record.raw_payload), deepcopy(record.original_locator)
        observation = self.save_valid(self.observation(record))
        observation.refresh_from_db()
        record.refresh_from_db()
        self.assertEqual(record.raw_payload, raw)
        self.assertEqual(record.original_locator, locator)
        self.assertEqual(record.raw_payload["temperature"], "21.70")
        self.assertEqual(observation.temperature_tenths_c, 217)
        self.assertEqual(record.raw_payload["other_variable"], "uninterpreted source text")
        self.assertEqual(observation.source_record.import_run.artifact_id, self.artifact.pk)
        self.assertEqual(observation.station.ghcnh_id, raw["STATION"])

    def test_equal_and_conflicting_logical_reports_remain_distinct_candidates(self):
        for value in ("21.70", "21.70", "99.9"):
            self.save_valid(self.observation(self.record(temperature=value)))
        self.assertEqual(WeatherObservation.objects.count(), 3)
        self.assertEqual(WeatherObservation.objects.values("observed_at_utc").distinct().count(), 1)
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.count(), 0)
        self.assertEqual(AuthorityHour.objects.count(), 0)

    def test_report_revisions_in_different_imports_remain_distinct(self):
        first = self.record()
        self.save_valid(self.observation(first))
        other_run = ImportRun.objects.create(
            artifact=self.artifact, parser_name="synthetic-weather", parser_version="2",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            started_at=datetime(2026, 11, 16, tzinfo=UTC),
        )
        second = SourceRecord.objects.create(
            import_run=other_run, locator=first.locator,
            raw_payload=deepcopy(first.raw_payload), original_locator=first.original_locator,
        )
        self.save_valid(self.observation(second))
        self.assertEqual(WeatherObservation.objects.count(), 2)

    def test_minute_point_and_equivalent_offset_round_trip_without_hour_ending_shift(self):
        utc_point = datetime(2025, 7, 7, 0, 53, tzinfo=UTC)
        observation = self.observation(
            observed_at_utc=utc_point.astimezone(timezone(timedelta(hours=-5))),
        )
        self.save_valid(observation)
        observation.refresh_from_db()
        self.assertEqual(observation.observed_at_utc, utc_point)
        self.assertEqual(observation.observed_at_utc.utcoffset(), timedelta(0))
        self.assertEqual(observation.source_record.raw_payload["Hour"], "00")

    def test_naive_observation_instant_is_rejected(self):
        self.assert_invalid_field(
            self.observation(observed_at_utc=datetime(2025, 7, 7, 0, 53)), "observed_at_utc",
        )

    def test_raw_time_disagreement_including_seconds_is_rejected(self):
        point = datetime(2025, 7, 7, 0, 53, tzinfo=UTC)
        for delta in (timedelta(hours=-1), timedelta(minutes=1),
                      timedelta(seconds=1), timedelta(microseconds=1)):
            with self.subTest(delta=delta):
                self.assert_invalid_field(self.observation(observed_at_utc=point + delta), "observed_at_utc")

    def test_midnight_year_boundaries_and_outside_development_week_are_retained(self):
        points = (
            datetime(2024, 12, 31, 23, 59, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 7, 14, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC),
        )
        for point in points:
            observation = self.save_valid(self.observation(self.record(instant=point)))
            observation.refresh_from_db()
            self.assertEqual(observation.observed_at_utc, point)
        self.assertEqual(AuthorityHour.objects.count(), 0)

    def test_repeated_central_local_hour_preserves_distinct_utc_points(self):
        points = [datetime(2025, 11, 2, hour, 53, tzinfo=UTC) for hour in (6, 7)]
        for point in points:
            self.save_valid(self.observation(self.record(instant=point)))
        local = [p.astimezone(ZoneInfo("America/Chicago")) for p in points]
        self.assertEqual([p.hour for p in local], [1, 1])
        self.assertEqual([p.fold for p in local], [0, 1])
        self.assertEqual(WeatherObservation.objects.values("observed_at_utc").distinct().count(), 2)

    def test_blank_flagged_or_nonnumeric_temperatures_are_candidates_not_usable_values(self):
        for value, measurement, quality in (("", "", ""), ("-99.9", "E", "9"), ("bad", "", "")):
            with self.subTest(value=value):
                record = self.record(temperature=value, temperature_Measurement_Code=measurement,
                                     temperature_Quality_Code=quality)
                observation = self.save_valid(self.observation(record))
                self.assertEqual(observation.source_record.raw_payload["temperature"], value)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_blank_source_identity_attributes_are_preserved(self):
        record = self.record(temperature_Report_Type="", temperature_Source_Code="",
                             temperature_Source_Station_ID="")
        observation = self.save_valid(self.observation(record))
        observation.refresh_from_db()
        self.assertEqual((observation.report_type, observation.source_code, observation.source_station_id),
                         ("", "", ""))

    def test_identity_whitespace_is_not_silently_trimmed(self):
        record = self.record(temperature_Source_Code=" TEST ")
        self.save_valid(self.observation(record))
        self.assert_invalid_field(self.observation(record, source_code="TEST"), "source_code")

    def test_station_and_report_identity_must_match_source_text(self):
        record = self.record()
        other = WeatherStation.objects.create(ghcnh_id="TEST-WEATHER-2")
        for field, value in (("station", other), ("report_type", "FM16"),
                             ("source_code", "CHANGED"), ("source_station_id", "CHANGED")):
            with self.subTest(field=field):
                self.assert_invalid_field(self.observation(record, **{field: value}), field)

    def test_required_raw_fields_cannot_be_omitted_or_nontextual(self):
        required = (
            "STATION", "Year", "Month", "Day", "Hour", "Minute", "temperature",
            "temperature_Measurement_Code", "temperature_Quality_Code", "temperature_Report_Type",
            "temperature_Source_Code", "temperature_Source_Station_ID",
        )
        record = self.record()
        original = deepcopy(record.raw_payload)
        for field in required:
            for value in (None, 1, True):
                with self.subTest(field=field, value=value):
                    changed = {**original, field: value}
                    # Direct writes deliberately bypass SourceRecord validation;
                    # WeatherObservation must detect the corrupted evidence.
                    SourceRecord.objects.filter(pk=record.pk).update(raw_payload=changed)
                    observation = self.observation_from_original(record, original)
                    self.assert_invalid_field(observation, "source_record")
            changed = dict(original)
            del changed[field]
            SourceRecord.objects.filter(pk=record.pk).update(raw_payload=changed)
            self.assert_invalid_field(self.observation_from_original(record, original), "source_record")
        SourceRecord.objects.filter(pk=record.pk).update(raw_payload=original)

    def observation_from_original(self, record, raw):
        # Keep typed inputs valid while the separately fetched DB payload is bad.
        record.raw_payload = raw
        return self.observation(record)

    def test_wrong_raw_payload_shape_and_electricity_record_are_rejected(self):
        record = self.record()
        original = deepcopy(record.raw_payload)
        for payload in ([], {"Demand (MW)": "100"}, "bad"):
            with self.subTest(payload=payload):
                SourceRecord.objects.filter(pk=record.pk).update(raw_payload=payload)
                self.assert_invalid_field(self.observation_from_original(record, original), "source_record")

    def test_invalid_date_components_are_rejected_without_fabricating_time(self):
        record = self.record()
        original = deepcopy(record.raw_payload)
        for field, value in (("Year", "0"), ("Year", "10000"), ("Year", "9" * 30), ("Month", "13"),
                             ("Day", "32"), ("Hour", "24"), ("Minute", "60"),
                             ("Month", ""), ("Day", "2.0"), ("Year", "+2025"),
                             ("Minute", " 53"), ("Minute", "５３")):
            with self.subTest(field=field, value=value):
                SourceRecord.objects.filter(pk=record.pk).update(raw_payload={**original, field: value})
                self.assert_invalid_field(self.observation_from_original(record, original), "source_record")
        SourceRecord.objects.filter(pk=record.pk).update(raw_payload={**original, "Month": "02", "Day": "30"})
        self.assert_invalid_field(self.observation_from_original(record, original), "source_record")

    def test_missing_relationships_and_instant_report_validation_errors(self):
        for field in ("station", "source_record", "observed_at_utc"):
            with self.subTest(field=field):
                self.assert_invalid_field(self.observation(**{field: None}), field)
        for field in ("station_id", "source_record_id"):
            with self.subTest(field=field):
                self.assert_invalid_field(self.observation(**{field: 999999}), field.removesuffix("_id"))

    def test_persisted_candidate_fields_cannot_be_replaced_even_by_matching_raw_evidence(self):
        observation = self.save_valid(self.observation())
        replacement = self.record()
        observation.source_record = replacement
        self.assert_invalid_field(observation, "source_record_id")
        observation.refresh_from_db()
        for field, value in (("station_id", 999999),
                             ("observed_at_utc", observation.observed_at_utc + timedelta(minutes=1)),
                             ("report_type", "FM16"), ("source_code", "CHANGED"),
                             ("source_station_id", "CHANGED")):
            with self.subTest(field=field):
                setattr(observation, field, value)
                self.assert_invalid_field(observation, field)
                observation.refresh_from_db()

    def test_direct_writes_bypass_validation_but_do_not_remove_database_uniqueness(self):
        observation = self.save_valid(self.observation())
        WeatherObservation.objects.filter(pk=observation.pk).update(source_code="BYPASSED")
        observation.refresh_from_db()
        self.assertEqual(observation.source_code, "BYPASSED")
        self.assert_invalid_field(observation, "source_code")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.observation(observation.source_record).save()

    def test_station_time_index_supports_bounded_point_query_without_hour_join(self):
        point = datetime(2025, 7, 7, tzinfo=UTC)
        for instant in (point - timedelta(minutes=1), point, point + timedelta(minutes=53),
                        point + timedelta(hours=1)):
            self.save_valid(self.observation(self.record(instant=instant)))
        selected = WeatherObservation.objects.filter(
            station=self.station, observed_at_utc__gte=point,
            observed_at_utc__lt=point + timedelta(hours=1),
        ).order_by("observed_at_utc")
        self.assertEqual(list(selected.values_list("observed_at_utc", flat=True)),
                         [point, point + timedelta(minutes=53)])
        with transaction.get_connection().cursor() as cursor:
            constraints = transaction.get_connection().introspection.get_constraints(
                cursor, WeatherObservation._meta.db_table,
            )
        self.assertEqual(constraints["weather_station_time_idx"]["columns"], ["station_id", "observed_at_utc"])
        self.assertTrue(constraints["weather_station_time_idx"]["index"])

    def test_original_station_column_is_required_without_legacy_alias_fallback(self):
        record = self.record()
        self.save_valid(self.observation(record))
        self.assertIn("STATION", record.raw_payload)
        self.assertNotIn("Station_ID", record.raw_payload)

        legacy = self.record()
        original = deepcopy(legacy.raw_payload)
        changed = dict(original)
        changed["Station_ID"] = changed.pop("STATION")
        SourceRecord.objects.filter(pk=legacy.pk).update(raw_payload=changed)
        self.assert_invalid_field(self.observation_from_original(legacy, original), "source_record")

        # A matching old spelling must not rescue a conflicting original STATION.
        changed["STATION"] = "WRONG-STATION"
        SourceRecord.objects.filter(pk=legacy.pk).update(raw_payload=changed)
        self.assert_invalid_field(self.observation_from_original(legacy, original), "station")

    def test_exact_numeric_values_round_trip_alongside_original_text(self):
        for token, expected in (
            ("27.8", 278), ("-4.0", -40), ("0.0", 0), ("-0.000", 0),
            (" \t+21.700 ", 217), ("-99.9", -999), ("99.9", 999),
            ("922337203685477580.7", 9223372036854775807),
            ("-922337203685477580.8", -9223372036854775808),
        ):
            with self.subTest(token=token):
                record = self.record(temperature=token)
                candidate = self.save_valid(self.observation(record, temperature_tenths_c=expected))
                candidate.refresh_from_db()
                record.refresh_from_db()
                self.assertEqual(candidate.temperature_tenths_c, expected)
                self.assertEqual(record.raw_payload["temperature"], token)
        self.assertEqual(QualityIssue.objects.count(), 0)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_missing_invalid_precision_and_overflow_remain_raw_with_null_numeric(self):
        for token in ("", " \t", "bad", "NaN", "21.71", "922337203685477580.8"):
            with self.subTest(token=token):
                record = self.record(temperature=token, temperature_Quality_Code="7")
                candidate = self.save_valid(self.observation(record, temperature_tenths_c=None))
                candidate.refresh_from_db()
                self.assertIsNone(candidate.temperature_tenths_c)
                self.assertEqual(candidate.source_record.raw_payload["temperature"], token)
                self.assertEqual(candidate.source_record.raw_payload["temperature_Quality_Code"], "7")
        self.assertEqual(WeatherObservation.objects.count(), 6)
        self.assertEqual(QualityIssue.objects.count(), 0)

    def test_raw_and_numeric_disagreement_is_rejected_without_filling_or_repair(self):
        record = self.record(temperature="27.8")
        for wrong in (None, 27, 277, -278, 0):
            with self.subTest(wrong=wrong):
                candidate = self.observation(record, temperature_tenths_c=wrong)
                self.assert_invalid_field(candidate, "temperature_tenths_c")
                self.assertEqual(candidate.temperature_tenths_c, wrong)
        for token in ("", "bad", "21.71", "922337203685477580.8"):
            with self.subTest(token=token):
                self.assert_invalid_field(
                    self.observation(self.record(temperature=token), temperature_tenths_c=0),
                    "temperature_tenths_c",
                )

    def test_null_and_zero_are_distinct_persisted_candidate_values(self):
        missing = self.save_valid(self.observation(self.record(temperature="")))
        zero = self.save_valid(self.observation(self.record(temperature="0.0")))
        self.assertEqual(
            list(WeatherObservation.objects.filter(temperature_tenths_c__isnull=True)
                 .values_list("pk", flat=True)), [missing.pk],
        )
        self.assertEqual(
            list(WeatherObservation.objects.filter(temperature_tenths_c=0)
                 .values_list("pk", flat=True)), [zero.pk],
        )

    def test_persisted_numeric_evidence_cannot_change_even_with_rewritten_raw_text(self):
        candidate = self.save_valid(self.observation())
        changed = {**candidate.source_record.raw_payload, "temperature": "21.8"}
        SourceRecord.objects.filter(pk=candidate.source_record_id).update(raw_payload=changed)
        candidate.temperature_tenths_c = 218
        self.assert_invalid_field(candidate, "temperature_tenths_c")
        candidate.refresh_from_db()
        self.assertEqual(candidate.temperature_tenths_c, 217)

    def test_direct_numeric_corruption_is_detected_but_not_implicitly_repaired(self):
        candidate = self.save_valid(self.observation())
        WeatherObservation.objects.filter(pk=candidate.pk).update(temperature_tenths_c=999)
        candidate.refresh_from_db()
        self.assert_invalid_field(candidate, "temperature_tenths_c")
        candidate.refresh_from_db()
        self.assertEqual(candidate.temperature_tenths_c, 999)
