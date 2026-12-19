"""Persistent Phase 5 study preparation, <3s warm verification, and recovery (ADRs 0021, 0059)."""

from contextlib import contextmanager
import gc
import hashlib
import json
from pathlib import Path
import time

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.models import Count, Max
from django.db.models.functions import Coalesce
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from gridforecast.ingestion import eia_study, eia_study_demand, noaa_study, noaa_study_import
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.modeling import (
    MODEL_CONFIG_SCHEMA,
    STUDY_MODEL_ALGORITHM,
    ModelingError,
    build_study_modeling,
    current_study_modeling_runs,
    study_modeling_configuration,
)
from gridforecast.models import (
    AnalysisRun,
    ImportRun,
    ModelRun,
    PreparationState,
    WeatherProxyRun,
)
from gridforecast.models.preparation import (
    PREPARATION_SCHEMA_VERSION,
    compute_preparation_fingerprint,
)
from gridforecast.quality import (
    DEVELOPMENT_PARSERS,
    SCHEMA_VERSION as QUALITY_SCHEMA_VERSION,
    StudyQualityError,
    evaluate_study_quality,
)
from gridforecast.study_demand_selection import (
    APPROVAL_MANIFEST_SCHEMA,
    APPROVAL_POLICY,
    StudyDemandSelectionError,
    apply_study_selection_approval,
)
from gridforecast.study_reliability import (
    STUDY_ALGORITHM as RELIABILITY_ALGORITHM,
    STUDY_CONFIG_SCHEMA as RELIABILITY_CONFIG_SCHEMA,
    AnalysisError,
    build_study_reliability,
    current_study_reliability_runs,
    study_analysis_configuration,
)
from gridforecast.weather_proxies import (
    STUDY_ALGORITHM as WEATHER_PROXY_ALGORITHM,
    STUDY_PROXY_SPECS,
    WeatherProxyError,
    build_study_weather_proxies,
)
from gridforecast.weather_selection import (
    POLICY as WEATHER_SELECTION_POLICY,
    STUDY_APPROVAL_MANIFEST_SCHEMA,
    WeatherSelectionError,
    apply_noaa_study_selection_approval,
)


DEFAULT_APPROVAL_PATH = Path("data/study/review_approvals.json")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
STAGE_ORDER = (
    "import_study_demand",
    "import_study_generation",
    "import_study_fuel_generation",
    "import_study_total_interchange",
    "import_study_bilateral_interchange",
    "apply_eia_study_selection",
    "import_noaa_study",
    "apply_noaa_study_selection",
    "build_study_weather_proxies",
    "evaluate_study_quality",
    "build_study_reliability",
    "build_study_modeling",
)
_READ_CHUNK_BYTES = 1024 * 1024


class PreparationError(ValueError):
    """Actionable failure for cold preparation, warm verification, or invalid state."""

    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)


def _require(condition, code, message):
    if not condition:
        raise PreparationError(code, message)


def validate_loopback_addrport(addrport):
    """Restrict review_demo HTTP binding strictly to 127.0.0.1:<port> or localhost:<port> (ADR-0014)."""
    _require(
        isinstance(addrport, str) and bool(addrport.strip()) and ":" in addrport,
        "invalid_addrport",
        "Use loopback host:port (127.0.0.1:8000 or localhost:8000).",
    )
    host, _, port_text = addrport.strip().rpartition(":")
    _require(
        host in LOOPBACK_HOSTS,
        "invalid_addrport",
        f"Refusing non-loopback host {host!r}; only 127.0.0.1 or localhost is permitted.",
    )
    _require(
        port_text.isdigit() and 1 <= int(port_text) <= 65535,
        "invalid_addrport",
        f"Invalid TCP port {port_text!r}; supply an integer between 1 and 65535.",
    )
    return f"{host}:{int(port_text)}"


def _resolve_study_paths(*, base_dir, eia_dir=None, noaa_dir=None, approval_path=None):
    base = Path(base_dir).resolve()
    eia_path = Path(eia_dir) if eia_dir is not None else base / eia_study.STUDY_DIRECTORY
    noaa_path = Path(noaa_dir) if noaa_dir is not None else base / noaa_study.STUDY_DIRECTORY
    approval_file = Path(approval_path) if approval_path is not None else base / DEFAULT_APPROVAL_PATH
    return base, eia_path, noaa_path, approval_file


