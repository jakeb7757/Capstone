"""Load full-study demand and archived forecast evidence (ADR-0051)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import STUDY_DIRECTORY
from gridforecast.ingestion.eia_study_demand import import_study_demand


class Command(BaseCommand):
    help = "Import or verify reuse of full-study EIA demand and archived forecast evidence."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))

    def handle(self, *args, **options):
        try:
            summary = import_study_demand(options["package_dir"], base_dir=settings.BASE_DIR)
        except EIAInputError as error:
            message = f"{error.code}: {error}"
            if error.locator:
                message += f" (source {error.locator})"
            raise CommandError(message) from error
        except DatabaseError as error:
            raise CommandError("Study database unavailable. Verify the study settings and migrations.") from error
        self.stdout.write(json.dumps(summary, sort_keys=True))
