"""Tests for window-parameterized API weather proxy construction (ADR-0066)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TransactionTestCase

from gridforecast import api_selection, weather_proxies
from gridforecast.ingestion import eia_api, noaa_http
from gridforecast.models import AuthorityWeatherHour, WeatherProxyDefinition, WeatherProxyMembership
from gridforecast.tests.test_api_selection import build_synthetic_api_bundles


class APIWeatherProxyTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-api-proxy-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.start = datetime(2026, 2, 1, 0, tzinfo=UTC)
        self.end = datetime(2026, 2, 1, 4, tzinfo=UTC)

    def test_three_authority_proxies_primary_counts_backup_excluded_and_replay(self):
        # Drop 1 primary in SWPP hour 0 (2/3 usable), drop 2 primaries in ERCO hour 1 (2/4 insufficient_primaries).
        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root,
            start_dt=self.start,
            end_dt=self.end,
            authorities=("SWPP", "MISO", "ERCO"),
            weather_overrides={
                ("KOKC", self.start): None,
                ("KDFW", self.start + timedelta(hours=1)): None,
                ("KIAH", self.start + timedelta(hours=1)): None,
            },
        )
        eia_api.import_eia_api_bundle(eia_dir)
        noaa_http.import_noaa_http_bundle(noaa_dir)

        manifest_path = self.root / "approval.json"
        api_selection.export_api_selection_manifest(
            manifest_path, start_utc=self.start, end_utc=self.end,
        )
        api_selection.apply_api_selection_approval(
            manifest_path, reviewer="Tester", reason="Proxy unit test",
        )

        result = weather_proxies.build_api_weather_proxies(
            start_utc=self.start, end_utc=self.end,
        )
        self.assertFalse(result["reused"])
        self.assertEqual(result["runs"]["SWPP"]["summary"]["usable_authority_hours"], 4)
        self.assertEqual(result["runs"]["MISO"]["summary"]["usable_authority_hours"], 4)
        self.assertEqual(result["runs"]["ERCO"]["summary"]["usable_authority_hours"], 3)
        self.assertEqual(result["runs"]["ERCO"]["summary"]["missing_authority_hours"], 1)

        for code, backup in (("SWPP", "KAMA"), ("MISO", "KIND"), ("ERCO", "KAUS")):
            defn = WeatherProxyDefinition.objects.get(
                authority__code=code, version=f"api-window-{code.lower()}-primary-weather-v1",
            )
            member_icaos = set(WeatherProxyMembership.objects.filter(definition=defn).values_list("icao", flat=True))
            self.assertNotIn(backup, member_icaos)

        insufficient = AuthorityWeatherHour.objects.get(
            run_id=result["runs"]["ERCO"]["run_id"],
            authority_hour__interval_start_utc=self.start + timedelta(hours=1),
        )
        self.assertEqual(insufficient.exclusion_reason, "insufficient_primaries")
        self.assertIsNone(insufficient.temperature_numerator)

        replay = weather_proxies.build_api_weather_proxies(
            start_utc=self.start, end_utc=self.end,
        )
        self.assertTrue(replay["reused"])

    def test_missing_review_fails_closed(self):
        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root / "norev", start_dt=self.start, end_dt=self.end, authorities=("SWPP",),
        )
        eia_api.import_eia_api_bundle(eia_dir)
        noaa_http.import_noaa_http_bundle(noaa_dir)

        with self.assertRaises(weather_proxies.WeatherProxyError) as err:
            weather_proxies.build_api_weather_proxies(
                start_utc=self.start, end_utc=self.end, authorities=("SWPP",),
            )
        self.assertEqual(err.exception.code, "missing_review")