def _sha256_file(path):
    hasher = hashlib.sha256()
    size = 0
    try:
        with Path(path).open("rb") as handle:
            while True:
                chunk = handle.read(_READ_CHUNK_BYTES)
                if not chunk:
                    break
                hasher.update(chunk)
                size += len(chunk)
    except OSError as error:
        raise PreparationError("stale_or_missing_sources", f"Missing or unreadable study file: {path}") from error
    return size, hasher.hexdigest()


def _read_json_file(path, label):
    try:
        raw = Path(path).read_bytes()
    except OSError as error:
        raise PreparationError("stale_or_missing_sources", f"Missing or unreadable study file: {path}") from error
    size = len(raw)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PreparationError("stale_or_missing_sources", f"Invalid JSON in {label}: {path}") from error
    _require(isinstance(data, dict), "stale_or_missing_sources", f"{label} must be a JSON object.")
    return data, size, digest


@contextmanager
def _sqlite_cold_prep_pragmas():
    """Enlarge SQLite page cache and keep temp tables in memory during cold preparation only."""
    if connection.vendor != "sqlite":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA cache_size")
        orig_cache = int(cursor.fetchone()[0])
        cursor.execute("PRAGMA temp_store")
        orig_temp = int(cursor.fetchone()[0])
        cursor.execute("PRAGMA cache_size = -65536")
        cursor.execute("PRAGMA temp_store = MEMORY")
    try:
        yield
    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"PRAGMA cache_size = {orig_cache}")
                cursor.execute(f"PRAGMA temp_store = {orig_temp}")
        except DatabaseError:
            pass


def collect_snapshot_evidence(*, base_dir, eia_dir=None, noaa_dir=None, approval_path=None):
    """Verify frozen study manifests and stored artifact SHA-256 digests without decompressing payloads."""
    _, eia_path, noaa_path, approval_file = _resolve_study_paths(
        base_dir=base_dir,
        eia_dir=eia_dir,
        noaa_dir=noaa_dir,
        approval_path=approval_path,
    )
    eia_manifest, eia_manifest_size, eia_manifest_sha = _read_json_file(
        eia_path / eia_study.MANIFEST_NAME, "EIA study manifest",
    )
    noaa_manifest, noaa_manifest_size, noaa_manifest_sha = _read_json_file(
        noaa_path / noaa_study.MANIFEST_NAME, "NOAA study manifest",
    )
    approvals, approval_size, approval_sha = _read_json_file(approval_file, "Study approval manifest")

    _require(
        approvals.get("eia_manifest_sha256") == eia_manifest_sha,
        "stale_or_missing_sources",
        "review_approvals.json eia_manifest_sha256 disagrees with eia-2025/manifest.json.",
    )
    noaa_approval = approvals.get("noaa_weather")
    _require(
        isinstance(noaa_approval, dict) and noaa_approval.get("noaa_manifest_sha256") == noaa_manifest_sha,
        "stale_or_missing_sources",
        "review_approvals.json noaa_manifest_sha256 disagrees with noaa-2025/manifest.json.",
    )

    eia_artifacts = {}
    sources = eia_manifest.get("sources")
    _require(isinstance(sources, dict) and bool(sources), "stale_or_missing_sources", "EIA manifest missing sources.")
    for source_name in sorted(sources):
        artifacts = sources[source_name].get("artifacts")
        _require(isinstance(artifacts, dict), "stale_or_missing_sources", f"Missing EIA artifacts for {source_name}.")
        for filename in sorted(artifacts):
            expected = artifacts[filename]
            actual_size, actual_sha = _sha256_file(eia_path / filename)
            _require(
                actual_size == expected.get("byte_size") and actual_sha == expected.get("sha256"),
                "stale_or_missing_sources",
                f"Frozen EIA artifact mismatch for {filename}.",
            )
            eia_artifacts[filename] = {"byte_size": actual_size, "sha256": actual_sha}

    noaa_artifacts = {}
    psvs = noaa_manifest.get("psvs")
    stations = noaa_manifest.get("stations")
    _require(
        isinstance(psvs, dict) and bool(psvs) and isinstance(stations, dict) and bool(stations),
        "stale_or_missing_sources",
        "NOAA manifest missing psvs or stations.",
    )
    for psv_name in sorted(psvs):
        artifacts = psvs[psv_name].get("artifacts")
        _require(isinstance(artifacts, dict), "stale_or_missing_sources", f"Missing NOAA artifacts for {psv_name}.")
        for filename in sorted(artifacts):
            stored = artifacts[filename].get("stored", {})
            actual_size, actual_sha = _sha256_file(noaa_path / filename)
            _require(
                actual_size == stored.get("byte_size") and actual_sha == stored.get("sha256"),
                "stale_or_missing_sources",
                f"Frozen NOAA artifact mismatch for {filename}.",
            )
            noaa_artifacts[filename] = {"byte_size": actual_size, "sha256": actual_sha}

    for icao in sorted(stations):
        filename = f"{icao}.homr.json.gz"
        stored = stations[icao].get("stored", {})
        actual_size, actual_sha = _sha256_file(noaa_path / filename)
        _require(
            actual_size == stored.get("byte_size") and actual_sha == stored.get("sha256"),
            "stale_or_missing_sources",
            f"Frozen NOAA HOMR artifact mismatch for {filename}.",
        )
        noaa_artifacts[filename] = {"byte_size": actual_size, "sha256": actual_sha}

    evidence = {
        "eia_manifest": {"byte_size": eia_manifest_size, "sha256": eia_manifest_sha},
        "noaa_manifest": {"byte_size": noaa_manifest_size, "sha256": noaa_manifest_sha},
        "review_approvals": {"byte_size": approval_size, "sha256": approval_sha},
        "eia_artifacts": eia_artifacts,
        "noaa_artifacts": noaa_artifacts,
    }
    _, snapshot_sha256 = configuration_identity(evidence)
    return evidence, snapshot_sha256


