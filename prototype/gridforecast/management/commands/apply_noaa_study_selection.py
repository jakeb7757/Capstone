"""Inspect or apply compact frozen-snapshot NOAA study weather selections (ADR-0056)."""

import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.ingestion.noaa_study import STUDY_DIRECTORY
from gridforecast.weather_selection import (
    WeatherSelectionError, apply_noaa_study_selection_approval, export_noaa_study_selection_summary,
    inspect_noaa_study_selection,
)


class Command(BaseCommand):
    help = "Inspect annual 13-station NOAA selection digests or apply the compact approval entry."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--inspect", action="store_true")
        operation.add_argument("--export-summary", metavar="PATH")
        operation.add_argument("--apply-approval", metavar="PATH")
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))

    def handle(self, *args, **options):
        common = {"directory": options["package_dir"], "base_dir": settings.BASE_DIR}
        try:
            if options["inspect"]:
                result = inspect_noaa_study_selection(**common)
            elif options["export_summary"] is not None:
                result = export_noaa_study_selection_summary(options["export_summary"], **common)
            else:
                result = apply_noaa_study_selection_approval(options["apply_approval"], **common)
        except NOAAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        except (WeatherSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Study database operation failed. Check the study settings and migrations.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
