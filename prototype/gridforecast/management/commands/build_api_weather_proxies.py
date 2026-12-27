"""Build or verify window-parameterized weather proxies from reviewed API NOAA data (ADR-0066)."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.weather_proxies import WeatherProxyError, build_api_weather_proxies


class Command(BaseCommand):
    help = "Build or reuse equal-weight primary-station weather proxies for an API-ingested UTC window."

    def add_arguments(self, parser):
        parser.add_argument("--start-utc", required=True, help="Window start UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument("--end-utc", required=True, help="Window end exclusive UTC (YYYY-MM-DDTHH:00:00Z).")
        parser.add_argument(
            "--authorities",
            default="all",
            help="Comma-separated authority codes or 'all' (default: all).",
        )

    def handle(self, *args, **options):
        try:
            result = build_api_weather_proxies(
                start_utc=options["start_utc"],
                end_utc=options["end_utc"],
                authorities=options["authorities"],
            )
        except WeatherProxyError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError) as error:
            raise CommandError(f"API weather proxy build failed: {error}") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