def applied_and_pending_migrations():
    """Inspect applied gridforecast migrations and pending migration plan without writing."""
    executor = MigrationExecutor(connection)
    pending = sorted(
        f"{migration.app_label}.{migration.name}"
        for migration, _ in executor.migration_plan(executor.loader.graph.leaf_nodes())
    )
    applied = sorted(name for app_label, name in executor.loader.applied_migrations if app_label == "gridforecast")
    return applied, pending


def collect_study_configuration(*, applied_migrations):
    """Build deterministic float-free configuration payload and SHA-256 across all 12 stages."""
    config = {
        "schema_version": PREPARATION_SCHEMA_VERSION,
        "applied_migrations": list(applied_migrations),
        "eia_package_schema": eia_study.SCHEMA_VERSION,
        "noaa_package_schema": noaa_study.SCHEMA_VERSION,
        "eia_parsers": {
            "demand_forecast": {
                "name": eia_study_demand.PARSER_NAME,
                "version": eia_study_demand.PARSER_VERSION,
            },
            "aggregate_generation": {
                "name": eia_study_demand.GENERATION_IMPORT.parser_name,
                "version": eia_study_demand.GENERATION_IMPORT.parser_version,
            },
            "fuel_generation": {
                "name": eia_study_demand.FUEL_IMPORT.parser_name,
                "version": eia_study_demand.FUEL_IMPORT.parser_version,
            },
            "total_interchange": {
                "name": eia_study_demand.TOTAL_INTERCHANGE_IMPORT.parser_name,
                "version": eia_study_demand.TOTAL_INTERCHANGE_IMPORT.parser_version,
            },
            "bilateral_interchange": {
                "name": eia_study_demand.BILATERAL_PARSER_NAME,
                "version": eia_study_demand.BILATERAL_PARSER_VERSION,
            },
        },
        "noaa_parser": {
            "name": noaa_study_import.PARSER_NAME,
            "version": noaa_study_import.PARSER_VERSION,
        },
        "selection_policies": {
            "eia_schema": APPROVAL_MANIFEST_SCHEMA,
            "eia_policy": APPROVAL_POLICY,
            "noaa_schema": STUDY_APPROVAL_MANIFEST_SCHEMA,
            "noaa_policy": WEATHER_SELECTION_POLICY,
        },
        "weather_proxies": {
            "algorithm": WEATHER_PROXY_ALGORITHM,
            "specs": {
                auth: {
                    "version": spec["version"],
                    "primaries": list(spec["primaries"]),
                    "backup": spec["backup"],
                    "primary_count": spec["primary_count"],
                    "minimum_stations": spec["minimum_stations"],
                }
                for auth, spec in sorted(STUDY_PROXY_SPECS.items())
            },
        },
        "quality_schema": QUALITY_SCHEMA_VERSION,
        "reliability": {
            "algorithm_version": RELIABILITY_ALGORITHM,
            "config_schema": RELIABILITY_CONFIG_SCHEMA,
            "by_authority": {code: study_analysis_configuration(code) for code in eia_study.AUTHORITIES},
        },
        "modeling": {
            "algorithm_version": STUDY_MODEL_ALGORITHM,
            "config_schema": MODEL_CONFIG_SCHEMA,
            "by_authority": {code: study_modeling_configuration(code) for code in eia_study.AUTHORITIES},
        },
    }
    _, config_sha256 = configuration_identity(config)
    return config, config_sha256


