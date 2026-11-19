"""Build the SWPP development INTERCHANGE package under ADR-0048."""

import json

from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import EIAInputError, INTERCHANGE_CONTRACT, build_slice


class Command(BaseCommand):
    help = "Build the SWPP bilateral interchange development week from a hash-matching EIA parent."

    def add_arguments(self, parser):
        parser.add_argument("--parent-csv", required=True)
        parser.add_argument("--retrieval-metadata", required=True)
        parser.add_argument("--expected-parent-sha256", required=True)
        parser.add_argument("--output-dir", required=True)

    def handle(self, *args, **options):
        try:
            summary = build_slice(
                options["parent_csv"], options["retrieval_metadata"], options["expected_parent_sha256"],
                options["output_dir"], contract=INTERCHANGE_CONTRACT,
            )
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
