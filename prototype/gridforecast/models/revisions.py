"""Quality evidence and reviewed revision history (ADRs 0024, 0040, 0043, 0046, and 0049)."""

from django.core.exceptions import ValidationError
from django.db import models

from .authorities import AuthorityHour
from .electricity import (
    AggregateGenerationObservation, BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation,
    PublishedForecastObservation, SeriesDefinition, TotalInterchangeObservation, _validate_key,
)
from .provenance import (
    SourceRecord, _reject_evidence_changes, _require_aware, _require_text,
)


CANDIDATE_FIELDS = {
    SeriesDefinition.Family.DEMAND: ("demand_candidate", DemandObservation),
    SeriesDefinition.Family.PUBLISHED_FORECAST: ("forecast_candidate", PublishedForecastObservation),
    SeriesDefinition.Family.AGGREGATE_GENERATION: ("aggregate_generation_candidate", AggregateGenerationObservation),
    SeriesDefinition.Family.FUEL_GENERATION: ("fuel_generation_candidate", FuelGenerationObservation),
    SeriesDefinition.Family.TOTAL_INTERCHANGE: ("total_interchange_candidate", TotalInterchangeObservation),
    SeriesDefinition.Family.BILATERAL_INTERCHANGE: ("bilateral_interchange_candidate", BilateralInterchangeObservation),
}


class QualityIssue(models.Model):
    class Code(models.TextChoices):
        MISSING = "missing", "Missing"
        INVALID_NUMERIC = "invalid_numeric", "Invalid numeric input"
        UNSUPPORTED_PRECISION = "unsupported_precision", "Unsupported fractional precision"
        CONFLICT = "conflict", "Conflicting candidates"
        ANOMALY = "anomaly", "Anomaly requiring review"

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT, null=True, blank=True)
    code = models.CharField(max_length=24, choices=Code.choices)
    message = models.TextField()
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(code__in=[
                    "missing", "invalid_numeric", "unsupported_precision", "conflict", "anomaly",
                ]),
                name="quality_issue_code_valid",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _validate_key(self.series_id, self.authority_hour_id, errors)
        _require_text(self.message, "message", errors)
        _require_aware(self.created_at, "created_at", errors)
        _reject_evidence_changes(
            self,
            ("series_id", "authority_hour_id", "source_record_id", "code", "message", "created_at"),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.code}: series {self.series_id}, hour {self.authority_hour_id}"


def _valid_evidence_snapshot(value):
    if not isinstance(value, dict) or set(value) != {"candidate_ids", "quality_issue_ids"}:
        return False
    for ids in value.values():
        if not isinstance(ids, list) or any(type(pk) is not int or pk <= 0 for pk in ids):
            return False
        if ids != sorted(set(ids)):
            return False
    return True


