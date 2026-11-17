"""Import every declared station; incomplete packages exit nonzero."""

import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from gridforecast.ingestion.noaa_import import import_slice
from gridforecast.ingestion.noaa_psv import DEFAULT_DIRECTORY, NOAAInputError


class Command(BaseCommand):
    help = "Import/reuse raw NOAA candidates; successful import does not select usable weather."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / DEFAULT_DIRECTORY))

    def handle(self, *args, **options):
        try:
            summary = import_slice(options["package_dir"], base_dir=settings.BASE_DIR)
        except NOAAInputError as error:
            self.stdout.write(json.dumps({"complete": False, "failed_station": error.failed_station,
                                          "stations": error.completed, "error_code": error.code}, sort_keys=True))
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