def _domain_models():
    return tuple(
        model
        for model in apps.get_app_config("gridforecast").get_models()
        if model is not PreparationState
    )


def _any_domain_rows(existing_tables):
    for model in _domain_models():
        if model._meta.db_table in existing_tables and model.objects.exists():
            return True
    return False


def collect_run_inventory():
    """Collect persisted run identities and append-only table watermarks (zero binary floats)."""
    import_runs = [
        {
            "id": row["id"],
            "parser_name": row["parser_name"],
            "parser_version": row["parser_version"],
            "status": row["status"],
            "configuration_sha256": row["configuration_sha256"],
            "artifact_sha256": row["artifact__sha256"],
        }
        for row in ImportRun.objects.order_by("id").values(
            "id", "parser_name", "parser_version", "status", "configuration_sha256", "artifact__sha256",
        )
    ]

    weather_runs = {}
    for run in WeatherProxyRun.objects.select_related("definition__authority").order_by(
        "definition__authority__code", "id",
    ):
        weather_runs.setdefault(run.definition.authority.code, []).append({
            "id": run.id,
            "definition_version": run.definition.version,
            "algorithm_version": run.algorithm_version,
            "input_sha256": run.input_sha256,
        })

    analysis_runs = {}
    for run in AnalysisRun.objects.select_related("authority").order_by("authority__code", "id"):
        analysis_runs.setdefault(run.authority.code, []).append({
            "id": run.id,
            "algorithm_version": run.algorithm_version,
            "configuration_sha256": run.configuration_sha256,
            "input_sha256": run.input_sha256,
            "result_sha256": run.result_sha256,
        })

    model_runs = {}
    for run in ModelRun.objects.select_related("authority").order_by("authority__code", "id"):
        model_runs.setdefault(run.authority.code, []).append({
            "id": run.id,
            "algorithm_version": run.algorithm_version,
            "configuration_sha256": run.configuration_sha256,
            "input_sha256": run.input_sha256,
            "result_sha256": run.result_sha256,
        })

    table_watermarks = {}
    for model in sorted(_domain_models(), key=lambda m: m.__name__):
        agg = model.objects.aggregate(
            cnt=Count("pk"),
            max_id=Coalesce(Max("pk"), 0),
        )
        table_watermarks[model.__name__] = {"count": agg["cnt"], "max_id": agg["max_id"]}

    return {
        "import_runs": import_runs,
        "weather_proxy_runs": weather_runs,
        "analysis_runs": analysis_runs,
        "model_runs": model_runs,
        "table_watermarks": table_watermarks,
    }


def summarize_quality_report(report):
    """Extract float-free ADR-0009 and ADR-0064 audit summary for PreparationState persistence."""
    join_check = report["join_multiplicity_check"]
    failed_gate_ids = [
        f"{gate['category']}:{gate['authority']}:{gate['target']}:{gate['scope']}"
        for gate in report["failed_gates"]
    ]
    demand_anomalies = report.get("demand_anomalies", {})
    return {
        "schema_version": report["schema_version"],
        "all_gates_passed": bool(report["all_gates_passed"]),
        "failed_gate_count": len(failed_gate_ids),
        "gap_count": len(report["gaps_gt_24h"]),
        "expected_target_hours": int(join_check["target_authority_hours"]),
        "expected_warmup_hours": int(join_check["warmup_authority_hours"]),
        "zero_duplication_verified": bool(join_check["zero_duplication_verified"]),
        "failed_gate_ids": failed_gate_ids,
        "demand_anomaly_hours": int(demand_anomalies.get("total_flagged_hours", 0)),
        "demand_stale_run_count": int(demand_anomalies.get("total_stale_run_count", 0)),
        "demand_outlier_hours": int(demand_anomalies.get("total_outlier_hours", 0)),
    }


