"""Fetch official NOAA NCEI GHCNh v1.1 PSV and HOMR responses into a local cache bundle (ADR-0063)."""

from datetime import UTC, datetime
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from gridforecast.ingestion.eia_api import DEFAULT_CACHE_ROOT
from gridforecast.ingestion.noaa_http import fetch_noaa_http_bundle
from gridforecast.ingestion.noaa_psv import NOAAInputError


def _split_csv(value):
    return [part.strip() for part in value.split(",") if part.strip()]


class Command(BaseCommand):
    help = "Fetch official NOAA NCEI GHCNh PSV and HOMR inputs for a UTC window into an offline bundle."

    def add_arguments(self, parser):
        parser.add_argument("--start-utc", required=True, help="Inclusive UTC start hour (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--end-utc", required=True, help="Exclusive UTC end hour (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument(
            "--stations",
            default="",
            help="Optional comma-separated ICAO codes from the 13 approved study stations.",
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
            output_dir = str(settings.BASE_DIR / DEFAULT_CACHE_ROOT / f"noaa-{stamp}")

        stations_raw = options["stations"].strip()
        stations = _split_csv(stations_raw) if stations_raw else None
        try:
            summary = fetch_noaa_http_bundle(
                start_utc=options["start_utc"],
                end_utc=options["end_utc"],
                stations=stations,
                output_dir=output_dir,
            )
        except NOAAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error

        self.stdout.write(json.dumps(summary, sort_keys=True))
