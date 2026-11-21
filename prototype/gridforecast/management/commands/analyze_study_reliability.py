"""Prepare or verify persisted full-study 2025 three-authority reliability results."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.reliability import AnalysisError
from gridforecast.study_reliability import build_study_reliability, current_study_reliability_runs


class Command(BaseCommand):
    help = "Prepare or verify exact reuse of full-study 2025 three-authority reliability results."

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

    def handle(self, *args, **options):
        authority = options["authority"]
        try:
            if options["verify_only"]:
                statuses = current_study_reliability_runs(authorities=authority, verify_live_inputs=True)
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
                payload = build_study_reliability(authorities=authority)
        except AnalysisError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except DatabaseError as error:
            raise CommandError(
                "Study reliability database preparation failed; no partial run committed."
            ) from error
        self.stdout.write(json.dumps(payload, sort_keys=True))