def _require_study_mode():
    _require(
        getattr(settings, "GRIDFORECAST_DASHBOARD_MODE", "slice") == "study",
        "wrong_settings_mode",
        "review_demo requires study settings (GRIDFORECAST_DASHBOARD_MODE='study'). "
        "Run without --settings or pass --settings=config.study_settings.",
    )


def _reject_development_runs(existing_tables):
    if ImportRun._meta.db_table in existing_tables:
        _require(
            not ImportRun.objects.filter(parser_name__in=DEVELOPMENT_PARSERS).exists(),
            "development_database",
            "Development-slice ImportRuns detected; review_demo refuses to mix slice and study databases.",
        )


def _current_run_ids(analysis_statuses, model_statuses):
    return {
        "analysis_runs": {code: run.pk for code, (run, _) in analysis_statuses.items()},
        "model_runs": {code: run.pk for code, (run, _) in model_statuses.items()},
    }


def verify_warm_preparation(*, base_dir, eia_dir=None, noaa_dir=None, approval_path=None):
    """Strictly read-only verification of prepared study database (<3s warm target)."""
    started = time.perf_counter()
    _require_study_mode()
    existing_tables = set(connection.introspection.table_names())
    _reject_development_runs(existing_tables)

    if PreparationState._meta.db_table not in existing_tables:
        if _any_domain_rows(existing_tables):
            raise PreparationError(
                "untracked_database",
                "Database has existing rows without PreparationState tracking; inspect before recovery.",
            )
        raise PreparationError(
            "not_prepared",
            "Study database is empty and unmigrated. Run `python manage.py review_demo` to prepare.",
        )

    applied_migrations, pending_migrations = applied_and_pending_migrations()
    _require(
        not pending_migrations,
        "stale_schema",
        f"Pending database migrations detected: {', '.join(pending_migrations)}. "
        "Inspect schema before running `--prepare-new-run`.",
    )

    latest = PreparationState.objects.order_by("-sequence").first()
    if latest is None:
        if _any_domain_rows(existing_tables):
            raise PreparationError(
                "untracked_database",
                "Existing database tables contain rows without any PreparationState record.",
            )
        raise PreparationError(
            "not_prepared",
            "Study database has not been prepared yet. Run `python manage.py review_demo`.",
        )

    if latest.status == PreparationState.Status.IN_PROGRESS:
        raise PreparationError(
            "incomplete_preparation",
            f"Preparation sequence {latest.sequence} stopped incomplete at stage '{latest.stage}'. "
            "Run `python manage.py review_demo --prepare-new-run` after inspection.",
        )
    if latest.status == PreparationState.Status.FAILED:
        raise PreparationError(
            "failed_preparation",
            f"Preparation sequence {latest.sequence} failed at stage '{latest.stage}' "
            f"({latest.error_code}): {latest.error_message}. "
            "Run `python manage.py review_demo --prepare-new-run` after inspection.",
        )

    try:
        latest.full_clean()
    except ValidationError as error:
        raise PreparationError("corrupt_preparation", f"Latest PreparationState failed validation: {error}") from error

    snapshot_evidence, snapshot_sha = collect_snapshot_evidence(
        base_dir=base_dir,
        eia_dir=eia_dir,
        noaa_dir=noaa_dir,
        approval_path=approval_path,
    )
    _require(
        snapshot_sha == latest.snapshot_sha256 and snapshot_evidence == latest.snapshot_evidence,
        "stale_snapshot",
        "Frozen study source snapshot differs from prepared PreparationState.",
    )

    config, config_sha = collect_study_configuration(applied_migrations=applied_migrations)
    if config.get("applied_migrations") != latest.configuration.get("applied_migrations"):
        raise PreparationError(
            "stale_schema",
            "Applied migration history differs from prepared PreparationState.",
        )
    _require(
        config_sha == latest.configuration_sha256 and config == latest.configuration,
        "stale_configuration",
        "Study configuration or algorithm versions differ from prepared PreparationState.",
    )

    run_inventory = collect_run_inventory()
    _, expected_fp = compute_preparation_fingerprint(
        latest.schema_version,
        snapshot_sha,
        config_sha,
        run_inventory,
    )
    if run_inventory != latest.run_inventory or expected_fp != latest.fingerprint_sha256:
        raise PreparationError(
            "corrupt_preparation",
            "Live SQLite run inventory or table watermarks disagree with PreparationState fingerprint.",
        )

    analysis_statuses = current_study_reliability_runs(authorities="all", verify_live_inputs=False)
    bad_analysis = {code: status for code, (run, status) in analysis_statuses.items() if run is None}
    _require(
        not bad_analysis,
        "corrupt_preparation",
        "Phase 3 reliability verification failed: "
        + ", ".join(f"{code}={status}" for code, status in sorted(bad_analysis.items())),
    )

    model_statuses = current_study_modeling_runs(authorities="all", verify_live_inputs=False)
    bad_models = {code: status for code, (run, status) in model_statuses.items() if run is None}
    _require(
        not bad_models,
        "corrupt_preparation",
        "Phase 4 modeling verification failed: "
        + ", ".join(f"{code}={status}" for code, status in sorted(bad_models.items())),
    )

    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    return {
        "mode": "warm",
        "reused": True,
        "verified": True,
        "sequence": latest.sequence,
        "schema_version": latest.schema_version,
        "snapshot_sha256": latest.snapshot_sha256,
        "configuration_sha256": latest.configuration_sha256,
        "fingerprint_sha256": latest.fingerprint_sha256,
        "elapsed_ms": elapsed_ms,
        "run_ids": _current_run_ids(analysis_statuses, model_statuses),
        "quality_summary": latest.quality_summary,
    }


