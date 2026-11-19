"""Explicit review of reported fuel generation for the SWPP development week (ADR-0043)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.initial_selection import FUEL_SCHEMA, InitialSelectionError, apply_review, export_review


class Command(BaseCommand):
    help = "Export evidence or explicitly apply reviewed SWPP fuel generation selections."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group(required=True)
        operation.add_argument("--export", metavar="PATH")
        operation.add_argument("--apply", metavar="PATH")
        parser.add_argument("--reviewed-sha256")
        parser.add_argument("--reviewer")
        parser.add_argument("--reason")

    def handle(self, *args, **options):
        review = {key: options[key] for key in ("reviewed_sha256", "reviewer", "reason")}
        try:
            if options["export"]:
                if any(value is not None for value in review.values()):
                    raise InitialSelectionError("Reviewer/reason/digest options belong only to --apply.")
                result = export_review(options["export"], schema=FUEL_SCHEMA)
            else:
                result = apply_review(options["apply"], schema=FUEL_SCHEMA, **review)
        except (InitialSelectionError, ValidationError) as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Database operation failed; no partial selection batch was committed.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