class SelectionDecision(models.Model):
    class Outcome(models.TextChoices):
        SELECTED = "selected", "Selected"
        EXCLUDED = "excluded", "Excluded"
        UNRESOLVED = "unresolved", "Unresolved"

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    sequence = models.PositiveIntegerField()
    outcome = models.CharField(max_length=12, choices=Outcome.choices)
    demand_candidate = models.ForeignKey(
        DemandObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    forecast_candidate = models.ForeignKey(
        PublishedForecastObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    aggregate_generation_candidate = models.ForeignKey(
        AggregateGenerationObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    fuel_generation_candidate = models.ForeignKey(
        FuelGenerationObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    total_interchange_candidate = models.ForeignKey(
        TotalInterchangeObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    bilateral_interchange_candidate = models.ForeignKey(
        BilateralInterchangeObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    reviewed_evidence = models.JSONField()
    reason = models.TextField()
    reviewer = models.CharField(max_length=120)
    decided_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "sequence"], name="selection_sequence_unique",
            ),
            models.CheckConstraint(condition=models.Q(sequence__gt=0), name="selection_sequence_positive"),
            models.CheckConstraint(
                condition=models.Q(outcome__in=["selected", "excluded", "unresolved"]),
                name="selection_outcome_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(outcome="selected", demand_candidate__isnull=False,
                             forecast_candidate__isnull=True, aggregate_generation_candidate__isnull=True,
                             fuel_generation_candidate__isnull=True, total_interchange_candidate__isnull=True,
                             bilateral_interchange_candidate__isnull=True)
                    | models.Q(outcome="selected", demand_candidate__isnull=True,
                               forecast_candidate__isnull=False, aggregate_generation_candidate__isnull=True,
                               fuel_generation_candidate__isnull=True, total_interchange_candidate__isnull=True,
                               bilateral_interchange_candidate__isnull=True)
                    | models.Q(outcome="selected", demand_candidate__isnull=True,
                               forecast_candidate__isnull=True, aggregate_generation_candidate__isnull=False,
                               fuel_generation_candidate__isnull=True, total_interchange_candidate__isnull=True,
                               bilateral_interchange_candidate__isnull=True)
                    | models.Q(outcome="selected", demand_candidate__isnull=True,
                               forecast_candidate__isnull=True, aggregate_generation_candidate__isnull=True,
                               fuel_generation_candidate__isnull=False, total_interchange_candidate__isnull=True,
                               bilateral_interchange_candidate__isnull=True)
                    | models.Q(outcome="selected", demand_candidate__isnull=True,
                               forecast_candidate__isnull=True, aggregate_generation_candidate__isnull=True,
                               fuel_generation_candidate__isnull=True, total_interchange_candidate__isnull=False,
                               bilateral_interchange_candidate__isnull=True)
                    | models.Q(outcome="selected", demand_candidate__isnull=True,
                               forecast_candidate__isnull=True, aggregate_generation_candidate__isnull=True,
                               fuel_generation_candidate__isnull=True, total_interchange_candidate__isnull=True,
                               bilateral_interchange_candidate__isnull=False)
                    | models.Q(
                        outcome__in=["excluded", "unresolved"],
                        demand_candidate__isnull=True, forecast_candidate__isnull=True,
                        aggregate_generation_candidate__isnull=True, fuel_generation_candidate__isnull=True,
                        total_interchange_candidate__isnull=True, bilateral_interchange_candidate__isnull=True,
                    )
                ),
                name="selection_pointer_shape",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        series, _ = _validate_key(self.series_id, self.authority_hour_id, errors)
        _require_text(self.reason, "reason", errors)
        _require_text(self.reviewer, "reviewer", errors)
        _require_aware(self.decided_at, "decided_at", errors)
        snapshot_valid = _valid_evidence_snapshot(self.reviewed_evidence)
        if not snapshot_valid:
            errors["reviewed_evidence"] = "Use complete sorted unique positive candidate/quality-issue ID lists."
        for family, (field, model) in CANDIDATE_FIELDS.items():
            candidate_id = getattr(self, f"{field}_id")
            if candidate_id is None:
                continue
            candidate = model.objects.filter(pk=candidate_id).first()
            if candidate is not None:
                if (
                    series is None or series.family != family
                    or candidate.series_id != self.series_id
                    or candidate.authority_hour_id != self.authority_hour_id
                ):
                    errors[field] = "Candidate family, series and hour must match the decision."
                elif snapshot_valid and candidate.pk not in self.reviewed_evidence["candidate_ids"]:
                    errors[field] = "The selected candidate must appear in reviewed evidence."
        # Historical snapshots must not be reinterpreted against evidence added later.
        # Complete/current membership and import status are checked by the service.
        _reject_evidence_changes(
            self,
            ("series_id", "authority_hour_id", "sequence", "outcome", "demand_candidate_id",
             "forecast_candidate_id", "aggregate_generation_candidate_id", "fuel_generation_candidate_id",
             "total_interchange_candidate_id", "bilateral_interchange_candidate_id",
             "reviewed_evidence", "reason", "reviewer", "decided_at"),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Series {self.series_id}, hour {self.authority_hour_id}, #{self.sequence}: {self.outcome}"
