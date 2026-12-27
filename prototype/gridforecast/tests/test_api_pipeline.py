"""End-to-end offline tests for ADR-0066 API downstream pipeline (2026 & multi-year 2025->2026)."""

from datetime import UTC, datetime, timedelta
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import CommandError, call_command
from django.test import TransactionTestCase

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import AnalysisHour, AnalysisRun, ModelRun, PreparationState
from gridforecast.tests.test_api_selection import build_synthetic_api_bundles


class APIPipelineEndToEndTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-api-pipe-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_run_api_pipeline_2026_stop_resume_modeling_and_verify(self):
        # 191h warmup + 18-day target window in Jan 2026 with a 6h SWPP stale run to verify ADR-0064/0065.
        target_start = datetime(2026, 1, 10, 0, tzinfo=UTC)
        target_end = datetime(2026, 1, 28, 0, tzinfo=UTC)
        warmup_start = target_start - timedelta(hours=191)
        fit_cutoff = datetime(2026, 1, 19, 17, tzinfo=UTC)
        val_start = datetime(2026, 1, 20, 0, tzinfo=UTC)
        hold_start = datetime(2026, 1, 24, 0, tzinfo=UTC)

        stale_start = datetime(2026, 1, 12, 0, tzinfo=UTC)
        stale_end = datetime(2026, 1, 12, 6, tzinfo=UTC)
        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root / "2026",
            start_dt=warmup_start,
            end_dt=target_end,
            authorities=("SWPP",),
            include_stale_run=(stale_start, stale_end, 33333),
        )

        manifest_path = self.root / "2026-review.json"
        out1 = io.StringIO()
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
            stdout=out1,
        )
        p1 = json.loads(out1.getvalue())
        self.assertEqual(p1["status"], "awaiting_selection_approval")
        self.assertTrue(manifest_path.exists())
        self.assertEqual(AnalysisRun.objects.count(), 0)

        md_path = self.root / "model_eval_2026.md"
        out2 = io.StringIO()
        call_command(
            "run_api_pipeline",
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--authorities", "SWPP",
            "--apply-approval", str(manifest_path),
            "--reviewer", "Unit Reviewer",
            "--reason", "Approve 2026 synthetic API window",
            "--fit-cutoff-utc", fit_cutoff.strftime("%Y-%m-%dT%H:00:00Z"),
            "--validation-start-utc", val_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--holdout-start-utc", hold_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--output-markdown", str(md_path),
            stdout=out2,
        )
        p2 = json.loads(out2.getvalue())
        self.assertEqual(p2["status"], "completed")
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertEqual(ModelRun.objects.count(), 1)
        self.assertEqual(AnalysisHour.objects.filter(demand_anomaly_flagged=True).count(), 6)
        md_text = md_path.read_text(encoding="utf-8")
        self.assertIn("2026-01-19T17:00:00Z", md_text)
        self.assertIn("2026-01-10T00:00:00Z", md_text)

        # CLI --verify-only in --api-mode passes on both reliability and modeling.
        out_rel_v = io.StringIO()
        call_command(
            "analyze_study_reliability",
            "--api-mode",
            "--authority", "SWPP",
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--verify-only",
            stdout=out_rel_v,
        )
        self.assertTrue(json.loads(out_rel_v.getvalue())["verified"])

        out_mod_v = io.StringIO()
        call_command(
            "run_study_modeling",
            "--api-mode",
            "--authority", "SWPP",
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--fit-cutoff-utc", fit_cutoff.strftime("%Y-%m-%dT%H:00:00Z"),
            "--validation-start-utc", val_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--holdout-start-utc", hold_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--verify-only",
            stdout=out_mod_v,
        )
        self.assertTrue(json.loads(out_mod_v.getvalue())["verified"])

    def test_multi_year_2025_to_2026_split_pipeline(self):
        target_start = datetime(2025, 12, 20, 0, tzinfo=UTC)
        target_end = datetime(2026, 1, 10, 0, tzinfo=UTC)
        warmup_start = target_start - timedelta(hours=191)
        fit_cutoff = datetime(2025, 12, 31, 17, tzinfo=UTC)
        val_start = datetime(2026, 1, 1, 0, tzinfo=UTC)
        hold_start = datetime(2026, 1, 6, 0, tzinfo=UTC)

        eia_dir, noaa_dir = build_synthetic_api_bundles(
            self.root / "multi",
            start_dt=warmup_start,
            end_dt=target_end,
            authorities=("MISO",),
        )
        manifest_path = self.root / "multi-review.json"
        call_command(
            "run_api_pipeline",
            "--eia-bundle", str(eia_dir),
            "--noaa-bundle", str(noaa_dir),
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--warmup-start-utc", warmup_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--authorities", "MISO",
            "--review-output", str(manifest_path),
            "--skip-modeling",
            stdout=io.StringIO(),
        )
        out = io.StringIO()
        call_command(
            "run_api_pipeline",
            "--start-utc", target_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--end-utc", target_end.strftime("%Y-%m-%dT%H:00:00Z"),
            "--authorities", "MISO",
            "--apply-approval", str(manifest_path),
            "--reviewer", "Multi-year Reviewer",
            "--reason", "Approve 2025->2026 split",
            "--fit-cutoff-utc", fit_cutoff.strftime("%Y-%m-%dT%H:00:00Z"),
            "--validation-start-utc", val_start.strftime("%Y-%m-%dT%H:00:00Z"),
            "--holdout-start-utc", hold_start.strftime("%Y-%m-%dT%H:00:00Z"),
            stdout=out,
        )
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "completed")
        run = ModelRun.objects.get(authority__code="MISO")
        self.assertEqual(run.start_utc, target_start)
        self.assertEqual(run.end_utc, target_end)
        self.assertGreater(run.results["partitions"]["validation"]["hourly_common_sample"]["ols_lagged"]["count"], 0)
        self.assertGreater(run.results["partitions"]["holdout"]["hourly_common_sample"]["ols_lagged"]["count"], 0)

    def test_run_api_pipeline_rejects_prepared_study_database(self):
        now = datetime.now(UTC)
        snap = {"s": 1}
        cfg = {"c": 1}
        PreparationState.objects.create(
            sequence=1,
            status=PreparationState.Status.IN_PROGRESS,
            stage="import_study_demand",
            snapshot_evidence=snap,
            snapshot_sha256=configuration_identity(snap)[1],
            configuration=cfg,
            configuration_sha256=configuration_identity(cfg)[1],
            started_at=now,
        )
        with self.assertRaises(CommandError) as err:
            call_command(
                "run_api_pipeline",
                "--start-utc", "2026-01-01T00:00:00Z",
                "--end-utc", "2026-01-02T00:00:00Z",
                "--skip-modeling",
                "--review-output", str(self.root / "never.json"),
            )
        self.assertIn("prepared_study_database", str(err.exception))