def _execute_default_stage(stage_name, context):
    base_dir = context["base_dir"]
    eia_dir = context["eia_dir"]
    noaa_dir = context["noaa_dir"]
    approval_path = context["approval_path"]

    if stage_name == "import_study_demand":
        return eia_study_demand.import_study_demand(eia_dir, base_dir=base_dir)
    if stage_name == "import_study_generation":
        return eia_study_demand.import_study_generation(eia_dir, base_dir=base_dir)
    if stage_name == "import_study_fuel_generation":
        return eia_study_demand.import_study_fuel_generation(eia_dir, base_dir=base_dir)
    if stage_name == "import_study_total_interchange":
        return eia_study_demand.import_study_total_interchange(eia_dir, base_dir=base_dir)
    if stage_name == "import_study_bilateral_interchange":
        return eia_study_demand.import_study_bilateral_interchange(eia_dir, base_dir=base_dir)
    if stage_name == "apply_eia_study_selection":
        return apply_study_selection_approval(approval_path, cohorts=None, directory=eia_dir, base_dir=base_dir)
    if stage_name == "import_noaa_study":
        return noaa_study_import.import_noaa_study(noaa_dir, base_dir=base_dir)
    if stage_name == "apply_noaa_study_selection":
        return apply_noaa_study_selection_approval(approval_path, directory=noaa_dir, base_dir=base_dir)
    if stage_name == "build_study_weather_proxies":
        return build_study_weather_proxies(authorities="all", directory=noaa_dir, base_dir=base_dir)
    if stage_name == "evaluate_study_quality":
        report = evaluate_study_quality()
        context["quality_summary"] = summarize_quality_report(report)
        return context["quality_summary"]
    if stage_name == "build_study_reliability":
        return build_study_reliability(authorities="all")
    if stage_name == "build_study_modeling":
        return build_study_modeling(authorities="all")
    raise PreparationError("unknown_stage", f"Unknown preparation stage: {stage_name}")


