"""Check the frozen electricity study inputs offline (ADR-0050)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import STUDY_DIRECTORY, verify_eia_study


class Command(BaseCommand):
    help = "Verify the frozen 2025 EIA extract hashes, locators, scope, and row counts without original parents."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=settings.BASE_DIR / STUDY_DIRECTORY)

    def handle(self, *args, **options):
        try:
            result = verify_eia_study(options["package_dir"])
        except EIAInputError as error:
            raise CommandError(f"{error.code}: {error}; locator={error.locator}") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
