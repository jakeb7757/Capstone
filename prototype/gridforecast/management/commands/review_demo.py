"""One-command cold preparation and <3s warm reviewer startup (ADRs 0021, 0059)."""

import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.preparation import (
    PreparationError,
    prepare_or_verify_study,
    validate_loopback_addrport,
)


class Command(BaseCommand):
    help = "Prepare the full 2025 study once (or verify persisted fingerprint in <3s) and serve locally."

    def add_arguments(self, parser):
        parser.add_argument(
            "--addrport",
            default="127.0.0.1:8000",
            help="Loopback address:port for runserver (127.0.0.1:<port> or localhost:<port>).",
        )
        parser.add_argument(
            "--no-server",
            action="store_true",
            help="Prepare or verify warm state and emit JSON summary without starting runserver.",
        )
        parser.add_argument(
            "--verify-only",
            action="store_true",
            help="Strictly read-only verification of prepared study state with zero writes.",
        )
        parser.add_argument(
            "--prepare-new-run",
            action="store_true",
            help="Explicit non-destructive re-preparation or recovery from an incomplete/failed run.",
        )

    def handle(self, *args, **options):
        verify_only = options["verify_only"]
        prepare_new_run = options["prepare_new_run"]
        no_server = options["no_server"]

        try:
            addrport = validate_loopback_addrport(options["addrport"])
            if verify_only and prepare_new_run:
                raise PreparationError("invalid_options", "--verify-only cannot be combined with --prepare-new-run.")
            progress = None if (no_server or verify_only) else (lambda msg: self.stderr.write(msg))
            summary = prepare_or_verify_study(
                base_dir=settings.BASE_DIR,
                verify_only=verify_only,
                prepare_new_run=prepare_new_run,
                progress_callback=progress,
            )
        except PreparationError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"review_demo_failed: {error}") from error

        if no_server or verify_only:
            self.stdout.write(json.dumps(summary, sort_keys=True))
            return

        quality = summary.get("quality_summary") or {}
        self.stdout.write(
            f"GridForecast study ready (mode={summary['mode']}, reused={summary['reused']}, "
            f"elapsed={summary['elapsed_ms']} ms, sequence={summary['sequence']}, "
            f"fingerprint={summary['fingerprint_sha256'][:12]}...)"
        )
        self.stdout.write(
            f"ADR-0009 quality gates disclosed: {quality.get('failed_gate_count', '?')} failed gate(s), "
            f"{quality.get('gap_count', '?')} >24h gap(s) retained honestly (no interpolation)."
        )
        self.stdout.write(
            "Phase 4 modeling: Retrospective under availability assumptions "
            "(August 31 OLS vs. 168h seasonal-naive baseline)."
        )
        self.stdout.write(
            f"Serving local Django endpoints on http://{addrport}/ "
            f"(dashboard /, lineage /trace/, modeling /models/) — Ctrl+C to stop."
        )
        call_command("runserver", addrport, use_reloader=False)
