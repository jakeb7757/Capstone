"""Explicit development-week review, separate from import (ADR-0028)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.initial_selection import InitialSelectionError, apply_review, export_review


class Command(BaseCommand):
    help = "Export evidence or explicitly apply reviewed initial SWPP D/DF selections; no automatic approval."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--export", metavar="PATH")
        operation.add_argument("--apply", metavar="PATH")
        parser.add_argument("--reviewed-sha256")
        parser.add_argument("--reviewer")
        parser.add_argument("--reason")

    def handle(self, *args, **options):
        try:
            if options["export"]:
                if any(options[key] is not None for key in ("reviewed_sha256", "reviewer", "reason")):
                    raise InitialSelectionError("Reviewer/reason/digest options belong only to --apply.")
                result = export_review(options["export"])
            else:
                result = apply_review(options["apply"], reviewed_sha256=options["reviewed_sha256"],
                                      reviewer=options["reviewer"], reason=options["reason"])
        except (InitialSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Database operation failed; no partial selection batch was committed. No retry performed.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
