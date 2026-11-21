"""Evaluate full-study ADR-0009 quality gates, gaps, residuals, and backup sensitivity."""

import hashlib
import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from gridforecast.quality import (
    StudyQualityError, evaluate_study_quality, render_ingestion_summary_markdown,
)


class Command(BaseCommand):
    help = "Run read-only ADR-0009 quality gates, >24h gap inventory, residuals, and backup sensitivity."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output-markdown",
            metavar="PATH",
            help="Optional path to write the rendered ADR-0009 Markdown summary.",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Allow replacing an existing --output-markdown file with differing contents.",
        )

    def handle(self, *args, **options):
        try:
            report = evaluate_study_quality()
            output = dict(report)
            markdown_path = options.get("output_markdown")
            if markdown_path is not None:
                markdown_bytes = render_ingestion_summary_markdown(report).encode("utf-8")
                destination = Path(markdown_path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    existing = destination.read_bytes()
                    if existing != markdown_bytes and not options["overwrite"]:
                        raise CommandError(
                            f"Refusing to overwrite differing Markdown file without --overwrite: {destination}"
                        )
                    if existing != markdown_bytes:
                        destination.write_bytes(markdown_bytes)
                else:
                    destination.write_bytes(markdown_bytes)
                output["markdown_path"] = str(destination.resolve())
                output["markdown_sha256"] = hashlib.sha256(markdown_bytes).hexdigest()
        except StudyQualityError as error:
            raise CommandError(f"{error.code}: {error}") from error
        except (ValidationError, DatabaseError, OSError) as error:
            raise CommandError(f"Study quality evaluation failed: {error}") from error
        self.stdout.write(json.dumps(output, sort_keys=True))
