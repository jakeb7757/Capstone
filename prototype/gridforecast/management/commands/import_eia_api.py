"""Verify and import an offline EIA API v2 bundle without selecting candidates (ADR-0063)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_api import import_eia_api_bundle
from gridforecast.ingestion.eia_csv import EIAInputError


def _split_csv(value):
    return [part.strip() for part in value.split(",") if part.strip()]


class Command(BaseCommand):
    help = "Verify and deterministically import an offline EIA API v2 bundle."

    def add_arguments(self, parser):
        parser.add_argument("--bundle-dir", required=True, help="Path to the local EIA API v2 bundle directory.")
        parser.add_argument(
            "--families",
            default="",
            help="Optional comma-separated families (region,fuel,interchange) or 'all'.",
        )

    def handle(self, *args, **options):
        families_raw = options["families"].strip()
        families = _split_csv(families_raw) if families_raw else None
        try:
            summary = import_eia_api_bundle(
                options["bundle_dir"],
                base_dir=settings.BASE_DIR,
                families=families,
            )
        except EIAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        except DatabaseError as error:
            raise CommandError("Target database unavailable. Verify settings and migrations.") from error

        self.stdout.write(json.dumps(summary, sort_keys=True))
