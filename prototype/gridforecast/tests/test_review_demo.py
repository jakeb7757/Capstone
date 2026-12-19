"""Tests for Phase 5 review_demo startup, PreparationState, warm reuse, and invalid-state diagnostics."""

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

import manage as project_manage
from gridforecast import preparation as prep
from gridforecast.ingestion.eia_study import AUTHORITIES, TARGET_END, TARGET_START
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AnalysisRun,
    Authority,
    ImportRun,
    ModelRun,
    PreparationState,
    SourceArtifact,
    WeatherProxyDefinition,
    WeatherProxyRun,
)
from gridforecast.models.modeling import EXPERIMENT_LABEL
from gridforecast.models.preparation import (
    PREPARATION_SCHEMA_VERSION,
    compute_preparation_fingerprint,
)
from gridforecast.modeling import STUDY_MODEL_ALGORITHM, study_modeling_configuration
from gridforecast.quality import DEVELOPMENT_PARSERS, SCHEMA_VERSION as QUALITY_SCHEMA_VERSION
from gridforecast.study_reliability import STUDY_ALGORITHM as RELIABILITY_ALGORITHM, study_analysis_configuration
from gridforecast.tests.test_study_dashboard import SqlWriteBlocker
from gridforecast.weather_proxies import STUDY_ALGORITHM as WEATHER_PROXY_ALGORITHM, STUDY_PROXY_SPECS