def run_cold_preparation(
    *,
    base_dir,
    eia_dir=None,
    noaa_dir=None,
    approval_path=None,
    mode="cold",
    progress_callback=None,
    stage_runner=None,
):
    """Execute full 12-stage study preparation (or idempotent recovery) and record PreparationState."""
    started = time.perf_counter()
    _require_study_mode()
    _require(
        not connection.in_atomic_block,
        "outer_transaction",
        "Run cold study preparation outside an enclosing transaction.",
    )
    base, eia_path, noaa_path, approval_file = _resolve_study_paths(
        base_dir=base_dir,
        eia_dir=eia_dir,
        noaa_dir=noaa_dir,
        approval_path=approval_path,
    )

    snapshot_evidence, snapshot_sha = collect_snapshot_evidence(
        base_dir=base,
        eia_dir=eia_path,
        noaa_dir=noaa_path,
        approval_path=approval_file,
    )
    try:
        eia_study.verify_eia_study(eia_path)
        noaa_study.verify_noaa_study(noaa_path)
    except (EIAInputError, NOAAInputError) as error:
        raise PreparationError("stale_or_missing_sources", f"Frozen study package failed verification: {error}") from error

    if progress_callback is not None:
        progress_callback("Applying database migrations...")
    call_command("migrate", verbosity=0, interactive=False)

    existing_tables = set(connection.introspection.table_names())
    _reject_development_runs(existing_tables)

    applied_migrations, pending_migrations = applied_and_pending_migrations()
    _require(not pending_migrations, "stale_schema", "Migrations remain pending after migrate --noinput.")
    config, config_sha = collect_study_configuration(applied_migrations=applied_migrations)

    with transaction.atomic():
        next_seq = (PreparationState.objects.aggregate(m=Max("sequence"))["m"] or 0) + 1
        state = PreparationState(
            sequence=next_seq,
            status=PreparationState.Status.IN_PROGRESS,
            stage="starting",
            schema_version=PREPARATION_SCHEMA_VERSION,
            snapshot_sha256=snapshot_sha,
            configuration_sha256=config_sha,
            fingerprint_sha256="",
            snapshot_evidence=snapshot_evidence,
            configuration=config,
            run_inventory={},
            quality_summary={},
            error_code="",
            error_message="",
            started_at=timezone.now(),
            completed_at=None,
        )
        state.full_clean()
        state.save()

    context = {
        "base_dir": base,
        "eia_dir": eia_path,
        "noaa_dir": noaa_path,
        "approval_path": approval_file,
        "quality_summary": {},
    }
    runner = stage_runner or _execute_default_stage
    stage_timings_ms = {}

    try:
        with _sqlite_cold_prep_pragmas():
            for index, stage_name in enumerate(STAGE_ORDER, start=1):
                state.stage = stage_name
                state.full_clean()
                state.save(update_fields=["stage"])
                if progress_callback is not None:
                    progress_callback(f"[{index}/{len(STAGE_ORDER)}] Running {stage_name}...")
                t0 = time.perf_counter()
                runner(stage_name, context)
                stage_timings_ms[stage_name] = int(round((time.perf_counter() - t0) * 1000))
                gc.collect()

        quality_summary = context.get("quality_summary") or {}
        if not quality_summary:
            quality_summary = summarize_quality_report(evaluate_study_quality())

        analysis_statuses = current_study_reliability_runs(authorities="all", verify_live_inputs=False)
        bad_analysis = {code: status for code, (run, status) in analysis_statuses.items() if run is None}
        _require(
            not bad_analysis,
            "corrupt_preparation",
            "Completed reliability verification failed: "
            + ", ".join(f"{code}={status}" for code, status in sorted(bad_analysis.items())),
        )

        model_statuses = current_study_modeling_runs(authorities="all", verify_live_inputs=False)
        bad_models = {code: status for code, (run, status) in model_statuses.items() if run is None}
        _require(
            not bad_models,
            "corrupt_preparation",
            "Completed modeling verification failed: "
            + ", ".join(f"{code}={status}" for code, status in sorted(bad_models.items())),
        )

        run_inventory = collect_run_inventory()
        _, fingerprint_sha = compute_preparation_fingerprint(
            PREPARATION_SCHEMA_VERSION,
            snapshot_sha,
            config_sha,
            run_inventory,
        )
        with transaction.atomic():
            state.status = PreparationState.Status.COMPLETED
            state.stage = "completed"
            state.run_inventory = run_inventory
            state.quality_summary = quality_summary
            state.fingerprint_sha256 = fingerprint_sha
            state.completed_at = timezone.now()
            state.full_clean()
            state.save()
    except Exception as error:
        err_code = getattr(error, "code", None) or type(error).__name__
        clean_code = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in str(err_code))[:64] or "preparation_failed"
        err_msg = str(error) or type(error).__name__
        try:
            with transaction.atomic():
                state.status = PreparationState.Status.FAILED
                state.error_code = clean_code
                state.error_message = err_msg[:2000]
                state.completed_at = timezone.now()
                state.full_clean()
                state.save()
        except Exception:
            pass
        if isinstance(error, PreparationError):
            raise
        if isinstance(
            error,
            (
                EIAInputError,
                NOAAInputError,
                StudyDemandSelectionError,
                WeatherSelectionError,
                WeatherProxyError,
                StudyQualityError,
                AnalysisError,
                ModelingError,
                ValidationError,
                DatabaseError,
            ),
        ):
            raise PreparationError(clean_code, err_msg) from error
        raise PreparationError(clean_code, err_msg) from error

    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    return {
        "mode": mode,
        "reused": False,
        "verified": True,
        "sequence": state.sequence,
        "schema_version": state.schema_version,
        "snapshot_sha256": state.snapshot_sha256,
        "configuration_sha256": state.configuration_sha256,
        "fingerprint_sha256": state.fingerprint_sha256,
        "elapsed_ms": elapsed_ms,
        "stage_timings_ms": stage_timings_ms,
        "run_ids": _current_run_ids(analysis_statuses, model_statuses),
        "quality_summary": quality_summary,
    }


