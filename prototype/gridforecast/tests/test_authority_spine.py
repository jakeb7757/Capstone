"""Exercise the independent UTC spine (ADRs 0005/0006/0007/0016)."""

from datetime import UTC, datetime, timedelta, timezone

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from gridforecast.models import (
    Authority, AuthorityHour, ImportRun, SourceArtifact, SourceRecord, SourceRetrieval,
    AggregateGenerationObservation, BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation,
    PublishedForecastObservation,
    QualityIssue, SelectionDecision, SeriesDefinition, TotalInterchangeObservation,
    WeatherObservation, WeatherStation, WeatherSelectionDecision,
    AnalysisHour, AnalysisRun, AuthorityWeatherHour, StationHour, WeatherContributor, WeatherProxyDefinition,
    WeatherProxyMembership, WeatherProxyRun,
    AvailabilityCheck, ModelRun, Prediction, PreparationState,
)


class AuthoritySpineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # These labels and hours are synthetic fixtures, not EIA observations.
        cls.swpp = Authority.objects.create(
            code="SWPP", name="Test SWPP", operating_clock="America/Chicago"
        )
        cls.erco = Authority.objects.create(
            code="ERCO", name="Test ERCO", operating_clock="America/Chicago"
        )
        cls.miso = Authority.objects.create(
            code="MISO", name="Test MISO", operating_clock="UTC-05:00"
        )

    def test_django_discovers_the_declared_models(self):
        self.assertEqual(
            set(apps.get_app_config("gridforecast").get_models()),
            {Authority, AuthorityHour, SourceArtifact, SourceRetrieval, ImportRun, SourceRecord,
             SeriesDefinition, DemandObservation, PublishedForecastObservation, AggregateGenerationObservation,
             FuelGenerationObservation, TotalInterchangeObservation, BilateralInterchangeObservation,
             QualityIssue, SelectionDecision,
             WeatherStation, WeatherObservation,
             WeatherSelectionDecision,
             WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun, StationHour,
             AuthorityWeatherHour, WeatherContributor, AnalysisRun, AnalysisHour,
             ModelRun, AvailabilityCheck, Prediction, PreparationState},
        )

    def test_duplicate_authority_code_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Authority.objects.create(
                code="SWPP", name="Duplicate", operating_clock="America/Chicago"
            )

    def test_clock_pairs_are_validated_before_save(self):
        for code, clock in [
            ("SWPP", "UTC-05:00"),
            ("ERCO", "UTC-05:00"),
            ("MISO", "America/Chicago"),
        ]:
            with self.subTest(code=code):
                authority = Authority(code=code, name="Wrong clock", operating_clock=clock)
                with self.assertRaises(ValidationError) as error:
                    authority.full_clean()
                self.assertIn("operating_clock", error.exception.message_dict)

    def test_database_blocks_invalid_clocks_and_unknown_authorities(self):
        for code, clock in [
            ("SWPP", "UTC-05:00"),
            ("ERCO", "UTC-05:00"),
            ("MISO", "America/Chicago"),
            ("TEST", "America/Chicago"),
        ]:
            with self.subTest(code=code):
                # An update avoids an existing unique-code violation masking
                # whether the actual clock check constraint works.
                target = Authority.objects.get(code=code) if code != "TEST" else self.swpp
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Authority.objects.filter(pk=target.pk).update(
                        code=code, operating_clock=clock
                    )

    def test_actual_operating_timezones_have_approved_seasonal_offsets(self):
        winter = datetime(2025, 1, 15, 12, tzinfo=UTC)
        summer = datetime(2025, 7, 15, 12, tzinfo=UTC)
        for authority, winter_hours, summer_hours in [
            (self.swpp, -6, -5),
            (self.erco, -6, -5),
            (self.miso, -5, -5),
        ]:
            with self.subTest(authority=authority.code):
                authority.full_clean()
                self.assertEqual(
                    winter.astimezone(authority.operating_timezone).utcoffset(),
                    timedelta(hours=winter_hours),
                )
                self.assertEqual(
                    summer.astimezone(authority.operating_timezone).utcoffset(),
                    timedelta(hours=summer_hours),
                )

    def test_duplicate_authority_hour_is_rejected_by_database(self):
        instant = datetime(2025, 7, 7, tzinfo=UTC)
        AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)

    def test_same_utc_hour_can_belong_to_different_authorities(self):
        instant = datetime(2025, 7, 7, tzinfo=UTC)
        for authority in [self.swpp, self.miso]:
            AuthorityHour.objects.create(authority=authority, interval_start_utc=instant)
        self.assertEqual(AuthorityHour.objects.filter(interval_start_utc=instant).count(), 2)

    def test_offset_input_roundtrips_as_utc_and_cannot_duplicate_an_instant(self):
        instant = datetime(2025, 7, 7, tzinfo=UTC)
        # A non-whole-hour offset is valid when its instant is a UTC hour.
        offset_input = instant.astimezone(timezone(timedelta(hours=5, minutes=45)))
        hour = AuthorityHour(authority=self.swpp, interval_start_utc=offset_input)
        hour.full_clean()
        hour.save()
        hour.refresh_from_db()
        self.assertEqual(hour.interval_start_utc, instant)
        self.assertEqual(hour.interval_start_utc.utcoffset(), timedelta(0))
        with self.assertRaises(IntegrityError), transaction.atomic():
            AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)

    def test_naive_and_partial_utc_hours_fail_full_clean(self):
        for instant in [
            datetime(2025, 7, 7),
            datetime(2025, 7, 7, 0, 1, tzinfo=UTC),
            datetime(2025, 7, 7, 0, 0, 1, tzinfo=UTC),
            datetime(2025, 7, 7, 0, 0, 0, 1, tzinfo=UTC),
        ]:
            with self.subTest(instant=instant):
                hour = AuthorityHour(authority=self.swpp, interval_start_utc=instant)
                with self.assertRaises(ValidationError) as error:
                    hour.full_clean()
                self.assertIn("interval_start_utc", error.exception.message_dict)

    def test_missing_or_unparseable_hour_has_a_validation_error(self):
        for instant in [None, "not-a-datetime"]:
            with self.subTest(instant=instant):
                hour = AuthorityHour(authority=self.swpp, interval_start_utc=instant)
                with self.assertRaises(ValidationError) as error:
                    hour.full_clean()
                self.assertIn("interval_start_utc", error.exception.message_dict)

    def test_direct_save_does_not_claim_to_run_whole_hour_validation(self):
        # This deliberate synthetic bypass documents why future importers
        # must validate before writing; SQL constraints cover different rules.
        hour = AuthorityHour.objects.create(
            authority=self.swpp,
            interval_start_utc=datetime(2025, 7, 7, 0, 30, tzinfo=UTC),
        )
        with self.assertRaises(ValidationError):
            hour.full_clean()

    def test_central_fallback_retains_both_one_am_instants(self):
        instants = [datetime(2025, 11, 2, hour, tzinfo=UTC) for hour in (6, 7)]
        for instant in instants:
            AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=instant)
        hours = list(AuthorityHour.objects.order_by("interval_start_utc"))
        local = [h.interval_start_utc.astimezone(self.swpp.operating_timezone) for h in hours]
        self.assertEqual([value.hour for value in local], [1, 1])
        self.assertEqual([value.fold for value in local], [0, 1])
        self.assertEqual([h.interval_start_utc for h in hours], instants)
        self.assertNotEqual(hours[0].pk, hours[1].pk)

    def test_local_day_queries_count_central_dst_and_fixed_est_correctly(self):
        for month, day, central_count in [(3, 9, 23), (11, 2, 25)]:
            utc_start = datetime(2025, month, day, tzinfo=UTC)
            for authority in [self.swpp, self.erco, self.miso]:
                with self.subTest(month=month, authority=authority.code):
                    AuthorityHour.objects.bulk_create([
                        AuthorityHour(
                            authority=authority,
                            interval_start_utc=utc_start + timedelta(hours=offset),
                        )
                        for offset in range(48)
                    ])
                    local_start = datetime(
                        2025, month, day, tzinfo=authority.operating_timezone
                    )
                    local_end = datetime(
                        2025, month, day + 1, tzinfo=authority.operating_timezone
                    )
                    expected = 24 if authority.code == "MISO" else central_count
                    self.assertEqual(
                        AuthorityHour.objects.filter(
                            authority=authority,
                            interval_start_utc__gte=local_start.astimezone(UTC),
                            interval_start_utc__lt=local_end.astimezone(UTC),
                        ).count(),
                        expected,
                    )

    def test_slice_spine_is_168_expected_hours_with_no_observation_requirement(self):
        start = datetime(2025, 7, 7, tzinfo=UTC)
        end = datetime(2025, 7, 14, tzinfo=UTC)
        AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=self.swpp, interval_start_utc=start + timedelta(hours=n))
            for n in range(169)
        ] + [
            AuthorityHour(
                authority=self.swpp,
                interval_start_utc=datetime(2024, 12, 31, 23, tzinfo=UTC),
            )
        ])
        spine = AuthorityHour.objects.filter(
            authority=self.swpp,
            interval_start_utc__gte=start,
            interval_start_utc__lt=end,
        )
        self.assertEqual(spine.count(), 168)
        self.assertTrue(spine.filter(interval_start_utc=start).exists())
        self.assertFalse(spine.filter(interval_start_utc=end).exists())
        self.assertEqual(AuthorityHour.objects.count(), 170)

    def test_authority_with_hours_cannot_be_deleted(self):
        AuthorityHour.objects.create(
            authority=self.swpp, interval_start_utc=datetime(2025, 7, 7, tzinfo=UTC)
        )
        with self.assertRaises(ProtectedError):
            self.swpp.delete()
        self.assertTrue(Authority.objects.filter(pk=self.swpp.pk).exists())
        self.assertEqual(AuthorityHour.objects.count(), 1)
