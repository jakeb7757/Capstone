"""Load full-study 13-station NOAA temperature candidates without selecting weather (ADR-0056)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.ingestion.noaa_study import STUDY_DIRECTORY
from gridforecast.ingestion.noaa_study_import import import_noaa_study


class Command(BaseCommand):
    help = "Import or verify reuse of the full-study 2024-2025 13-station NOAA cohort."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))

    def handle(self, *args, **options):
        try:
            summary = import_noaa_study(options["package_dir"], base_dir=settings.BASE_DIR)
        except NOAAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        except DatabaseError as error:
            raise CommandError("Study database unavailable. Verify --settings=config.study_settings and migrations.") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
