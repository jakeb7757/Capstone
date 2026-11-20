"""Inspect or apply compact frozen-snapshot selection approvals across study cohorts (ADR-0055)."""

import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import STUDY_DIRECTORY
from gridforecast.study_demand_selection import (
    COHORT_ORDER, StudyDemandSelectionError, apply_study_selection_approval, export_study_selection_summary,
    inspect_study_selection,
)


class Command(BaseCommand):
    help = "Inspect annual EIA selection digests or apply a compact frozen-snapshot approval manifest."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--inspect", action="store_true")
        operation.add_argument("--export-summary", metavar="PATH")
        operation.add_argument("--apply-approval", metavar="PATH")
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))
        parser.add_argument("--cohort", default="all", choices=("all", *COHORT_ORDER))

    def handle(self, *args, **options):
        cohorts = COHORT_ORDER if options["cohort"] == "all" else (options["cohort"],)
        common = {"directory": options["package_dir"], "base_dir": settings.BASE_DIR}
        try:
            if options["inspect"]:
                result = inspect_study_selection(cohorts=cohorts, **common)
            elif options["export_summary"] is not None:
                result = export_study_selection_summary(options["export_summary"], cohorts=cohorts, **common)
            else:
                cohort_arg = None if options["cohort"] == "all" else cohorts
                result = apply_study_selection_approval(options["apply_approval"], cohorts=cohort_arg, **common)
        except EIAInputError as error:
            location = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{location}") from error
        except (StudyDemandSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Study database operation failed. Check the study settings and migrations.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
