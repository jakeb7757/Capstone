"""Verify and import an offline NOAA NCEI HTTP bundle without selecting weather (ADR-0063)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.noaa_http import import_noaa_http_bundle
from gridforecast.ingestion.noaa_psv import NOAAInputError


class Command(BaseCommand):
    help = "Verify and deterministically import an offline NOAA NCEI HTTP bundle."

    def add_arguments(self, parser):
        parser.add_argument("--bundle-dir", required=True, help="Path to the local NOAA HTTP bundle directory.")

    def handle(self, *args, **options):
        try:
            summary = import_noaa_http_bundle(
                options["bundle_dir"],
                base_dir=settings.BASE_DIR,
            )
        except NOAAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        except DatabaseError as error:
            raise CommandError("Target database unavailable. Verify settings and migrations.") from error

        self.stdout.write(json.dumps(summary, sort_keys=True))
