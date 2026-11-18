"""Explicit bounded analysis preparation; ordinary reads never call it."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.reliability import AnalysisError, build_reliability_slice


class Command(BaseCommand):
    help = "Prepare/reuse retrospective paired-error results for the reviewed SWPP development week."

    def add_arguments(self, parser):
        parser.add_argument("--weather-package-dir", help="Explicit complete W3 weather package; defaults to the committed package.")

    def handle(self, *args, **options):
        try:
            result = build_reliability_slice(weather_package_dir=options["weather_package_dir"])
        except AnalysisError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except DatabaseError as error:
            raise CommandError("Analysis database preparation failed; no partial run committed and no repair/retry performed.") from error
        self.stdout.write(json.dumps(result, sort_keys=True))
