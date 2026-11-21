"""Build or verify exact reuse of 3-authority full-study weather proxy graphs (ADR-0056)."""

import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.ingestion.noaa_psv import NOAAInputError
from gridforecast.ingestion.noaa_study import STUDY_DIRECTORY
from gridforecast.weather_proxies import WeatherProxyError, build_study_weather_proxies


class Command(BaseCommand):
    help = "Build or verify reuse of reviewed 3-authority study weather proxies (SWPP, MISO, ERCO)."

    def add_arguments(self, parser):
        parser.add_argument("--package-dir", default=str(settings.BASE_DIR / STUDY_DIRECTORY))
        parser.add_argument("--authority", default="all", choices=("all", "SWPP", "MISO", "ERCO"))

    def handle(self, *args, **options):
        authorities = "all" if options["authority"] == "all" else (options["authority"],)
        try:
            result = build_study_weather_proxies(
                authorities=authorities,
                directory=options["package_dir"],
                base_dir=settings.BASE_DIR,
            )
        except WeatherProxyError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except NOAAInputError as error:
            locator = f" (source {error.locator})" if error.locator else ""
            raise CommandError(f"{error.code}: {error}{locator}") from error
        except ValidationError as error:
            raise CommandError(str(error)) from error
        except DatabaseError as error:
            raise CommandError("Study proxy derivation failed; check settings and migrations.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