def _write_bytes_sha(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return len(payload), hashlib.sha256(payload).hexdigest()


def _build_synthetic_study_package(root_dir):
    """Build minimal valid EIA/NOAA/approval manifests on disk for isolated tests."""
    root = Path(root_dir)
    eia_dir = root / "data" / "study" / "eia-2025"
    noaa_dir = root / "data" / "study" / "noaa-2025"
    approval_path = root / "data" / "study" / "review_approvals.json"

    eia_art_size, eia_art_sha = _write_bytes_sha(eia_dir / "sample.csv.gz", b"synthetic-eia-gz")
    eia_manifest = {
        "schema_version": "gridforecast-eia-study-2025-v1",
        "sources": {
            "sample.csv": {
                "artifacts": {
                    "sample.csv.gz": {
                        "byte_size": eia_art_size,
                        "sha256": eia_art_sha,
                    }
                }
            }
        },
    }
    _, eia_manifest_sha = _write_bytes_sha(
        eia_dir / "manifest.json",
        json.dumps(eia_manifest, sort_keys=True).encode("utf-8"),
    )

    psv_size, psv_sha = _write_bytes_sha(noaa_dir / "KOKC_2025.psv.gz", b"synthetic-noaa-psv-gz")
    homr_size, homr_sha = _write_bytes_sha(noaa_dir / "KOKC.homr.json.gz", b"synthetic-noaa-homr-gz")
    noaa_manifest = {
        "schema_version": "gridforecast-noaa-study-2025-v1",
        "psvs": {
            "USW00013967_2025.psv": {
                "artifacts": {
                    "KOKC_2025.psv.gz": {
                        "stored": {"byte_size": psv_size, "sha256": psv_sha},
                    }
                }
            }
        },
        "stations": {
            "KOKC": {
                "stored": {"byte_size": homr_size, "sha256": homr_sha},
            }
        },
    }
    _, noaa_manifest_sha = _write_bytes_sha(
        noaa_dir / "manifest.json",
        json.dumps(noaa_manifest, sort_keys=True).encode("utf-8"),
    )

    approvals = {
        "schema_version": "gridforecast-study-selection-approval-v1",
        "eia_manifest_sha256": eia_manifest_sha,
        "noaa_weather": {
            "noaa_manifest_sha256": noaa_manifest_sha,
        },
    }
    _write_bytes_sha(approval_path, json.dumps(approvals, sort_keys=True).encode("utf-8"))
    return root, eia_dir, noaa_dir, approval_path


def _create_synthetic_study_runs():
    """Persist minimal valid ImportRun, WeatherProxyRun, AnalysisRun, and ModelRun rows for all 3 authorities."""
    now = timezone.now()
    artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=123)
    cfg = {"test": "study"}
    _, cfg_sha = configuration_identity(cfg)
    ImportRun.objects.create(
        artifact=artifact,
        parser_name="eia930-study-demand-forecast",
        parser_version="1",
        configuration=cfg,
        configuration_sha256=cfg_sha,
        status=ImportRun.Status.SUCCEEDED,
        started_at=now,
        finished_at=now,
    )

    analysis_runs = {}
    model_runs = {}
    for code in AUTHORITIES:
        clock = Authority.OperatingClock.FIXED_EST if code == "MISO" else Authority.OperatingClock.CENTRAL
        authority = Authority.objects.create(code=code, name=f"Test {code}", operating_clock=clock)
        spec = STUDY_PROXY_SPECS[code]
        wdef = WeatherProxyDefinition.objects.create(
            authority=authority,
            version=spec["version"],
            start_utc=TARGET_START - timedelta(days=31),
            end_utc=TARGET_END,
            primary_count=spec["primary_count"],
            minimum_stations=spec["minimum_stations"],
            configuration={"authority": code},
            configuration_sha256=configuration_identity({"authority": code})[1],
        )
        w_inp = {"authority": code, "weather": "test"}
        wrun = WeatherProxyRun.objects.create(
            definition=wdef,
            input_evidence=w_inp,
            input_sha256=configuration_identity(w_inp)[1],
            algorithm_version=WEATHER_PROXY_ALGORITHM,
            created_at=now,
            summary={"expected_hours": 0},
        )
        a_cfg = study_analysis_configuration(code)
        a_inp = {"authority": code, "analysis": "test"}
        a_res = {"authority": code, "summary": {"expected_hours": 0}}
        arun = AnalysisRun(
            authority=authority,
            weather_proxy_run=wrun,
            start_utc=TARGET_START,
            end_utc=TARGET_END,
            algorithm_version=RELIABILITY_ALGORITHM,
            configuration=a_cfg,
            configuration_sha256=configuration_identity(a_cfg)[1],
            input_evidence=a_inp,
            input_sha256=configuration_identity(a_inp)[1],
            results=a_res,
            result_sha256=configuration_identity(a_res)[1],
            created_at=now,
        )
        AnalysisRun.objects.bulk_create([arun])
        arun = AnalysisRun.objects.get(authority=authority)
        analysis_runs[code] = arun

        m_cfg = study_modeling_configuration(code)
        m_inp = {"authority": code, "modeling": "test"}
        m_pre = {"scaler": "StandardScaler"}
        m_coef = {"intercept": "0.0"}
        m_res = {"authority": code, "availability_check_count": 0, "prediction_row_count": 0}
        mrun = ModelRun(
            authority=authority,
            weather_proxy_run=wrun,
            start_utc=TARGET_START,
            end_utc=TARGET_END,
            fit_cutoff_utc=datetime(2025, 8, 31, 17, tzinfo=UTC),
            algorithm_version=STUDY_MODEL_ALGORITHM,
            experiment_label=EXPERIMENT_LABEL,
            configuration=m_cfg,
            configuration_sha256=configuration_identity(m_cfg)[1],
            input_evidence=m_inp,
            input_sha256=configuration_identity(m_inp)[1],
            preprocessing=m_pre,
            coefficients=m_coef,
            results=m_res,
            result_sha256=configuration_identity(m_res)[1],
            created_at=now,
        )
        ModelRun.objects.bulk_create([mrun])
        model_runs[code] = ModelRun.objects.get(authority=authority)

    return analysis_runs, model_runs


