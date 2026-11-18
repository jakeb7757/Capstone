"""Immutable bounded reliability results and their selected inputs (ADR-0037)."""

from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from .authorities import Authority
from .provenance import _reject_evidence_changes, sha256_validator
from .weather_proxies import WeatherProxyRun


class AnalysisRun(models.Model):
    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    weather_proxy_run = models.ForeignKey(WeatherProxyRun, on_delete=models.PROTECT)
    start_utc = models.DateTimeField()
    end_utc = models.DateTimeField()
    algorithm_version = models.CharField(max_length=64)
    configuration = models.JSONField()
    configuration_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    input_evidence = models.JSONField()
    input_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    results = models.JSONField()
    result_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(end_utc__gt=models.F("start_utc")),
                                   name="analysis_run_interval"),
            models.UniqueConstraint(fields=["configuration_sha256", "input_sha256"],
                                    name="analysis_run_input_unique"),
        ]

    def clean(self):
        super().clean()
        # Local import avoids model-discovery/service import cycles.
        from gridforecast.reliability import AnalysisError, validate_analysis_evidence

        errors = {}
        for field in ("start_utc", "end_utc", "created_at"):
            value = getattr(self, field)
            if not isinstance(value, datetime) or is_naive(value):
                errors[field] = "Use a timezone-aware datetime."
        for field, digest_field in (("configuration", "configuration_sha256"),
                                    ("input_evidence", "input_sha256"), ("results", "result_sha256")):
            try:
                expected = configuration_identity(getattr(self, field))[1]
            except (ValueError, TypeError) as error:
                errors[field] = str(error)
            else:
                if expected != getattr(self, digest_field):
                    errors[digest_field] = "Digest must match the complete retained JSON object."
        _reject_evidence_changes(self, (
            "authority_id", "weather_proxy_run_id", "start_utc", "end_utc", "algorithm_version",
            "configuration", "configuration_sha256", "input_evidence", "input_sha256",
            "results", "result_sha256", "created_at",
        ), errors)
        if not errors:
            try:
                validate_analysis_evidence(self)
            except AnalysisError as error:
                errors["input_evidence"] = f"{error.code}: {error}"
        if errors:
            raise ValidationError(errors)
