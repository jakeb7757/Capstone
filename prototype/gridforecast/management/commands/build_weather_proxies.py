"""Build/reuse the reviewed development-week weather graph (ADR-0036)."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.weather_proxies import WeatherProxyError, build_weather_proxies


class Command(BaseCommand):
    help = "Build or verify exact reuse of reviewed SWPP hourly weather proxies; no import or approval."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", help="Explicit complete development package; defaults to the committed package.")

    def handle(self, *args, **options):
        try:
            result = build_weather_proxies(directory=options["package_dir"])
        except WeatherProxyError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except DatabaseError as error:
            raise CommandError("Database derivation failed; no partial new graph committed and no repair/retry performed.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