def _synthetic_quality_summary():
    return {
        "schema_version": QUALITY_SCHEMA_VERSION,
        "all_gates_passed": False,
        "failed_gate_count": 1,
        "gap_count": 2,
        "expected_target_hours": 26280,
        "expected_warmup_hours": 2232,
        "zero_duplication_verified": True,
        "failed_gate_ids": ["core_D:ERCO:ERCO D:2025-12"],
        "demand_anomaly_hours": 695,
        "demand_stale_run_count": 18,
        "demand_outlier_hours": 1,
    }


def _forbid_all_preparation_stages():
    stack = ExitStack()
    for target in (
        "gridforecast.preparation.eia_study_demand.import_study_demand",
        "gridforecast.preparation.eia_study_demand.import_study_generation",
        "gridforecast.preparation.eia_study_demand.import_study_fuel_generation",
        "gridforecast.preparation.eia_study_demand.import_study_total_interchange",
        "gridforecast.preparation.eia_study_demand.import_study_bilateral_interchange",
        "gridforecast.preparation.apply_study_selection_approval",
        "gridforecast.preparation.noaa_study_import.import_noaa_study",
        "gridforecast.preparation.apply_noaa_study_selection_approval",
        "gridforecast.preparation.build_study_weather_proxies",
        "gridforecast.preparation.evaluate_study_quality",
        "gridforecast.preparation.build_study_reliability",
        "gridforecast.preparation.build_study_modeling",
    ):
        stack.enter_context(patch(target, side_effect=AssertionError(f"Warm reuse must not call {target}")))
    return stack


class ManagePySettingsDispatchTests(SimpleTestCase):
    def test_review_demo_defaults_to_study_settings_without_explicit_flag(self):
        self.assertEqual(
            project_manage.default_settings_module(["manage.py", "review_demo"]),
            "config.study_settings",
        )
        self.assertEqual(
            project_manage.default_settings_module(["manage.py", "review_demo", "--no-server"]),
            "config.study_settings",
        )
        self.assertEqual(
            project_manage.default_settings_module(["manage.py", "review_demo", "--verify-only"]),
            "config.study_settings",
        )

    def test_explicit_settings_and_other_commands_keep_default_slice_settings(self):
        self.assertEqual(
            project_manage.default_settings_module(["manage.py", "review_demo", "--settings=config.settings"]),
            "config.settings",
        )
        self.assertEqual(
            project_manage.default_settings_module(["manage.py", "review_demo", "--settings", "config.settings"]),
            "config.settings",
        )
        self.assertEqual(project_manage.default_settings_module(["manage.py", "check"]), "config.settings")
        self.assertEqual(project_manage.default_settings_module(["manage.py", "test"]), "config.settings")
        self.assertEqual(project_manage.default_settings_module(["manage.py"]), "config.settings")


class LoopbackAddrportTests(SimpleTestCase):
    def test_accepts_loopback_hosts_and_valid_ports(self):
        self.assertEqual(prep.validate_loopback_addrport("127.0.0.1:8000"), "127.0.0.1:8000")
        self.assertEqual(prep.validate_loopback_addrport("localhost:8080"), "localhost:8080")

    def test_rejects_non_loopback_and_invalid_ports(self):
        for bad in ("0.0.0.0:8000", ":8000", "192.168.1.10:8000", "example.com:8000", "127.0.0.1:0", "127.0.0.1:70000", "127.0.0.1"):
            with self.subTest(bad=bad), self.assertRaises(prep.PreparationError) as ctx:
                prep.validate_loopback_addrport(bad)
            self.assertEqual(ctx.exception.code, "invalid_addrport")


