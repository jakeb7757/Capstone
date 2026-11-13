"""Content, retrieval and logical-record evidence (ADRs 0022/0023).

full_clean() is the supported validation boundary, not a SQL immutability guard.
No model downloads files, executes imports or silently chooses a revision.
"""

from datetime import datetime
import json
from pathlib import PurePosixPath, PureWindowsPath

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity


sha256_validator = RegexValidator(
    regex=r"\A[0-9a-f]{64}\Z",
    message="Use exactly 64 lowercase hexadecimal SHA-256 characters.",
)


def _require_text(value, field, errors, *, identifier=False):
    if isinstance(value, str):
        if not value.strip():
            errors[field] = "A nonblank value is required."
        elif identifier and value != value.strip():
            errors[field] = "Identity values cannot have surrounding whitespace."


def _require_object(value, field, errors):
    if not isinstance(value, dict):
        errors[field] = "Use a JSON object."


def _require_aware(value, field, errors):
    if isinstance(value, datetime) and is_naive(value):
        errors[field] = "Use a timezone-aware timestamp."


def _raw_tree_valid(value):
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and _raw_tree_valid(child)
            for key, child in value.items()
        )
    if isinstance(value, list):
        return all(_raw_tree_valid(child) for child in value)
    return value is None or isinstance(value, str)


def _reject_evidence_changes(instance, fields, errors):
    """Compare persisted evidence during explicit validation; direct writes bypass."""
    if instance.pk is None:
        return
    original = (
        type(instance).objects.using(instance._state.db or "default")
        .filter(pk=instance.pk).values(*fields).first()
    )
    if original is None:
        return
    for field in fields:
        old, new = original[field], getattr(instance, field)
        if isinstance(instance._meta.get_field(field), models.JSONField):
            # JSON comparison must distinguish nested true from 1, for example.
            try:
                old = json.dumps(old, sort_keys=True, allow_nan=False)
                new = json.dumps(new, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError, RecursionError):
                errors[field] = "Evidence must be valid JSON and cannot be replaced."
                continue
        if old != new:
            errors[field] = "Persisted identity/evidence cannot be changed."


class SourceArtifact(models.Model):
    sha256 = models.CharField(max_length=64, unique=True, validators=[sha256_validator])
    byte_size = models.PositiveBigIntegerField()
    storage_path = models.TextField(blank=True, default="")

    def clean(self):
        super().clean()
        errors = {}
        path = self.storage_path
        if isinstance(path, str) and path:
            if (
                PurePosixPath(path).is_absolute()
                or PureWindowsPath(path).drive
                or "\\" in path
                or ".." in PurePosixPath(path).parts
            ):
                errors["storage_path"] = "Use a repository-relative POSIX path without '..'."
        _reject_evidence_changes(self, ("sha256", "byte_size"), errors)
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.sha256} ({self.byte_size} bytes)"


class SourceRetrieval(models.Model):
    artifact = models.ForeignKey(SourceArtifact, on_delete=models.PROTECT)
    source_url = models.URLField(max_length=2048)
    retrieved_at = models.DateTimeField()
    product = models.CharField(max_length=120)
    timestamp_convention = models.TextField()
    evidence = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["artifact", "source_url", "retrieved_at"],
                name="source_retrieval_unique",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _require_aware(self.retrieved_at, "retrieved_at", errors)
        _require_text(self.product, "product", errors)
        _require_text(self.timestamp_convention, "timestamp_convention", errors)
        _require_object(self.evidence, "evidence", errors)
        _reject_evidence_changes(
            self,
            ("artifact_id", "source_url", "retrieved_at", "product",
             "timestamp_convention", "evidence"),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.product} — {self.source_url} at {self.retrieved_at}"


class ImportRun(models.Model):
    """One logical content/transformation identity, not an invocation ledger."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    artifact = models.ForeignKey(SourceArtifact, on_delete=models.PROTECT)
    parser_name = models.CharField(max_length=120)
    parser_version = models.CharField(max_length=64)
    configuration = models.JSONField(default=dict, blank=True)
    configuration_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    record_count = models.PositiveBigIntegerField(default=0)
    validation_summary = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["artifact", "parser_name", "parser_version", "configuration_sha256"],
                name="import_run_identity_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "succeeded", "failed"]),
                name="import_run_status_valid",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for field in ("parser_name", "parser_version"):
            _require_text(getattr(self, field), field, errors, identifier=True)
        for field in ("started_at", "finished_at"):
            _require_aware(getattr(self, field), field, errors)
        _require_object(self.validation_summary, "validation_summary", errors)
        try:
            _, expected_digest = configuration_identity(self.configuration)
        except (TypeError, ValueError) as error:
            errors["configuration"] = str(error)
        else:
            if self.configuration_sha256 != expected_digest:
                errors["configuration_sha256"] = "Digest does not match the configuration."
        if self.status == self.Status.PENDING and self.finished_at is not None:
            errors["finished_at"] = "A pending logical import has no finish time."
        if self.status in (self.Status.SUCCEEDED, self.Status.FAILED):
            if self.finished_at is None:
                errors["finished_at"] = "A terminal status requires a finish time."
        if (
            isinstance(self.started_at, datetime)
            and isinstance(self.finished_at, datetime)
            and not is_naive(self.started_at)
            and not is_naive(self.finished_at)
            and self.finished_at < self.started_at
        ):
            errors["finished_at"] = "Finish time cannot precede start time."
        _reject_evidence_changes(
            self,
            ("artifact_id", "parser_name", "parser_version", "configuration",
             "configuration_sha256"),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.parser_name}@{self.parser_version} — {self.configuration_sha256}"


class SourceRecord(models.Model):
    import_run = models.ForeignKey(ImportRun, on_delete=models.PROTECT)
    locator = models.CharField(max_length=512)
    raw_payload = models.JSONField(blank=True)
    original_locator = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["import_run", "locator"],
                name="source_record_locator_unique",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _require_text(self.locator, "locator", errors, identifier=True)
        _require_object(self.original_locator, "original_locator", errors)
        for field in ("raw_payload", "original_locator"):
            value = getattr(self, field)
            try:
                valid = isinstance(value, (dict, list)) and _raw_tree_valid(value)
            except RecursionError:
                valid = False
            if not valid:
                errors[field] = "Use objects/arrays with string keys and string/null leaves."
        _reject_evidence_changes(
            self, ("import_run_id", "locator", "raw_payload", "original_locator"), errors
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Import {self.import_run_id} — {self.locator}"
