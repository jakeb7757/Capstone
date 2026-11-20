"""Verify the frozen full-study NOAA package offline (ADR-0056)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.ingestion.noaa_study import STUDY_DIRECTORY, verify_noaa_study


class Command(BaseCommand):
    help = "Verify frozen 2024-2025 NOAA extract hashes, HOMR mappings, locators, and row counts offline."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))

    def handle(self, *args, **options):
        try:
            summary = verify_noaa_study(options["package_dir"])
        except NOAAInputError as error:
            locator = f"; locator={error.locator}" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