class PreparationStateModelTests(TestCase):
    def _base_fields(self):
        snap = {"manifest": "eia"}
        cfg = {"version": 1}
        inv = {"import_runs": []}
        _, snap_sha = configuration_identity(snap)
        _, cfg_sha = configuration_identity(cfg)
        _, fp_sha = compute_preparation_fingerprint(PREPARATION_SCHEMA_VERSION, snap_sha, cfg_sha, inv)
        return {
            "sequence": 1,
            "schema_version": PREPARATION_SCHEMA_VERSION,
            "snapshot_sha256": snap_sha,
            "configuration_sha256": cfg_sha,
            "snapshot_evidence": snap,
            "configuration": cfg,
            "run_inventory": inv,
            "quality_summary": {"failed_gate_count": 1},
            "started_at": timezone.now(),
            "fp_sha": fp_sha,
        }

    def test_in_progress_to_completed_lifecycle_and_final_immutability(self):
        base = self._base_fields()
        state = PreparationState(
            sequence=base["sequence"],
            status=PreparationState.Status.IN_PROGRESS,
            stage="starting",
            schema_version=base["schema_version"],
            snapshot_sha256=base["snapshot_sha256"],
            configuration_sha256=base["configuration_sha256"],
            fingerprint_sha256="",
            snapshot_evidence=base["snapshot_evidence"],
            configuration=base["configuration"],
            run_inventory={},
            quality_summary={},
            error_code="",
            error_message="",
            started_at=base["started_at"],
            completed_at=None,
        )
        state.full_clean()
        state.save()

        # Advancing stage on an in_progress row is permitted.
        state.stage = "import_study_demand"
        state.full_clean()
        state.save()

        # Mutating immutable snapshot_sha256 while in_progress is rejected.
        state.snapshot_sha256 = "0" * 64
        with self.assertRaises(ValidationError):
            state.full_clean()
        state.refresh_from_db()

        # Transitioning once to completed is permitted and locks all fields thereafter.
        state.status = PreparationState.Status.COMPLETED
        state.stage = "completed"
        state.run_inventory = base["run_inventory"]
        state.quality_summary = base["quality_summary"]
        state.fingerprint_sha256 = base["fp_sha"]
        state.completed_at = timezone.now()
        state.full_clean()
        state.save()

        state.stage = "tampered"
        with self.assertRaises(ValidationError):
            state.full_clean()

    def test_in_progress_to_failed_lifecycle_and_database_constraints(self):
        base = self._base_fields()
        state = PreparationState.objects.create(
            sequence=1,
            status=PreparationState.Status.IN_PROGRESS,
            stage="import_noaa_study",
            schema_version=base["schema_version"],
            snapshot_sha256=base["snapshot_sha256"],
            configuration_sha256=base["configuration_sha256"],
            fingerprint_sha256="",
            snapshot_evidence=base["snapshot_evidence"],
            configuration=base["configuration"],
            started_at=base["started_at"],
        )
        state.status = PreparationState.Status.FAILED
        state.error_code = "boom"
        state.error_message = "Simulated stage failure"
        state.completed_at = timezone.now()
        state.full_clean()
        state.save()

        state.error_message = "Changed after fail"
        with self.assertRaises(ValidationError):
            state.full_clean()

        with self.assertRaises(IntegrityError), transaction.atomic():
            PreparationState.objects.create(
                sequence=2,
                status=PreparationState.Status.COMPLETED,
                stage="completed",
                schema_version=base["schema_version"],
                snapshot_sha256=base["snapshot_sha256"],
                configuration_sha256=base["configuration_sha256"],
                fingerprint_sha256="",
                snapshot_evidence=base["snapshot_evidence"],
                configuration=base["configuration"],
                started_at=base["started_at"],
                completed_at=timezone.now(),
            )


