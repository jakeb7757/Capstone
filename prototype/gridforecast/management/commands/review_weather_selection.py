"""Export or explicitly apply the bounded weather review (ADR-0035)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.weather_selection import WeatherSelectionError, apply_review, export_review


class Command(BaseCommand):
    help = "Export weather evidence or explicitly apply a digest-bound reviewed batch; never auto-approve."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--export", metavar="PATH")
        operation.add_argument("--apply", metavar="PATH")
        parser.add_argument("--reviewed-sha256")
        parser.add_argument("--reviewer")
        parser.add_argument("--reason")
        parser.add_argument("--package-dir", help="Explicit verified development package; defaults to the committed package.")

    def handle(self, *args, **options):
        try:
            if options["export"]:
                if any(options[k] is not None for k in ("reviewed_sha256", "reviewer", "reason")):
                    raise WeatherSelectionError("Reviewer/reason/digest options belong only to --apply.")
                result = export_review(options["export"], directory=options["package_dir"])
            else:
                result = apply_review(options["apply"], reviewed_sha256=options["reviewed_sha256"],
                    reviewer=options["reviewer"], reason=options["reason"], directory=options["package_dir"])
        except (WeatherSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Database review failed; no partial batch committed and no repair/retry performed.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
