"""Immutable-once-completed preparation ledger and SHA-256 fingerprint model (ADRs 0021, 0023, 0059)."""

from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from .provenance import _reject_evidence_changes, _require_text, sha256_validator


PREPARATION_SCHEMA_VERSION = "gridforecast-study-prep-v1"
_IN_PROGRESS_IMMUTABLE_FIELDS = (
    "sequence",
    "schema_version",
    "snapshot_sha256",
    "configuration_sha256",
    "snapshot_evidence",
    "configuration",
    "started_at",
)
_FINAL_IMMUTABLE_FIELDS = (
    *_IN_PROGRESS_IMMUTABLE_FIELDS,
    "status",
    "stage",
    "fingerprint_sha256",
    "run_inventory",
    "quality_summary",
    "error_code",
    "error_message",
    "completed_at",
)


def preparation_fingerprint_payload(schema_version, snapshot_sha256, configuration_sha256, run_inventory):
    """Return canonical float-free payload bound into PreparationState.fingerprint_sha256."""
    return {
        "schema_version": schema_version,
        "snapshot_sha256": snapshot_sha256,
        "configuration_sha256": configuration_sha256,
        "run_inventory": run_inventory,
    }


def compute_preparation_fingerprint(schema_version, snapshot_sha256, configuration_sha256, run_inventory):
    """Return (canonical_json, sha256_hex) for a completed study preparation."""
    return configuration_identity(
        preparation_fingerprint_payload(
            schema_version,
            snapshot_sha256,
            configuration_sha256,
            run_inventory,
        )
    )


class PreparationState(models.Model):
    """Persistent reviewer startup preparation state and cryptographic fingerprint (ADRs 0021, 0059)."""

    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    sequence = models.PositiveIntegerField(unique=True)
    status = models.CharField(max_length=16, choices=Status.choices)
    stage = models.CharField(max_length=64)
    schema_version = models.CharField(max_length=64, default=PREPARATION_SCHEMA_VERSION)
    snapshot_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    configuration_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    fingerprint_sha256 = models.CharField(max_length=64, blank=True, default="")
    snapshot_evidence = models.JSONField()
    configuration = models.JSONField()
    run_inventory = models.JSONField(default=dict, blank=True)
    quality_summary = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(sequence__gte=1),
                name="preparation_state_sequence_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["in_progress", "completed", "failed"]),
                name="preparation_state_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="completed")
                    | (
                        models.Q(completed_at__isnull=False)
                        & ~models.Q(fingerprint_sha256="")
                        & models.Q(error_code="")
                    )
                ),
                name="preparation_state_completed_shape",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="in_progress")
                    | (
                        models.Q(completed_at__isnull=True)
                        & models.Q(fingerprint_sha256="")
                        & models.Q(error_code="")
                    )
                ),
                name="preparation_state_in_progress_shape",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="failed")
                    | (
                        models.Q(completed_at__isnull=False)
                        & models.Q(fingerprint_sha256="")
                        & ~models.Q(error_code="")
                    )
                ),
                name="preparation_state_failed_shape",
            ),
            models.CheckConstraint(
                condition=models.Q(completed_at__isnull=True) | models.Q(completed_at__gte=models.F("started_at")),
                name="preparation_state_timestamps_ordered",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if not isinstance(self.sequence, int) or isinstance(self.sequence, bool) or self.sequence < 1:
            errors["sequence"] = "Sequence must be a positive integer."
        if self.schema_version != PREPARATION_SCHEMA_VERSION:
            errors["schema_version"] = f"schema_version must equal {PREPARATION_SCHEMA_VERSION!r}."
        _require_text(self.stage, "stage", errors, identifier=True)

        started_ok = isinstance(self.started_at, datetime) and not is_naive(self.started_at)
        if not started_ok:
            errors["started_at"] = "Use a timezone-aware datetime."
        if self.completed_at is not None:
            if not isinstance(self.completed_at, datetime) or is_naive(self.completed_at):
                errors["completed_at"] = "Use a timezone-aware datetime."
            elif started_ok and self.completed_at < self.started_at:
                errors["completed_at"] = "completed_at cannot precede started_at."

        for field, digest_field in (
            ("snapshot_evidence", "snapshot_sha256"),
            ("configuration", "configuration_sha256"),
        ):
            payload = getattr(self, field)
            if not isinstance(payload, dict):
                errors[field] = "Use a JSON object."
                continue
            try:
                _, expected_sha = configuration_identity(payload)
            except (TypeError, ValueError) as error:
                errors[field] = str(error)
            else:
                if getattr(self, digest_field) != expected_sha:
                    errors[digest_field] = f"{digest_field} does not match canonical {field} digest."

        for field in ("run_inventory", "quality_summary"):
            payload = getattr(self, field)
            if not isinstance(payload, dict):
                errors[field] = "Use a JSON object."
                continue
            try:
                configuration_identity(payload)
            except (TypeError, ValueError) as error:
                errors[field] = str(error)

        if self.status == self.Status.COMPLETED:
            if self.completed_at is None:
                errors["completed_at"] = "Completed preparation requires completed_at."
            if self.error_code != "":
                errors["error_code"] = "Completed preparation cannot carry an error_code."
            if self.error_message != "":
                errors["error_message"] = "Completed preparation cannot carry an error_message."
            try:
                sha256_validator(self.fingerprint_sha256)
            except ValidationError as error:
                errors["fingerprint_sha256"] = error.messages[0]
            else:
                if (
                    "snapshot_sha256" not in errors
                    and "configuration_sha256" not in errors
                    and "run_inventory" not in errors
                ):
                    _, expected_fp = compute_preparation_fingerprint(
                        self.schema_version,
                        self.snapshot_sha256,
                        self.configuration_sha256,
                        self.run_inventory,
                    )
                    if self.fingerprint_sha256 != expected_fp:
                        errors["fingerprint_sha256"] = "fingerprint_sha256 disagrees with preparation state payload."
        elif self.status == self.Status.IN_PROGRESS:
            if self.completed_at is not None:
                errors["completed_at"] = "In-progress preparation cannot set completed_at."
            if self.fingerprint_sha256 != "":
                errors["fingerprint_sha256"] = "In-progress preparation cannot set fingerprint_sha256."
            if self.error_code != "":
                errors["error_code"] = "In-progress preparation cannot set error_code."
            if self.error_message != "":
                errors["error_message"] = "In-progress preparation cannot set error_message."
        elif self.status == self.Status.FAILED:
            if self.completed_at is None:
                errors["completed_at"] = "Failed preparation requires completed_at."
            if self.fingerprint_sha256 != "":
                errors["fingerprint_sha256"] = "Failed preparation cannot set fingerprint_sha256."
            _require_text(self.error_code, "error_code", errors, identifier=True)

        if self.pk is not None:
            db_alias = self._state.db or "default"
            original = type(self).objects.using(db_alias).filter(pk=self.pk).values("status").first()
            if original is not None:
                if original["status"] in (self.Status.COMPLETED, self.Status.FAILED):
                    _reject_evidence_changes(self, _FINAL_IMMUTABLE_FIELDS, errors)
                else:
                    _reject_evidence_changes(self, _IN_PROGRESS_IMMUTABLE_FIELDS, errors)

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"PreparationState #{self.sequence} ({self.status}, stage={self.stage})"
