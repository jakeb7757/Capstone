"""Build the frozen electricity study inputs offline (ADR-0050)."""

import json

from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import build_eia_study


class Command(BaseCommand):
    help = "Build the frozen 2025 EIA extracts from the seven saved source parents and acquisition sidecars."

    def add_arguments(self, parser):
        parser.add_argument("--source-dir", required=True)
        parser.add_argument("--output-dir", required=True)

    def handle(self, *args, **options):
        try:
            result = build_eia_study(options["source_dir"], options["output_dir"])
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
