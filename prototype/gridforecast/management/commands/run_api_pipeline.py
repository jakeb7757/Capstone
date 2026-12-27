"""Offline end-to-end orchestrator for API-ingested EIA and NOAA bundles (ADR-0066)."""

from datetime import timedelta
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.api_selection import (
    APISelectionError,
    apply_api_selection_approval,
    export_api_selection_manifest,
    parse_window_bounds,
)
from gridforecast.availability import API_MODELING_REQUIRED_PARSERS
from gridforecast.ingestion.eia_api import EIAInputError, import_eia_api_bundle
from gridforecast.ingestion.eia_study import AUTHORITIES
from gridforecast.ingestion.noaa_http import NOAAInputError, import_noaa_http_bundle
from gridforecast.modeling import (
    ModelingError,
    build_study_modeling,
    current_study_modeling_runs,
    render_model_evaluation_markdown,
)
from gridforecast.models import PreparationState
from gridforecast.study_reliability import (
    API_RELIABILITY_REQUIRED_PARSERS,
    AnalysisError,
    build_study_reliability,
)
from gridforecast.weather_proxies import (
    API_PROXY_VERSION_PREFIX,
    WeatherProxyError,
    build_api_weather_proxies,
)


def _iso_z(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_authorities(raw):
    items = tuple(part.strip() for part in str(raw or "").split(",") if part.strip())
    if not items or any(code not in AUTHORITIES for code in items):
        raise CommandError(f"Invalid --authorities {raw!r}; choose from {AUTHORITIES}.")
    return tuple(code for code in AUTHORITIES if code in set(items))


class Command(BaseCommand):
    help = "Run the offline ADR-0066 downstream pipeline for API-ingested EIA and NOAA bundles."

    def add_arguments(self, parser):
        parser.add_argument("--eia-bundle", metavar="DIR", help="Optional offline EIA API v2 bundle directory to import.")
        parser.add_argument("--noaa-bundle", metavar="DIR", help="Optional offline NOAA HTTP bundle directory to import.")
        parser.add_argument("--start-utc", required=True, help="Analysis target window start UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--end-utc", required=True, help="Analysis target window end exclusive UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument(
            "--warmup-start-utc",
            help="Optional selection/proxy start UTC (defaults to start_utc - 191h unless --skip-modeling).",
        )
        parser.add_argument("--authorities", default="SWPP,MISO,ERCO", help="Comma-separated authority codes.")
        parser.add_argument("--review-output", metavar="PATH", help="Path to write selection review manifest.")
        parser.add_argument("--apply-approval", metavar="PATH", help="Reviewed approval manifest to apply.")
        parser.add_argument("--reviewer", help="Reviewer name (required with --apply-approval).")
        parser.add_argument("--reason", help="Approval reason (required with --apply-approval).")
        parser.add_argument("--overwrite", action="store_true", help="Allow overwriting --review-output or --output-markdown.")
        parser.add_argument("--skip-modeling", action="store_true", help="Skip Phase 4 modeling stage.")
        parser.add_argument("--fit-cutoff-utc", help="Fit cutoff UTC (required unless --skip-modeling).")
        parser.add_argument("--validation-start-utc", help="Validation partition start UTC (required unless --skip-modeling).")
        parser.add_argument("--holdout-start-utc", help="Holdout partition start UTC (required unless --skip-modeling).")
        parser.add_argument("--output-markdown", metavar="PATH", help="Optional model evaluation Markdown report output.")

    def handle(self, *args, **options):
        if PreparationState.objects.exists():
            raise CommandError(
                "prepared_study_database: Refusing run_api_pipeline against a prepared review_demo study database; "
                "use --settings=config.api_settings (db.api.sqlite3)."
            )

        try:
            start_dt, end_dt = parse_window_bounds(options["start_utc"], options["end_utc"])
            if options.get("warmup_start_utc"):
                warmup_dt, _ = parse_window_bounds(options["warmup_start_utc"], options["end_utc"])
            elif options["skip_modeling"]:
                warmup_dt = start_dt
            else:
                warmup_dt = start_dt - timedelta(hours=191)
            if warmup_dt > start_dt:
                raise CommandError("invalid_window: --warmup-start-utc cannot follow --start-utc.")

            authorities = _parse_authorities(options["authorities"])
            report = {
                "window": {"start_utc": _iso_z(start_dt), "end_utc": _iso_z(end_dt)},
                "warmup_start_utc": _iso_z(warmup_dt),
                "authorities": list(authorities),
                "stages": {},
            }

            if not options["skip_modeling"]:
                for flag in ("fit_cutoff_utc", "validation_start_utc", "holdout_start_utc"):
                    if not options.get(flag):
                        raise CommandError(f"--{flag.replace('_', '-')} is required unless --skip-modeling is set.")
                fit_cutoff_dt, _ = parse_window_bounds(options["fit_cutoff_utc"], options["end_utc"])
                val_start_dt, hold_start_dt = parse_window_bounds(
                    options["validation_start_utc"], options["holdout_start_utc"],
                )

            if options.get("eia_bundle"):
                report["stages"]["import_eia_api"] = import_eia_api_bundle(
                    options["eia_bundle"], base_dir=settings.BASE_DIR,
                )
            if options.get("noaa_bundle"):
                report["stages"]["import_noaa_api"] = import_noaa_http_bundle(
                    options["noaa_bundle"], base_dir=settings.BASE_DIR,
                )

            if not options.get("apply_approval"):
                review_path = options.get("review_output")
                if not review_path:
                    raise CommandError(
                        "Supply --review-output PATH to generate a manifest for review, "
                        "or --apply-approval PATH with --reviewer and --reason to proceed."
                    )
                review_result = export_api_selection_manifest(
                    review_path,
                    start_utc=_iso_z(warmup_dt),
                    end_utc=_iso_z(end_dt),
                    authorities=authorities,
                    overwrite=options["overwrite"],
                )
                report["status"] = "awaiting_selection_approval"
                report["stages"]["review_api_selection"] = {
                    "path": review_result["path"],
                    "sha256": review_result["sha256"],
                    "eia_counts": review_result["manifest"]["eia"]["counts"],
                    "noaa_counts": review_result["manifest"]["noaa"]["counts"],
                }
                report["next_step"] = (
                    f"Inspect {review_result['path']} (SHA-256: {review_result['sha256']}), then rerun with "
                    f"--apply-approval {review_result['path']} --reviewer <NAME> --reason <REASON>."
                )
                self.stdout.write(json.dumps(report, sort_keys=True))
                return

            if not options.get("reviewer") or not options.get("reason"):
                raise CommandError("--reviewer and --reason are required when --apply-approval is supplied.")

            report["stages"]["apply_api_selection"] = apply_api_selection_approval(
                options["apply_approval"],
                reviewer=options["reviewer"],
                reason=options["reason"],
            )
            report["stages"]["build_api_weather_proxies"] = build_api_weather_proxies(
                start_utc=_iso_z(warmup_dt),
                end_utc=_iso_z(end_dt),
                authorities=authorities,
            )
            report["stages"]["analyze_study_reliability"] = build_study_reliability(
                authorities=authorities,
                target_start=start_dt,
                target_end=end_dt,
                enforce_full_year=False,
                verify_study_runs=True,
                proxy_version_prefix=API_PROXY_VERSION_PREFIX,
                required_parsers=API_RELIABILITY_REQUIRED_PARSERS,
            )
            if not options["skip_modeling"]:
                report["stages"]["run_study_modeling"] = build_study_modeling(
                    authorities=authorities,
                    target_start=start_dt,
                    target_end=end_dt,
                    fit_cutoff_utc=fit_cutoff_dt,
                    validation_start=val_start_dt,
                    holdout_start=hold_start_dt,
                    enforce_full_year=False,
                    verify_study_runs=True,
                    proxy_version_prefix=API_PROXY_VERSION_PREFIX,
                    required_parsers=API_MODELING_REQUIRED_PARSERS,
                )
                if options.get("output_markdown"):
                    statuses = current_study_modeling_runs(
                        authorities=authorities,
                        target_start=start_dt,
                        target_end=end_dt,
                        fit_cutoff_utc=fit_cutoff_dt,
                        validation_start=val_start_dt,
                        holdout_start=hold_start_dt,
                        enforce_full_year=False,
                        verify_live_inputs=False,
                        verify_study_runs=True,
                        proxy_version_prefix=API_PROXY_VERSION_PREFIX,
                        required_parsers=API_MODELING_REQUIRED_PARSERS,
                    )
                    runs_by_auth = {code: run for code, (run, _) in statuses.items() if run is not None}
                    md_bytes = render_model_evaluation_markdown(runs_by_auth).encode("utf-8")
                    dest = Path(options["output_markdown"])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists() and dest.read_bytes() != md_bytes and not options["overwrite"]:
                        raise CommandError(f"Refusing to overwrite differing Markdown file without --overwrite: {dest}")
                    dest.write_bytes(md_bytes)
                    report["markdown_path"] = str(dest.resolve())
                    report["markdown_sha256"] = hashlib.sha256(md_bytes).hexdigest()
            report["status"] = "completed"
        except (EIAInputError, NOAAInputError, APISelectionError, WeatherProxyError, AnalysisError, ModelingError) as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"API pipeline failed: {error}") from error

        self.stdout.write(json.dumps(report, sort_keys=True))
