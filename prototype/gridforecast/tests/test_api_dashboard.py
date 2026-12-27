"""Tests for dynamic-window Django dashboard, charts, trace, and models views (ADR-0066)."""

from datetime import UTC, datetime, timedelta
import io
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import Client, TransactionTestCase, override_settings

from gridforecast.tests.test_api_selection import build_synthetic_api_bundles


@override_settings(GRIDFORECAST_WINDOW_MODE="dynamic", ALLOWED_HOSTS=["127.0.0.1", "localhost"])
class APIDynamicDashboardTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-api-ui-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.client = Client(HTTP_HOST="127.0.0.1")

    def _prepare_2026_window(self):
        target_start = datetime(2026, 1, 10, 0, tzinfo=UTC)
        target_end = datetime(2026, 1, 28, 0, tzinfo=UTC)
        warmup_start = target_start - timedelta(hours=191)
        fit_cutoff = datetime(2026, 1, 19, 17, tzinfo=UTC)
        val_start = datetime(2026, 1, 20, 0, tzinfo=UTC)
        hold_start = datetime(2026, 1, 24, 0, tzinfo=UTC)

        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root / "ui2026",
            start_dt=warmup_start,
            end_dt=target_end,
            authorities=("SWPP",),
        )
        manifest_path = self.root / "ui2026.json"
        call_command(
            "run_api_pipeline",
            "--eia-bundle", str(eia_dir),
            "--noaa-bundle", str(noaa_dir),
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--authorities", "SWPP",
            "--review-output", str(manifest_path),
            "--fit-cutoff-utc", fit_cutoff.strftime("%Y-%m-%dT%H:00:00Z"),
            "--validation-start-utc", val_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--holdout-start-utc", hold_start.strftime("%Y-%m-%dT%H:00:00Z"),
            stdout=io.StringIO(),
        )
        call_command(
            "run_api_pipeline",
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--authorities", "SWPP",
            "--apply-approval", str(manifest_path),
            "--reviewer", "UI Reviewer",
            "--reason", "Dynamic UI test",
            "--fit-cutoff-utc", fit_cutoff.strftime("%Y-%m-%dT%H:00:00Z"),
            "--validation-start-utc", val_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--holdout-start-utc", hold_start.strftime("%Y-%m-%dT%H:00:00Z"),
            stdout=io.StringIO(),
        )

    def test_unprepared_dynamic_endpoints_return_503(self):
        self.assertEqual(self.client.get("/").status_code, 503)
        self.assertEqual(self.client.get("/charts/monthly_error.png").status_code, 503)
        self.assertEqual(self.client.get("/trace/").status_code, 503)
        self.assertEqual(self.client.get("/models/").status_code, 503)

    def test_dynamic_2026_views_filters_charts_trace_and_models(self):
        self._prepare_2026_window()

        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("2026 (API window)", html)
        self.assertIn("2026-01-10", html)
        self.assertIn("2026-01-27", html)
        self.assertIn('option value="2026-01"', html)
        self.assertNotIn("16 failed gates", html)

        # Valid 2026 filter succeeds.
        ok = self.client.get("/?month=2026-01&date_from=2026-01-12&date_to=2026-01-20&authority=SWPP")
        self.assertEqual(ok.status_code, 200)

        # Out-of-window 2025 month/date filters return HTTP 400.
        self.assertEqual(self.client.get("/?month=2025-01").status_code, 400)
        self.assertEqual(self.client.get("/?date_from=2025-07-07").status_code, 400)
        self.assertEqual(self.client.get("/charts/monthly_error.png?month=2025-01").status_code, 400)

        # Charts render PNGs with 200.
        for slug in ("monthly_error", "diurnal_profile", "temp_regime"):
            chart = self.client.get(f"/charts/{slug}.png?month=2026-01")
            self.assertEqual(chart.status_code, 200)
            self.assertEqual(chart["Content-Type"], "image/png")

        # Trace lookup and detail return 200.
        self.assertEqual(self.client.get("/trace/").status_code, 200)
        trace = self.client.get("/trace/SWPP/2026-01-12T00:00:00Z/")
        self.assertEqual(trace.status_code, 200)
        self.assertIn("2026-01-12T00:00:00Z", trace.content.decode("utf-8"))

        # Models page renders 200 with dynamic cutoff subtitle.
        models = self.client.get("/models/")
        self.assertEqual(models.status_code, 200)
        mhtml = models.content.decode("utf-8")
        self.assertIn("2026-01-19T17:00:00Z", mhtml)
        self.assertIn("SWPP", mhtml)
