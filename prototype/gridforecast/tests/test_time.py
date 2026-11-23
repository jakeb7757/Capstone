"""Tests for ADR-0007 UTC hour-ending normalization, DST/fixed-EST clocks, and NOAA half-open minutes."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from gridforecast.availability import (
    FIT_CUTOFF_UTC, FIRST_SCORED_HOLDOUT_UTC, FIRST_SCORED_VALIDATION_UTC,
    LATEST_TRAINING_LABEL_START_UTC, check_structural_boundary, prediction_origin_utc,
)
from gridforecast.ingestion.eia_csv import EIAInputError, interval_start
from gridforecast.ingestion.eia_workbook import workbook_interval_start
from gridforecast.ingestion.noaa_psv import NOAAInputError, point
from gridforecast.models import Authority, AuthorityHour, ImportRun, SourceArtifact, SourceRecord


class EIATimeAndNOAAHalfOpenTests(SimpleTestCase):
    def test_eia_csv_utc_hour_ending_boundaries_and_rejections(self):
        # 12:00:00 AM UTC hour ending -> preceding 23:00Z interval start (Dec 31 2024 warm-up edge!).
        self.assertEqual(interval_start("01/01/2025 12:00:00 AM"), datetime(2024, 12, 31, 23, tzinfo=UTC))
        self.assertEqual(interval_start("01/01/2025 1:00:00 AM"), datetime(2025, 1, 1, 0, tzinfo=UTC))
        self.assertEqual(interval_start("01/01/2025 12:00:00 PM"), datetime(2025, 1, 1, 11, tzinfo=UTC))
        self.assertEqual(interval_start("01/01/2025 1:00:00 PM"), datetime(2025, 1, 1, 12, tzinfo=UTC))
        self.assertEqual(interval_start("01/01/2026 12:00:00 AM"), datetime(2025, 12, 31, 23, tzinfo=UTC))

        for bad in (
            "01/01/2025 00:00:00 AM",
            "01/01/2025 13:00:00 PM",
            "01/01/2025 01:30:00 AM",
            "02/30/2025 12:00:00 AM",
            "2025-01-01T00:00:00Z",
        ):
            with self.subTest(bad=bad), self.assertRaises(EIAInputError):
                interval_start(bad)

    def test_eia_workbook_serial_conversion_1900_and_1904_epochs(self):
        # 2025-01-01 00:00 UTC ending in Excel 1900 serial is 45658.0 -> interval_start 2024-12-31T23:00Z.
        self.assertEqual(
            workbook_interval_start("45658.0", "1900", "SWPP!B83324"),
            datetime(2024, 12, 31, 23, tzinfo=UTC),
        )
        # 2025-01-01 01:00 UTC ending = 45658 + 1/24 -> 2025-01-01T00:00Z.
        self.assertEqual(
            workbook_interval_start(str(45658 + 1 / 24), "1900", "SWPP!B83325"),
            datetime(2025, 1, 1, 0, tzinfo=UTC),
        )
        # Excel 1904 epoch differs by 1462 days: 45658 - 1462 = 44196.
        self.assertEqual(
            workbook_interval_start("44196.0", "1904", "TEST!B10"),
            datetime(2024, 12, 31, 23, tzinfo=UTC),
        )
        with self.assertRaises(EIAInputError):
            workbook_interval_start("45658.02", "1900", "bad-minute")
        with self.assertRaises(EIAInputError):
            workbook_interval_start("45658.0", "bad-epoch", "bad-epoch")

    def test_noaa_observation_minutes_half_open_hour_assignment(self):
        # 2024-12-31T23:59:00Z falls inside warm-up hour 2024-12-31T23:00Z;
        # 2025-01-01T00:00:00Z falls inside target hour 2025-01-01T00:00Z.
        p_warmup = point(
            {
                "STATION": "USW00013967",
                "DATE": "2024-12-31T23:59:00",
                "Year": "2024", "Month": "12", "Day": "31", "Hour": "23", "Minute": "59",
            },
            "USW00013967",
            expected_year=2024,
        )
        p_target = point(
            {
                "STATION": "USW00013967",
                "DATE": "2025-01-01T00:00:00",
                "Year": "2025", "Month": "01", "Day": "01", "Hour": "00", "Minute": "00",
            },
            "USW00013967",
            expected_year=2025,
        )
        self.assertEqual(p_warmup.replace(minute=0, second=0, microsecond=0), datetime(2024, 12, 31, 23, tzinfo=UTC))
        self.assertEqual(p_target.replace(minute=0, second=0, microsecond=0), datetime(2025, 1, 1, 0, tzinfo=UTC))
        self.assertNotEqual(p_warmup.replace(minute=0), p_target.replace(minute=0))

        with self.assertRaises(NOAAInputError):
            point(
                {
                    "STATION": "USW00013967", "DATE": "2024-12-31T23:59:00",
                    "Year": "2024", "Month": "12", "Day": "31", "Hour": "23", "Minute": "59",
                },
                "USW00013967",
                expected_year=2025,
            )


class OperatingClockAndLabelRetentionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.swpp = Authority.objects.create(code="SWPP", name="SWPP", operating_clock="America/Chicago")
        cls.erco = Authority.objects.create(code="ERCO", name="ERCO", operating_clock="America/Chicago")
        cls.miso = Authority.objects.create(code="MISO", name="MISO", operating_clock="UTC-05:00")

    def test_spring_forward_and_fall_back_utc_hours_preserve_distinct_instants(self):
        # Build full UTC hours covering Mar 9 2025 and Nov 2 2025 plus boundaries.
        hours_created = []
        for auth in (self.swpp, self.erco, self.miso):
            for base in (datetime(2025, 3, 9, 0, tzinfo=UTC), datetime(2025, 11, 2, 0, tzinfo=UTC)):
                for offset in range(36):
                    hours_created.append(AuthorityHour(authority=auth, interval_start_utc=base + timedelta(hours=offset)))
        AuthorityHour.objects.bulk_create(hours_created)

        for auth in (self.swpp, self.erco, self.miso):
            tz = auth.operating_timezone
            mar_start = datetime(2025, 3, 9, 0, tzinfo=tz).astimezone(UTC)
            mar_end = datetime(2025, 3, 10, 0, tzinfo=tz).astimezone(UTC)
            mar_count = AuthorityHour.objects.filter(
                authority=auth, interval_start_utc__gte=mar_start, interval_start_utc__lt=mar_end,
            ).count()
            self.assertEqual(mar_count, 24 if auth.code == "MISO" else 23)

            nov_start = datetime(2025, 11, 2, 0, tzinfo=tz).astimezone(UTC)
            nov_end = datetime(2025, 11, 3, 0, tzinfo=tz).astimezone(UTC)
            nov_qs = AuthorityHour.objects.filter(
                authority=auth, interval_start_utc__gte=nov_start, interval_start_utc__lt=nov_end,
            ).order_by("interval_start_utc")
            self.assertEqual(nov_qs.count(), 24 if auth.code == "MISO" else 25)

            if auth.code != "MISO":
                repeated = [
                    h.interval_start_utc.astimezone(tz)
                    for h in nov_qs
                    if h.interval_start_utc in (datetime(2025, 11, 2, 6, tzinfo=UTC), datetime(2025, 11, 2, 7, tzinfo=UTC))
                ]
                self.assertEqual([(dt.hour, dt.fold) for dt in repeated], [(1, 0), (1, 1)])

    def test_original_utc_and_local_source_labels_remain_unchanged_beside_canonical_hour(self):
        utc_start = interval_start("11/02/2025 7:00:00 AM")
        self.assertEqual(utc_start, datetime(2025, 11, 2, 6, tzinfo=UTC))
        hour = AuthorityHour.objects.create(authority=self.swpp, interval_start_utc=utc_start)
        art = SourceArtifact.objects.create(sha256="f" * 64, byte_size=64)
        run = ImportRun.objects.create(
            artifact=art, parser_name="p", parser_version="1",
            configuration={}, configuration_sha256="e" * 64,
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(),
        )
        raw = SourceRecord.objects.create(
            import_run=run,
            locator="fallback-hour-06z",
            raw_payload={
                "UTC Time at End of Hour": "11/02/2025 7:00:00 AM",
                "Local Time at End of Hour": "11/02/2025 2:00:00 AM",
            },
        )
        raw.full_clean()
        self.assertEqual(raw.raw_payload["UTC Time at End of Hour"], "11/02/2025 7:00:00 AM")
        self.assertEqual(hour.interval_start_utc, datetime(2025, 11, 2, 6, tzinfo=UTC))

    def test_prediction_origin_utc_respects_central_dst_and_miso_fixed_est(self):
        # Winter CST (UTC-06): 06:00Z is local 00:00 -> preceding local noon is 18:00Z.
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 1, 15, 6, tzinfo=UTC), self.swpp),
            datetime(2025, 1, 14, 18, tzinfo=UTC),
        )
        # 05:00Z in CST is still local Jan 14 23:00 -> preceding local noon is Jan 13 18:00Z.
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 1, 15, 5, tzinfo=UTC), self.swpp),
            datetime(2025, 1, 13, 18, tzinfo=UTC),
        )
        # MISO fixed UTC-05: local Jan 15 starts at 05:00Z -> preceding noon is 17:00Z year-round.
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 1, 15, 5, tzinfo=UTC), self.miso),
            datetime(2025, 1, 14, 17, tzinfo=UTC),
        )
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 1, 1, 0, tzinfo=UTC), self.miso),
            datetime(2024, 12, 30, 17, tzinfo=UTC),
        )
        # Spring-forward Mar 9 2025 (23h Central day): day starts 06:00Z (CST), next day starts 05:00Z (CDT).
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 3, 9, 6, tzinfo=UTC), self.erco),
            datetime(2025, 3, 8, 18, tzinfo=UTC),
        )
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 3, 10, 5, tzinfo=UTC), self.erco),
            datetime(2025, 3, 9, 17, tzinfo=UTC),
        )
        # Fall-back Nov 2 2025 (25h Central day): both 06:00Z (fold=0) and 07:00Z (fold=1) share Nov 1 17:00Z.
        for hr in (6, 7):
            self.assertEqual(
                prediction_origin_utc(datetime(2025, 11, 2, hr, tzinfo=UTC), self.swpp),
                datetime(2025, 11, 1, 17, tzinfo=UTC),
            )
        self.assertEqual(
            prediction_origin_utc(datetime(2025, 11, 3, 6, tzinfo=UTC), self.swpp),
            datetime(2025, 11, 2, 18, tzinfo=UTC),
        )

    def test_elapsed_168h_lag_shifts_local_hour_across_dst_for_central_not_miso(self):
        target = datetime(2025, 3, 16, 6, tzinfo=UTC)
        lag = target - timedelta(hours=168)
        self.assertEqual(target.astimezone(self.swpp.operating_timezone).hour, 1)
        self.assertEqual(lag.astimezone(self.swpp.operating_timezone).hour, 0)
        self.assertEqual(target.astimezone(self.miso.operating_timezone).hour, 1)
        self.assertEqual(lag.astimezone(self.miso.operating_timezone).hour, 1)

    def test_structural_embargo_and_leading_split_boundaries(self):
        for auth in (self.swpp, self.erco, self.miso):
            with self.subTest(authority=auth.code):
                self.assertEqual(
                    check_structural_boundary(LATEST_TRAINING_LABEL_START_UTC, auth),
                    (True, None),
                )
                embargo_hours = [
                    datetime(2025, 8, 29, 17, tzinfo=UTC) + timedelta(hours=i)
                    for i in range(55)
                ]
                self.assertEqual(embargo_hours[-1], datetime(2025, 8, 31, 23, tzinfo=UTC))
                for dt in embargo_hours:
                    self.assertEqual(check_structural_boundary(dt, auth), (False, "train_label_embargo"))

                for offset in range(5):
                    val_dt = datetime(2025, 9, 1, offset, tzinfo=UTC)
                    self.assertEqual(check_structural_boundary(val_dt, auth), (False, "origin_before_fit_cutoff"))
                    hold_dt = datetime(2025, 11, 1, offset, tzinfo=UTC)
                    self.assertEqual(check_structural_boundary(hold_dt, auth), (False, "split_boundary_prior_local_day"))

                self.assertEqual(prediction_origin_utc(FIRST_SCORED_VALIDATION_UTC, auth), FIT_CUTOFF_UTC)
                self.assertEqual(check_structural_boundary(FIRST_SCORED_VALIDATION_UTC, auth), (True, None))
                self.assertEqual(check_structural_boundary(FIRST_SCORED_HOLDOUT_UTC, auth), (True, None))
