"""Immutable weather review events, separate from the D/DF ledger (ADR-0035)."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from .provenance import _reject_evidence_changes, _require_aware, _require_text, sha256_validator
from .weather import WeatherObservation, WeatherStation


EVIDENCE_SCHEMA = "gridforecast-weather-evidence-v1"
EVIDENCE_KEYS = {
    "schema_version", "station_id", "interval_start_utc", "context", "candidates",
    "conflicting_keys", "blockers", "proposed_outcome", "proposed_candidate_id",
}


def valid_weather_evidence(value):
    if not isinstance(value, dict) or set(value) != EVIDENCE_KEYS:
        return False
    if (value["schema_version"] != EVIDENCE_SCHEMA
            or type(value["station_id"]) is not int or value["station_id"] <= 0
            or not isinstance(value["interval_start_utc"], str)
            or not isinstance(value["context"], dict)
            or any(not isinstance(value[k], list) for k in ("candidates", "conflicting_keys", "blockers"))):
        return False
    candidates = value["candidates"]
    if any(not isinstance(c, dict) or type(c.get("id")) is not int or c["id"] <= 0 for c in candidates):
        return False
    ids = [c["id"] for c in candidates]
    if ids != sorted(set(ids)):
        return False
    proposed = value["proposed_candidate_id"]
    return (
        value["proposed_outcome"] == "selected" and type(proposed) is int and proposed in ids
        or value["proposed_outcome"] in ("excluded", "unresolved") and proposed is None
    )


class WeatherSelectionDecision(models.Model):
    class Outcome(models.TextChoices):
        SELECTED = "selected", "Selected"
        EXCLUDED = "excluded", "Excluded"
        UNRESOLVED = "unresolved", "Unresolved"

    station = models.ForeignKey(WeatherStation, on_delete=models.PROTECT)
    interval_start_utc = models.DateTimeField()
    sequence = models.PositiveIntegerField()
    outcome = models.CharField(max_length=12, choices=Outcome.choices)
    candidate = models.ForeignKey(WeatherObservation, on_delete=models.PROTECT, null=True, blank=True)
    reviewed_evidence = models.JSONField()
    evidence_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    review_report_sha256 = models.CharField(max_length=64, blank=True, default="", validators=[sha256_validator])
    reviewer = models.CharField(max_length=120)
    reason = models.TextField()
    decided_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["station", "interval_start_utc", "sequence"],
                                    name="weather_review_sequence_unique"),
            models.CheckConstraint(condition=models.Q(sequence__gt=0), name="weather_review_sequence_positive"),
            models.CheckConstraint(condition=models.Q(outcome__in=["selected", "excluded", "unresolved"]),
                                   name="weather_review_outcome_valid"),
            models.CheckConstraint(condition=(
                models.Q(outcome="selected", candidate__isnull=False)
                | models.Q(outcome__in=["excluded", "unresolved"], candidate__isnull=True)
            ), name="weather_review_pointer_shape"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for field in ("reviewer", "reason"):
            _require_text(getattr(self, field), field, errors)
        for field in ("interval_start_utc", "decided_at"):
            _require_aware(getattr(self, field), field, errors)
        instant = self.interval_start_utc
        usable_instant = isinstance(instant, datetime) and not is_naive(instant)
        if usable_instant:
            instant = instant.astimezone(UTC)
            if instant.minute or instant.second or instant.microsecond:
                errors["interval_start_utc"] = "Use a whole UTC hour."
        evidence = self.reviewed_evidence
        valid = valid_weather_evidence(evidence)
        if not valid:
            errors["reviewed_evidence"] = "Use the versioned complete weather evidence shape."
        else:
            if (evidence["station_id"] != self.station_id or usable_instant and
                    evidence["interval_start_utc"] != instant.isoformat().replace("+00:00", "Z")):
                errors["reviewed_evidence"] = "Evidence must identify this station and UTC hour."
            try:
                digest = configuration_identity(evidence)[1]
            except (ValueError, TypeError):
                errors["reviewed_evidence"] = "Evidence must be canonical configuration JSON."
            else:
                if digest != self.evidence_sha256:
                    errors["evidence_sha256"] = "Digest must agree with reviewed evidence."
        candidate = WeatherObservation.objects.filter(pk=self.candidate_id).first()
        if candidate is not None:
            if (candidate.station_id != self.station_id or not usable_instant
                    or not instant <= candidate.observed_at_utc < instant + timedelta(hours=1)):
                errors["candidate"] = "Candidate must belong to the reviewed station/hour."
            elif valid and candidate.pk not in [c["id"] for c in evidence["candidates"]]:
                errors["candidate"] = "Candidate must appear in reviewed evidence."
        # Current membership, QC and import status belong to the service, not
        # historical validation against evidence that may have changed later.
        _reject_evidence_changes(self, (
            "station_id", "interval_start_utc", "sequence", "outcome", "candidate_id",
            "reviewed_evidence", "evidence_sha256", "review_report_sha256", "reviewer", "reason", "decided_at",
        ), errors)
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Station {self.station_id}, {self.interval_start_utc}, #{self.sequence}: {self.outcome}"
