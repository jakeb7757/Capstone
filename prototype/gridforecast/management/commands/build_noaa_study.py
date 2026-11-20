"""Build the frozen full-study NOAA GHCNh + HOMR package offline (ADR-0056)."""

import json

from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.ingestion.noaa_study import build_noaa_study


class Command(BaseCommand):
    help = "Build the frozen 13-station 2024-2025 NOAA study package from verified saved sources."

    def add_arguments(self, parser):
        parser.add_argument("--psv-dir", required=True)
        parser.add_argument("--homr-dir", action="append", required=True)
        parser.add_argument("--output-dir", required=True)

    def handle(self, *args, **options):
        try:
            summary = build_noaa_study(options["psv_dir"], options["homr_dir"], options["output_dir"])
        except (NOAAInputError, OSError) as error:
            code = error.code if isinstance(error, NOAAInputError) else "input_unavailable"
            locator = f"; locator={error.locator}" if isinstance(error, NOAAInputError) and error.locator else ""
            raise CommandError(f"{code}: {error}{locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
