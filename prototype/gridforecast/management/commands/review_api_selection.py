"""Export a deterministic SHA-256 selection review manifest for API-ingested data (ADR-0066)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.api_selection import APISelectionError, export_api_selection_manifest


class Command(BaseCommand):
    help = "Inspect API-ingested EIA and NOAA records and write a SHA-256 selection approval manifest."

    def add_arguments(self, parser):
        parser.add_argument("--start-utc", required=True, help="Window start UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--end-utc", required=True, help="Window end exclusive UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--output", required=True, metavar="PATH", help="Output JSON approval manifest path.")
        parser.add_argument(
            "--authorities",
            default="SWPP,MISO,ERCO",
            help="Comma-separated authority codes (default: SWPP,MISO,ERCO).",
        )
        parser.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing manifest file.")

    def handle(self, *args, **options):
        try:
            result = export_api_selection_manifest(
                options["output"],
                start_utc=options["start_utc"],
                end_utc=options["end_utc"],
                authorities=options["authorities"],
                overwrite=options["overwrite"],
            )
        except APISelectionError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"API selection review failed: {error}") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
