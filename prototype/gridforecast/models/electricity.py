"""Separate immutable electricity candidates (ADRs 0005/0006/0024/0025/0038)."""

from django.core.exceptions import ValidationError
from django.db import models

from .authorities import Authority, AuthorityHour
from .provenance import SourceRecord, _reject_evidence_changes, _require_text


AGGREGATE_GENERATION_SOURCE_FIELDS = ("Net Generation (MW)", "Net generation")


class SeriesDefinition(models.Model):
    class Family(models.TextChoices):
        DEMAND = "demand", "Demand"
        PUBLISHED_FORECAST = "published_forecast", "Archived published forecast"
        AGGREGATE_GENERATION = "aggregate_generation", "Aggregate net generation"

    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    family = models.CharField(max_length=20, choices=Family.choices)
    product = models.CharField(max_length=16, choices=[("D", "D"), ("DF", "DF"), ("NG", "NG")])
    units = models.CharField(max_length=8, choices=[("MW", "MW")])
    description = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["authority", "family", "product"], name="series_identity_unique",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(family="demand", product="D", units="MW")
                    | models.Q(family="published_forecast", product="DF", units="MW")
                    | models.Q(family="aggregate_generation", product="NG", units="MW")
                ),
                name="series_family_product_valid",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        expected = {
            self.Family.DEMAND: "D",
            self.Family.PUBLISHED_FORECAST: "DF",
            self.Family.AGGREGATE_GENERATION: "NG",
        }
        if self.family in expected and self.product != expected[self.family]:
            errors["product"] = "Product must match the series family."
        _require_text(self.description, "description", errors)
        _reject_evidence_changes(
            self, ("authority_id", "family", "product", "units", "description"), errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.authority.code} {self.product} ({self.units})"


def _validate_key(series_id, authority_hour_id, errors):
    """Check the two explicit foreign keys without dereferencing invalid IDs."""
    series = SeriesDefinition.objects.filter(pk=series_id).first()
    hour = AuthorityHour.objects.filter(pk=authority_hour_id).first()
    if series is not None and hour is not None and series.authority_id != hour.authority_id:
        errors["authority_hour"] = "The hour and series must have the same authority."
    return series, hour


def _validate_observation(instance, family):
    # Local import keeps model discovery independent of the registration service.
    from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw

    errors = {}
    series, _ = _validate_key(instance.series_id, instance.authority_hour_id, errors)
    if series is not None and series.family != family:
        errors["series"] = "Candidate model must match the series family."
    _require_text(instance.source_value_field, "source_value_field", errors, identifier=True)
    record = SourceRecord.objects.filter(pk=instance.source_record_id).first()
    if record is not None:
        payload = record.raw_payload
        if not isinstance(payload, dict) or instance.source_value_field not in payload:
            errors["source_value_field"] = "Identify an existing named field in the raw record."
        else:
            try:
                expected = parse_whole_mw(payload[instance.source_value_field])
            except MWValueError as error:
                errors["value_mw"] = str(error)
            else:
                if instance.value_mw != expected:
                    errors["value_mw"] = "MW must agree exactly with the retained source text."
    _reject_evidence_changes(
        instance,
        ("series_id", "authority_hour_id", "source_record_id", "source_value_field", "value_mw"),
        errors,
    )
    if errors:
        raise ValidationError(errors)


class DemandObservation(models.Model):
    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(max_length=128)
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="demand_candidate_unique",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(self, SeriesDefinition.Family.DEMAND)

    def __str__(self):
        return f"Demand {self.authority_hour_id}: {self.value_mw} MW"


class PublishedForecastObservation(models.Model):
    """The hour is a target interval; historical issue time is unknown."""

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(max_length=128)
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="forecast_candidate_unique",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(self, SeriesDefinition.Family.PUBLISHED_FORECAST)

    def __str__(self):
        return f"Archived forecast {self.authority_hour_id}: {self.value_mw} MW"


class AggregateGenerationObservation(models.Model):
    """Reported aggregate net generation from one retained source record."""

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(
        max_length=128,
        choices=[(field, field) for field in AGGREGATE_GENERATION_SOURCE_FIELDS],
    )
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="aggregate_generation_candidate_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(source_value_field__in=AGGREGATE_GENERATION_SOURCE_FIELDS),
                name="aggregate_generation_reported_field",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(self, SeriesDefinition.Family.AGGREGATE_GENERATION)

    def __str__(self):
        return f"Aggregate net generation {self.authority_hour_id}: {self.value_mw} MW"
