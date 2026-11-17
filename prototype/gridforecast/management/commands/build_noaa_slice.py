"""Construct the complete NOAA development package offline."""

import json
from django.core.management.base import BaseCommand, CommandError
from gridforecast.ingestion.noaa_psv import NOAAInputError, build_slice


class Command(BaseCommand):
    help = "Build the NOAA development package from six saved, hash-verified original responses."

    def add_arguments(self, parser):
        parser.add_argument("--inputs-dir", required=True)
        parser.add_argument("--expected-sources", required=True)
        parser.add_argument("--output-dir", required=True)

    def handle(self, *args, **options):
        try:
            summary = build_slice(options["inputs_dir"], options["expected_sources"], options["output_dir"])
        except (NOAAInputError, OSError) as error:
            code = error.code if isinstance(error, NOAAInputError) else "input_unavailable"
            raise CommandError(f"{code}: source package was not built; inspect inputs/output.") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