def prepare_or_verify_study(
    *,
    base_dir,
    eia_dir=None,
    noaa_dir=None,
    approval_path=None,
    verify_only=False,
    prepare_new_run=False,
    progress_callback=None,
    stage_runner=None,
):
    """Dispatch review_demo cleanly across cold, warm, verify-only, recovery, and invalid states."""
    _require_study_mode()
    if verify_only and prepare_new_run:
        raise PreparationError("invalid_options", "--verify-only cannot be combined with --prepare-new-run.")

    if verify_only:
        return verify_warm_preparation(
            base_dir=base_dir,
            eia_dir=eia_dir,
            noaa_dir=noaa_dir,
            approval_path=approval_path,
        )

    existing_tables = set(connection.introspection.table_names())
    _reject_development_runs(existing_tables)

    if PreparationState._meta.db_table not in existing_tables:
        if _any_domain_rows(existing_tables):
            raise PreparationError(
                "untracked_database",
                "Existing database tables contain rows without PreparationState tracking; "
                "refusing automatic migration or overwrite.",
            )
        return run_cold_preparation(
            base_dir=base_dir,
            eia_dir=eia_dir,
            noaa_dir=noaa_dir,
            approval_path=approval_path,
            mode="cold",
            progress_callback=progress_callback,
            stage_runner=stage_runner,
        )

    latest = PreparationState.objects.order_by("-sequence").first()
    if latest is None:
        if _any_domain_rows(existing_tables):
            raise PreparationError(
                "untracked_database",
                "Existing database tables contain rows without PreparationState tracking; "
                "refusing automatic recovery or overwrite.",
            )
        return run_cold_preparation(
            base_dir=base_dir,
            eia_dir=eia_dir,
            noaa_dir=noaa_dir,
            approval_path=approval_path,
            mode="cold",
            progress_callback=progress_callback,
            stage_runner=stage_runner,
        )

    if prepare_new_run:
        return run_cold_preparation(
            base_dir=base_dir,
            eia_dir=eia_dir,
            noaa_dir=noaa_dir,
            approval_path=approval_path,
            mode="recovery",
            progress_callback=progress_callback,
            stage_runner=stage_runner,
        )

    if latest.status == PreparationState.Status.IN_PROGRESS:
        raise PreparationError(
            "incomplete_preparation",
            f"Preparation sequence {latest.sequence} stopped incomplete at stage '{latest.stage}'. "
            "Inspect the retained database and run `python manage.py review_demo --prepare-new-run` "
            "to recover idempotently without deleting existing lineage.",
        )

    if latest.status == PreparationState.Status.FAILED:
        raise PreparationError(
            "failed_preparation",
            f"Preparation sequence {latest.sequence} failed at stage '{latest.stage}' "
            f"({latest.error_code}): {latest.error_message}. "
            "Inspect the error and run `python manage.py review_demo --prepare-new-run` to retry.",
        )

    return verify_warm_preparation(
        base_dir=base_dir,
        eia_dir=eia_dir,
        noaa_dir=noaa_dir,
        approval_path=approval_path,
    )
