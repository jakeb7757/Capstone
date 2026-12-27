"""Build or verify Phase 4 single-fit models, seasonal-naive baseline, and model evaluation report."""

import hashlib
import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.availability import API_MODELING_REQUIRED_PARSERS
from gridforecast.ingestion.eia_api import parse_utc_hour_bound
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import AUTHORITIES
from gridforecast.modeling import (
    ModelingError,
    build_study_modeling,
    current_study_modeling_runs,
    render_model_evaluation_markdown,
)
from gridforecast.weather_proxies import API_PROXY_VERSION_PREFIX


class Command(BaseCommand):
    help = "Fit per-authority models, evaluate 168h seasonal-naive baseline, or verify reuse."

    def add_arguments(self, parser):
        parser.add_argument(
            "--authority",
            choices=("all", *AUTHORITIES),
            default="all",
            help="Target authority cohort (default: all).",
        )
        parser.add_argument(
            "--verify-only",
            action="store_true",
            help="Read-only strict verification against live inputs with zero writes.",
        )
        parser.add_argument(
            "--api-mode",
            action="store_true",
            help="Evaluate an API-ingested UTC window (ADR-0066) instead of frozen 2025.",
        )
        parser.add_argument("--start-utc", help="Target window start UTC (required with --api-mode).")
        parser.add_argument("--end-utc", help="Target window end exclusive UTC (required with --api-mode).")
        parser.add_argument("--fit-cutoff-utc", help="Fit cutoff UTC (required with --api-mode).")
        parser.add_argument("--validation-start-utc", help="Validation start UTC (required with --api-mode).")
        parser.add_argument("--holdout-start-utc", help="Holdout start UTC (required with --api-mode).")
        parser.add_argument(
            "--output-markdown",
            metavar="PATH",
            help="Optional path to write the rendered model evaluation Markdown report.",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Allow replacing an existing --output-markdown file with differing contents.",
        )

    def handle(self, *args, **options):
        authority = options["authority"]
        api_mode = options["api_mode"]
        api_flags = ("start_utc", "end_utc", "fit_cutoff_utc", "validation_start_utc", "holdout_start_utc")
        try:
            if api_mode:
                missing = [f"--{f.replace('_', '-')}" for f in api_flags if not options.get(f)]
                if missing:
                    raise CommandError(f"Required flags missing for --api-mode: {', '.join(missing)}.")
                kwargs = {
                    "target_start": parse_utc_hour_bound(options["start_utc"]),
                    "target_end": parse_utc_hour_bound(options["end_utc"]),
                    "fit_cutoff_utc": parse_utc_hour_bound(options["fit_cutoff_utc"]),
                    "validation_start": parse_utc_hour_bound(options["validation_start_utc"]),
                    "holdout_start": parse_utc_hour_bound(options["holdout_start_utc"]),
                    "enforce_full_year": False,
                    "proxy_version_prefix": API_PROXY_VERSION_PREFIX,
                    "required_parsers": API_MODELING_REQUIRED_PARSERS,
                }
            else:
                supplied = [f"--{f.replace('_', '-')}" for f in api_flags if options.get(f)]
                if supplied:
                    raise CommandError(f"Window/split flags require --api-mode: {', '.join(supplied)}.")
                kwargs = {}

            if options["verify_only"]:
                statuses = current_study_modeling_runs(
                    authorities=authority, verify_live_inputs=True, **kwargs,
                )
                failed = {code: status for code, (run, status) in statuses.items() if run is None}
                if failed:
                    details = ", ".join(f"{code}={status}" for code, status in sorted(failed.items()))
                    raise CommandError(f"Study modeling verification failed: {details}")
                output = {
                    "verified": True,
                    "authorities": list(statuses),
                    "runs": {
                        code: {
                            "run_id": run.pk,
                            "configuration_sha256": run.configuration_sha256,
                            "input_sha256": run.input_sha256,
                            "result_sha256": run.result_sha256,
                        }
                        for code, (run, _) in statuses.items()
                    },
                }
                runs_by_auth = {code: run for code, (run, _) in statuses.items()}
            else:
                output = build_study_modeling(authorities=authority, **kwargs)
                statuses = current_study_modeling_runs(
                    authorities=authority, verify_live_inputs=False, **kwargs,
                )
                runs_by_auth = {code: run for code, (run, _) in statuses.items() if run is not None}

            markdown_path = options.get("output_markdown")
            if markdown_path is not None:
                if not api_mode and set(runs_by_auth) != set(AUTHORITIES):
                    raise CommandError("Rendering full model evaluation Markdown requires all three authorities.")
                if not runs_by_auth:
                    raise CommandError("No verified ModelRuns available to render Markdown.")
                markdown_bytes = render_model_evaluation_markdown(runs_by_auth).encode("utf-8")
                destination = Path(markdown_path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    existing = destination.read_bytes()
                    if existing != markdown_bytes and not options["overwrite"]:
                        raise CommandError(
                            f"Refusing to overwrite differing Markdown file without --overwrite: {destination}"
                        )
                    if existing != markdown_bytes:
                        destination.write_bytes(markdown_bytes)
                else:
                    destination.write_bytes(markdown_bytes)
                output["markdown_path"] = str(destination.resolve())
                output["markdown_sha256"] = hashlib.sha256(markdown_bytes).hexdigest()
        except (ModelingError, EIAInputError) as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"Study modeling command failed: {error}") from error
        self.stdout.write(json.dumps(output, sort_keys=True))
