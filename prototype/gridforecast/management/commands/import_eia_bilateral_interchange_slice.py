"""Load reported SWPP bilateral interchange under ADR-0048."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import EIAInputError, INTERCHANGE_CONTRACT, INTERCHANGE_DIRECTORY
from gridforecast.ingestion.eia_import import import_bilateral_interchange_slice


class Command(BaseCommand):
    help = "Import or verify reported bilateral interchange for the SWPP development week."

    def add_arguments(self, parser):
        directory = settings.BASE_DIR / INTERCHANGE_DIRECTORY
        parser.add_argument("--source", default=str(directory / INTERCHANGE_CONTRACT.extract_name))
        parser.add_argument("--manifest", default=str(directory / "records.json"))
        parser.add_argument("--retrieval", default=str(directory / "retrieval.json"))

    def handle(self, *args, **options):
        try:
            summary = import_bilateral_interchange_slice(
                options["source"], options["manifest"], options["retrieval"], base_dir=settings.BASE_DIR,
            )
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
