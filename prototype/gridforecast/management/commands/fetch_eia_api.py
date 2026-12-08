"""Fetch paginated EIA Open Data API v2 responses into a local cache bundle (ADR-0063)."""

from datetime import UTC, datetime
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_api import (
    DEFAULT_CACHE_ROOT,
    VALID_AUTHORITIES,
    fetch_eia_api_bundle,
)
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.http_client import redact_text


def _split_csv(value):
    return [part.strip() for part in value.split(",") if part.strip()]


class Command(BaseCommand):
    help = "Fetch authenticated EIA API v2 data for a UTC window into an offline bundle."

    def add_arguments(self, parser):
        parser.add_argument("--start-utc", required=True, help="Inclusive UTC start hour (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--end-utc", required=True, help="Exclusive UTC end hour (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument(
            "--authorities",
            default=",".join(VALID_AUTHORITIES),
            help="Comma-separated authorities (default: SWPP,MISO,ERCO).",
        )
        parser.add_argument(
            "--families",
            default="all",
            help="Comma-separated families (region,fuel,interchange) or 'all' (default: all).",
        )
        parser.add_argument(
            "--output-dir",
            default="",
            help="Target bundle directory (must not exist; defaults under data/api_cache/).",
        )

    def handle(self, *args, **options):
        output_dir = options["output_dir"].strip()
        if not output_dir:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            output_dir = str(settings.BASE_DIR / DEFAULT_CACHE_ROOT / f"eia-{stamp}")

        secret = os.environ.get("EIA_API_KEY", "").strip()
        secret_values = (secret,) if secret else ()
        try:
            summary = fetch_eia_api_bundle(
                start_utc=options["start_utc"],
                end_utc=options["end_utc"],
                authorities=_split_csv(options["authorities"]),
                families=_split_csv(options["families"]),
                output_dir=output_dir,
            )
        except EIAInputError as error:
            detail = redact_text(str(error), secret_values=secret_values)
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {detail}{locator}") from error

        self.stdout.write(json.dumps(summary, sort_keys=True))
