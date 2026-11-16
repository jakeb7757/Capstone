"""Build the named development extract from a saved official parent (ADR-0026)."""

import json

from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import EIAInputError, build_slice


class Command(BaseCommand):
    help = "Build the SWPP development week offline from a hash-matching saved EIA parent."

    def add_arguments(self, parser):
        parser.add_argument("--parent-csv", required=True)
        parser.add_argument("--retrieval-metadata", required=True)
        parser.add_argument("--expected-parent-sha256", required=True)
        parser.add_argument("--output-dir", required=True)

    def handle(self, *args, **options):
        try:
            summary = build_slice(options["parent_csv"], options["retrieval_metadata"],
                                  options["expected_parent_sha256"], options["output_dir"])
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
