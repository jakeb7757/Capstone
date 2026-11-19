"""Load reported total interchange from the development package (ADR-0045)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import DEFAULT_DIRECTORY, EIAInputError
from gridforecast.ingestion.eia_import import import_total_interchange_slice


class Command(BaseCommand):
    help = "Import or verify reported total interchange for the SWPP development week."

    def add_arguments(self, parser):
        directory = settings.BASE_DIR / DEFAULT_DIRECTORY
        parser.add_argument("--source", default=str(directory / "balance.csv.gz"))
        parser.add_argument("--manifest", default=str(directory / "records.json"))
        parser.add_argument("--retrieval", default=str(directory / "retrieval.json"))

    def handle(self, *args, **options):
        try:
            summary = import_total_interchange_slice(
                options["source"], options["manifest"], options["retrieval"], base_dir=settings.BASE_DIR,
            )
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
