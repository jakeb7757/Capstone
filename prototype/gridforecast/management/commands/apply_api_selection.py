"""Verify and atomically apply an explicit API selection approval manifest (ADR-0066)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.api_selection import APISelectionError, apply_api_selection_approval


class Command(BaseCommand):
    help = "Apply a reviewed SHA-256 API selection approval manifest atomically with replay idempotency."

    def add_arguments(self, parser):
        parser.add_argument("--apply-approval", required=True, metavar="PATH", help="Reviewed JSON manifest path.")
        parser.add_argument("--reviewer", required=True, help="Reviewer name (1-120 nonblank chars).")
        parser.add_argument("--reason", required=True, help="Nonblank approval reason.")

    def handle(self, *args, **options):
        try:
            result = apply_api_selection_approval(
                options["apply_approval"],
                reviewer=options["reviewer"],
                reason=options["reason"],
            )
        except APISelectionError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"API selection apply failed: {error}") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