@override_settings(GRIDFORECAST_DASHBOARD_MODE="study")
class PreparationOrchestrationTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self._tmpdir = TemporaryDirectory()
        self.root, self.eia_dir, self.noaa_dir, self.approval_path = _build_synthetic_study_package(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()
        super().tearDown()

    def _run_synthetic_cold(self, *, fail_at_stage=None):
        seen_stages = []
        created_runs = {}

        def fake_stage(stage_name, context):
            seen_stages.append(stage_name)
            if fail_at_stage == stage_name:
                raise RuntimeError(f"Induced failure at {stage_name}")
            if stage_name == "evaluate_study_quality":
                context["quality_summary"] = _synthetic_quality_summary()
            elif stage_name == "build_study_modeling":
                if not AnalysisRun.objects.exists():
                    a_runs, m_runs = _create_synthetic_study_runs()
                else:
                    a_runs = {r.authority.code: r for r in AnalysisRun.objects.select_related("authority")}
                    m_runs = {r.authority.code: r for r in ModelRun.objects.select_related("authority")}
                created_runs["analysis"] = {k: (v, "current") for k, v in a_runs.items()}
                created_runs["modeling"] = {k: (v, "verified") for k, v in m_runs.items()}

        with (
            patch("gridforecast.preparation.eia_study.verify_eia_study", return_value={"ok": True}),
            patch("gridforecast.preparation.noaa_study.verify_noaa_study", return_value={"ok": True}),
            patch("gridforecast.preparation.current_study_reliability_runs", side_effect=lambda **kw: created_runs["analysis"]),
            patch("gridforecast.preparation.current_study_modeling_runs", side_effect=lambda **kw: created_runs["modeling"]),
        ):
            summary = prep.prepare_or_verify_study(
                base_dir=self.root,
                eia_dir=self.eia_dir,
                noaa_dir=self.noaa_dir,
                approval_path=self.approval_path,
                stage_runner=fake_stage,
            )
        return summary, seen_stages, created_runs

    def test_cold_preparation_then_zero_write_warm_reuse_and_verify_only(self):
        summary, seen_stages, created_runs = self._run_synthetic_cold()
        self.assertEqual(summary["mode"], "cold")
        self.assertFalse(summary["reused"])
        self.assertEqual(seen_stages, list(prep.STAGE_ORDER))
        self.assertEqual(PreparationState.objects.count(), 1)
        state = PreparationState.objects.get()
        self.assertEqual(state.status, PreparationState.Status.COMPLETED)
        self.assertEqual(state.fingerprint_sha256, summary["fingerprint_sha256"])
        self.assertEqual(state.quality_summary["failed_gate_count"], 1)

        # Warm reuse must write nothing and invoke zero preparation stages.
        blocker = SqlWriteBlocker()
        with (
            _forbid_all_preparation_stages(),
            patch("gridforecast.preparation.current_study_reliability_runs", return_value=created_runs["analysis"]),
            patch("gridforecast.preparation.current_study_modeling_runs", return_value=created_runs["modeling"]),
            connection.execute_wrapper(blocker),
        ):
            warm = prep.prepare_or_verify_study(
                base_dir=self.root,
                eia_dir=self.eia_dir,
                noaa_dir=self.noaa_dir,
                approval_path=self.approval_path,
            )
            verified = prep.prepare_or_verify_study(
                base_dir=self.root,
                eia_dir=self.eia_dir,
                noaa_dir=self.noaa_dir,
                approval_path=self.approval_path,
                verify_only=True,
            )
        self.assertEqual(blocker.writes, [])
        self.assertEqual(warm["mode"], "warm")
        self.assertTrue(warm["reused"])
        self.assertEqual(warm["fingerprint_sha256"], summary["fingerprint_sha256"])
        self.assertEqual(warm["run_ids"], summary["run_ids"])
        self.assertEqual(verified["fingerprint_sha256"], summary["fingerprint_sha256"])

    def test_slice_settings_and_development_database_are_rejected(self):
        with override_settings(GRIDFORECAST_DASHBOARD_MODE="slice"):
            with self.assertRaises(prep.PreparationError) as ctx:
                prep.prepare_or_verify_study(base_dir=self.root)
            self.assertEqual(ctx.exception.code, "wrong_settings_mode")

        artifact = SourceArtifact.objects.create(sha256="b" * 64, byte_size=10)
        ImportRun.objects.create(
            artifact=artifact,
            parser_name="eia930-balance-slice",
            parser_version="1",
            configuration={"dev": True},
            configuration_sha256=configuration_identity({"dev": True})[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=timezone.now(),
            finished_at=timezone.now(),
        )
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.prepare_or_verify_study(base_dir=self.root)
        self.assertEqual(ctx.exception.code, "development_database")

    def test_invalid_incomplete_failed_untracked_stale_and_corrupt_states_stop_cleanly(self):
        # 1. verify_only on empty DB -> not_prepared
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.prepare_or_verify_study(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir,
                approval_path=self.approval_path, verify_only=True,
            )
        self.assertEqual(ctx.exception.code, "not_prepared")

        # 2. Failed cold run persists failed PreparationState and blocks ordinary launch until --prepare-new-run.
        with self.assertRaises(prep.PreparationError):
            self._run_synthetic_cold(fail_at_stage="import_noaa_study")
        latest = PreparationState.objects.get()
        self.assertEqual(latest.status, PreparationState.Status.FAILED)
        self.assertEqual(latest.stage, "import_noaa_study")
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.prepare_or_verify_study(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
            )
        self.assertEqual(ctx.exception.code, "failed_preparation")

        # 3. Incomplete in_progress state blocks ordinary launch.
        in_prog = PreparationState.objects.create(
            sequence=2,
            status=PreparationState.Status.IN_PROGRESS,
            stage="build_study_reliability",
            schema_version=PREPARATION_SCHEMA_VERSION,
            snapshot_sha256=latest.snapshot_sha256,
            configuration_sha256=latest.configuration_sha256,
            snapshot_evidence=latest.snapshot_evidence,
            configuration=latest.configuration,
            started_at=timezone.now(),
        )
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.prepare_or_verify_study(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
            )
        self.assertEqual(ctx.exception.code, "incomplete_preparation")

        # 4. Explicit --prepare-new-run recovers cleanly to sequence=3 without deleting sequence 1/2 history.
        created_runs = {}

        def recover_stage(stage_name, context):
            if stage_name == "evaluate_study_quality":
                context["quality_summary"] = _synthetic_quality_summary()
            elif stage_name == "build_study_modeling":
                a_runs, m_runs = _create_synthetic_study_runs()
                created_runs["analysis"] = {k: (v, "current") for k, v in a_runs.items()}
                created_runs["modeling"] = {k: (v, "verified") for k, v in m_runs.items()}

        with (
            patch("gridforecast.preparation.eia_study.verify_eia_study", return_value={"ok": True}),
            patch("gridforecast.preparation.noaa_study.verify_noaa_study", return_value={"ok": True}),
            patch("gridforecast.preparation.current_study_reliability_runs", side_effect=lambda **kw: created_runs["analysis"]),
            patch("gridforecast.preparation.current_study_modeling_runs", side_effect=lambda **kw: created_runs["modeling"]),
        ):
            recovered = prep.prepare_or_verify_study(
                base_dir=self.root,
                eia_dir=self.eia_dir,
                noaa_dir=self.noaa_dir,
                approval_path=self.approval_path,
                prepare_new_run=True,
                stage_runner=recover_stage,
            )
        self.assertEqual(recovered["mode"], "recovery")
        self.assertEqual(recovered["sequence"], 3)
        self.assertEqual(PreparationState.objects.count(), 3)
        self.assertEqual(in_prog.sequence, 2)

        # 5. Stale schema (pending migrations) fails cleanly.
        with patch("gridforecast.preparation.applied_and_pending_migrations", return_value=(["0020_preparation_state"], ["gridforecast.0021_future"])):
            with self.assertRaises(prep.PreparationError) as ctx:
                prep.verify_warm_preparation(
                    base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
                )
            self.assertEqual(ctx.exception.code, "stale_schema")

        # 6. Stale configuration fails cleanly.
        with patch("gridforecast.preparation.RELIABILITY_ALGORITHM", "modified-v2"):
            with self.assertRaises(prep.PreparationError) as ctx:
                prep.verify_warm_preparation(
                    base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
                )
            self.assertEqual(ctx.exception.code, "stale_configuration")

        # 7. Corrupt database watermark (extra row added outside PreparationState) fails cleanly.
        SourceArtifact.objects.create(sha256="c" * 64, byte_size=99)
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.verify_warm_preparation(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
            )
        self.assertEqual(ctx.exception.code, "corrupt_preparation")

        # 8. Tampered frozen artifact triggers stale_or_missing_sources.
        (self.eia_dir / "sample.csv.gz").write_bytes(b"tampered")
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.verify_warm_preparation(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
            )
        self.assertEqual(ctx.exception.code, "stale_or_missing_sources")

    def test_untracked_database_with_domain_rows_refuses_silent_prep(self):
        Authority.objects.create(code="SWPP", name="Test SWPP", operating_clock=Authority.OperatingClock.CENTRAL)
        with self.assertRaises(prep.PreparationError) as ctx:
            prep.prepare_or_verify_study(
                base_dir=self.root, eia_dir=self.eia_dir, noaa_dir=self.noaa_dir, approval_path=self.approval_path,
            )
        self.assertEqual(ctx.exception.code, "untracked_database")

    def test_review_demo_cli_no_server_verify_only_and_runserver_dispatch(self):
        warm_payload = {
            "mode": "warm",
            "reused": True,
            "verified": True,
            "sequence": 1,
            "schema_version": PREPARATION_SCHEMA_VERSION,
            "snapshot_sha256": "a" * 64,
            "configuration_sha256": "b" * 64,
            "fingerprint_sha256": "c" * 64,
            "elapsed_ms": 120,
            "run_ids": {"analysis_runs": {}, "model_runs": {}},
            "quality_summary": {"failed_gate_count": 16, "gap_count": 65},
        }
        stdout = io.StringIO()
        with (
            patch("gridforecast.management.commands.review_demo.prepare_or_verify_study", return_value=warm_payload) as mock_prep,
            patch("gridforecast.management.commands.review_demo.call_command") as mock_call,
        ):
            call_command("review_demo", "--no-server", stdout=stdout)
        mock_prep.assert_called_once()
        mock_call.assert_not_called()
        self.assertEqual(json.loads(stdout.getvalue())["fingerprint_sha256"], "c" * 64)

        stdout = io.StringIO()
        with (
            patch("gridforecast.management.commands.review_demo.prepare_or_verify_study", return_value=warm_payload),
            patch("gridforecast.management.commands.review_demo.call_command") as mock_call,
        ):
            call_command("review_demo", "--addrport", "localhost:8012", stdout=stdout)
        mock_call.assert_called_once_with("runserver", "localhost:8012", use_reloader=False)
        self.assertIn("http://localhost:8012/", stdout.getvalue())

        with self.assertRaises(CommandError):
            call_command("review_demo", "--addrport", "0.0.0.0:8000", "--no-server")
        with self.assertRaises(CommandError):
            call_command("review_demo", "--verify-only", "--prepare-new-run")

    def test_startup_imports_keep_sklearn_and_matplotlib_lazy(self):
        prototype_dir = Path(__file__).resolve().parents[2]
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.study_settings",
            "DJANGO_SECRET_KEY": "lazy-import-test-secret-key",
        }
        code = (
            "import sys, django; "
            "django.setup(); "
            "import gridforecast.preparation, gridforecast.selectors, config.urls; "
            "assert 'sklearn' not in sys.modules, 'sklearn eagerly imported'; "
            "assert 'matplotlib' not in sys.modules, 'matplotlib eagerly imported'; "
            "print('OK')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=prototype_dir,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "OK")
