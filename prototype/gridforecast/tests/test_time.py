"""Tests for ADR-0007 UTC hour-ending normalization, DST/fixed-EST clocks, and NOAA half-open minutes."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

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
