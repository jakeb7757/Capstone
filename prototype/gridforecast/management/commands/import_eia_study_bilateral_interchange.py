"""Load full-study EIA bilateral interchange across declared counterparties (ADR-0055)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import STUDY_DIRECTORY
from gridforecast.ingestion.eia_study_demand import import_study_bilateral_interchange


class Command(BaseCommand):
    help = "Import or verify reuse of full-study EIA bilateral interchange."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))

    def handle(self, *args, **options):
        try:
            result = import_study_bilateral_interchange(options["package_dir"], base_dir=settings.BASE_DIR)
        except EIAInputError as error:
            location = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{location}") from error
        except DatabaseError as error:
            raise CommandError("Study database unavailable. Verify the study settings and migrations.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
