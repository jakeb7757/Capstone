"""Export or apply the full-study EIA aggregate generation review (ADR-0053)."""

import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.eia_study import STUDY_DIRECTORY
from gridforecast.study_demand_selection import StudyDemandSelectionError, apply_generation_review, export_generation_review


class Command(BaseCommand):
    help = "Export annual EIA aggregate generation evidence or apply explicitly reviewed selections."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--export", metavar="PATH")
        operation.add_argument("--apply", metavar="PATH")
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))
        parser.add_argument("--reviewed-sha256")
        parser.add_argument("--reviewer")
        parser.add_argument("--reason")

    def handle(self, *args, **options):
        common = {"directory": options["package_dir"], "base_dir": settings.BASE_DIR}
        approval = {key: options[key] for key in ("reviewed_sha256", "reviewer", "reason")}
        try:
            if options["export"] is not None:
                if any(value is not None for value in approval.values()):
                    raise StudyDemandSelectionError("Reviewer, reason, and digest options belong only to --apply.")
                result = export_generation_review(options["export"], **common)
            else:
                result = apply_generation_review(options["apply"], **common, **approval)
        except EIAInputError as error:
            location = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{location}") from error
        except (StudyDemandSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Study database operation failed. Check the study settings and migrations.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
