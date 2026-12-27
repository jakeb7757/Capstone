"""Prepare or verify persisted full-study or API-window three-authority reliability results."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_api import parse_utc_hour_bound
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.study_reliability import (
    API_RELIABILITY_REQUIRED_PARSERS,
    AnalysisError,
    build_study_reliability,
    current_study_reliability_runs,
)
from gridforecast.weather_proxies import API_PROXY_VERSION_PREFIX


class Command(BaseCommand):
    help = "Prepare or verify exact reuse of persisted three-authority reliability results."

    def add_arguments(self, parser):
        parser.add_argument(
            "--authority",
            choices=("all", "SWPP", "MISO", "ERCO"),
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
            help="Analyze an API-ingested UTC window (ADR-0066) instead of frozen 2025.",
        )
        parser.add_argument("--start-utc", help="Target window start UTC (required with --api-mode).")
        parser.add_argument("--end-utc", help="Target window end exclusive UTC (required with --api-mode).")

    def handle(self, *args, **options):
        authority = options["authority"]
        api_mode = options["api_mode"]
        kwargs = {}
        try:
            if api_mode:
                if not options.get("start_utc") or not options.get("end_utc"):
                    raise CommandError("--start-utc and --end-utc are required when --api-mode is set.")
                kwargs = {
                    "target_start": parse_utc_hour_bound(options["start_utc"]),
                    "target_end": parse_utc_hour_bound(options["end_utc"]),
                    "enforce_full_year": False,
                    "proxy_version_prefix": API_PROXY_VERSION_PREFIX,
                    "required_parsers": API_RELIABILITY_REQUIRED_PARSERS,
                }
            else:
                if options.get("start_utc") or options.get("end_utc"):
                    raise CommandError("--start-utc and --end-utc require --api-mode.")
                kwargs = {}

            if options["verify_only"]:
                statuses = current_study_reliability_runs(
                    authorities=authority, verify_live_inputs=True, **kwargs,
                )
                failed = {code: status for code, (run, status) in statuses.items() if run is None}
                if failed:
                    details = ", ".join(f"{code}={status}" for code, status in sorted(failed.items()))
                    raise CommandError(f"Study reliability verification failed: {details}")
                payload = {
                    "verified": True,
                    "authorities": list(statuses),
                    "runs": {
                        code: {
                            "run_id": run.pk,
                            "configuration_sha256": run.configuration_sha256,
                            "input_sha256": run.input_sha256,
                            "result_sha256": run.result_sha256,
                            "summary": run.results["summary"],
                        }
                        for code, (run, _) in statuses.items()
                    },
                }
            else:
                payload = build_study_reliability(authorities=authority, **kwargs)
        except (AnalysisError, EIAInputError) as error:
            raise CommandError(f"{error.code}: {error}") from error
        except DatabaseError as error:
            raise CommandError(
                "Study reliability database preparation failed; no partial run committed."
            ) from error
        self.stdout.write(json.dumps(payload, sort_keys=True))
