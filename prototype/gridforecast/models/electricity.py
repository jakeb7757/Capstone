"""Separate immutable electricity candidates (ADRs 0005/0006/0024/0025/0038/0041/0044/0047)."""

import re
from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import models

from .authorities import Authority, AuthorityHour
from .provenance import SourceRecord, _reject_evidence_changes, _require_text


EIA_API_VALUE_FIELD = "value"
AGGREGATE_GENERATION_SOURCE_FIELDS = ("Net Generation (MW)", "Net generation", EIA_API_VALUE_FIELD)
TOTAL_INTERCHANGE_SOURCE_FIELDS = ("Total Interchange (MW)", "Total interchange", EIA_API_VALUE_FIELD)
BILATERAL_INTERCHANGE_FIELD = "Interchange (MW)"
BILATERAL_COUNTERPARTY_FIELD = "Directly Interconnected Balancing Authority"
FUEL_GENERATION_SOURCE_FIELDS = {
    f"FUEL_{code}": (f"Net Generation (MW) from {name}", f"NG: {code}")
    for code, name in (
        ("COL", "Coal"),
        ("NG", "Natural Gas"),
        ("NUC", "Nuclear"),
        ("OIL", "All Petroleum Products"),
        ("WAT", "Hydropower Excluding Pumped Storage"),
        ("PS", "Pumped Storage"),
        ("SUN", "Solar without Integrated Battery Storage"),
        ("SNB", "Solar with Integrated Battery Storage"),
        ("WND", "Wind without Integrated Battery Storage"),
        ("WNB", "Wind with Integrated Battery Storage"),
        ("BAT", "Battery Storage"),
        ("OES", "Other Energy Storage"),
        ("UES", "Unknown Energy Storage"),
        ("GEO", "Geothermal"),
        ("OTH", "Other Fuel Sources"),
        ("UNK", "Unknown Fuel Sources"),
    )
}
FUEL_GENERATION_PRODUCTS = tuple(FUEL_GENERATION_SOURCE_FIELDS)
FUEL_GENERATION_REPORTED_FIELDS = (
    *(field for fields in FUEL_GENERATION_SOURCE_FIELDS.values() for field in fields),
    EIA_API_VALUE_FIELD,
)


class SeriesDefinition(models.Model):
    class Family(models.TextChoices):
        DEMAND = "demand", "Demand"
        PUBLISHED_FORECAST = "published_forecast", "Archived published forecast"
        AGGREGATE_GENERATION = "aggregate_generation", "Aggregate net generation"
        FUEL_GENERATION = "fuel_generation", "Net generation by fuel"
        TOTAL_INTERCHANGE = "total_interchange", "Total interchange"
        BILATERAL_INTERCHANGE = "bilateral_interchange", "Bilateral interchange"

    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    family = models.CharField(max_length=21, choices=Family.choices)
    product = models.CharField(
        max_length=16,
        choices=[(product, product) for product in ("D", "DF", "NG", *FUEL_GENERATION_PRODUCTS, "TI", "BI")],
    )
    counterparty_code = models.CharField(max_length=4, blank=True, default="")
    units = models.CharField(max_length=8, choices=[("MW", "MW")])
    description = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["authority", "family", "product", "counterparty_code"],
                name="series_identity_unique",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(units="MW") & (
                        models.Q(counterparty_code="") & (
                            models.Q(family="demand", product="D")
                            | models.Q(family="published_forecast", product="DF")
                            | models.Q(family="aggregate_generation", product="NG")
                            | models.Q(family="fuel_generation", product__in=FUEL_GENERATION_PRODUCTS)
                            | models.Q(family="total_interchange", product="TI")
                        )
                        | (models.Q(family="bilateral_interchange", product="BI") & ~models.Q(counterparty_code=""))
                    )
                ),
                name="series_family_product_valid",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        expected = {
            self.Family.DEMAND: ("D",),
            self.Family.PUBLISHED_FORECAST: ("DF",),
            self.Family.AGGREGATE_GENERATION: ("NG",),
            self.Family.FUEL_GENERATION: FUEL_GENERATION_PRODUCTS,
            self.Family.TOTAL_INTERCHANGE: ("TI",),
            self.Family.BILATERAL_INTERCHANGE: ("BI",),
        }
        if self.family in expected and self.product not in expected[self.family]:
            errors["product"] = "Product must match the series family."
        if self.family == self.Family.BILATERAL_INTERCHANGE:
            if not re.fullmatch(r"[A-Z0-9]{2,4}", self.counterparty_code or ""):
                errors["counterparty_code"] = "Use a two- to four-character uppercase EIA counterparty code."
            elif Authority.objects.filter(pk=self.authority_id, code=self.counterparty_code).exists():
                errors["counterparty_code"] = "The counterparty must differ from the reporting authority."
        elif self.counterparty_code:
            errors["counterparty_code"] = "Only a bilateral interchange series has a counterparty."
        _require_text(self.description, "description", errors)
        _reject_evidence_changes(
            self, ("authority_id", "family", "product", "counterparty_code", "units", "description"), errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        if self.family == self.Family.BILATERAL_INTERCHANGE:
            return f"{self.authority.code} to {self.counterparty_code} {self.product} ({self.units})"
        return f"{self.authority.code} {self.product} ({self.units})"


def _validate_key(series_id, authority_hour_id, errors):
    """Check the two explicit foreign keys without dereferencing invalid IDs."""
    series = SeriesDefinition.objects.filter(pk=series_id).first()
    hour = AuthorityHour.objects.filter(pk=authority_hour_id).first()
    if series is not None and hour is not None and series.authority_id != hour.authority_id:
        errors["authority_hour"] = "The hour and series must have the same authority."
    return series, hour


def _parse_eia_api_interval_start(label):
    """Parse EIA API v2 UTC hour-ending period (YYYY-MM-DDTHH) to interval start."""
    match = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2})", label) if isinstance(label, str) else None
    if match is None:
        return None
    year, month, day, hour = map(int, match.groups())
    if not 0 <= hour <= 23:
        return None
    try:
        return datetime(year, month, day, hour, tzinfo=UTC) - timedelta(hours=1)
    except (ValueError, OverflowError):
        return None


def _validate_eia_api_nonbilateral_source(series, hour, payload, errors):
    if payload.get("respondent") != series.authority.code:
        errors["source_record"] = "The reporting authority in the source must match the series."
    if series.family == SeriesDefinition.Family.FUEL_GENERATION:
        expected_fuel = series.product.removeprefix("FUEL_")
        if payload.get("fueltype") != expected_fuel:
            errors["source_record"] = "The reported fuel type in the source must match the series."
    elif payload.get("type") != series.product:
        errors["source_record"] = "The reported series type in the source must match the series."
    start = _parse_eia_api_interval_start(payload.get("period"))
    if hour is not None and start != hour.interval_start_utc:
        errors.setdefault("authority_hour", "The source's UTC hour ending must map to the linked hour.")


def _validate_bilateral_source(series, hour, source, field, errors):
    from gridforecast.ingestion.eia_csv import EIAInputError, interval_start
    from gridforecast.ingestion.eia_workbook import workbook_interval_start

    record = None if isinstance(source, dict) else source
    payload = source if isinstance(source, dict) else source.raw_payload
    start = None
    if any(key in payload for key in ("Balancing Authority", BILATERAL_COUNTERPARTY_FIELD, BILATERAL_INTERCHANGE_FIELD)):
        reporter = payload.get("Balancing Authority")
        expected_field = BILATERAL_INTERCHANGE_FIELD
        if payload.get(BILATERAL_COUNTERPARTY_FIELD) != series.counterparty_code:
            errors["source_record"] = "The reported counterparty must match the series."
        try:
            start = interval_start(payload.get("UTC Time at End of Hour"))
        except EIAInputError:
            pass  # The unmatched hour below reports invalid or unsupported dates.
    elif any(key in payload for key in ("fromba", "toba")):
        reporter = payload.get("fromba")
        expected_field = EIA_API_VALUE_FIELD
        if payload.get("toba") != series.counterparty_code:
            errors["source_record"] = "The reported counterparty must match the series."
        start = _parse_eia_api_interval_start(payload.get("period"))
    else:
        reporter = payload.get("BA")
        expected_field = series.counterparty_code
        label = payload.get("UTC time")
        if isinstance(label, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00", label):
            try:
                start = datetime.fromisoformat(label).replace(tzinfo=UTC) - timedelta(hours=1)
            except (ValueError, OverflowError):
                pass  # The unmatched hour below reports invalid or unsupported dates.
        elif isinstance(label, str) and record is not None:
            config = record.import_run.configuration if record.import_run_id else None
            source_format = config.get("source_format") if isinstance(config, dict) else None
            epoch = source_format.get("epoch") if isinstance(source_format, dict) else None
            if isinstance(epoch, str):
                try:
                    start = workbook_interval_start(label, epoch, record.locator)
                except EIAInputError:
                    pass  # The unmatched hour below reports invalid or unsupported dates.

    if reporter != series.authority.code:
        errors["source_record"] = "The reporting authority in the source must match the series."
    if field != expected_field:
        errors["source_value_field"] = "Use the source's reported field for this bilateral series."
    if hour is not None and start != hour.interval_start_utc:
        errors.setdefault("authority_hour", "The source's UTC hour ending must map to the linked hour.")


def _validate_observation(instance, family, *, source_fields_by_product=None):
    # Local import keeps model discovery independent of the registration service.
    from gridforecast.ingestion.electricity import MWValueError, parse_whole_mw

    errors = {}
    series, hour = _validate_key(instance.series_id, instance.authority_hour_id, errors)
    if series is not None:
        if series.family != family:
            errors["series"] = "Candidate model must match the series family."
        elif (
            source_fields_by_product is not None
            and instance.source_value_field != EIA_API_VALUE_FIELD
            and instance.source_value_field not in source_fields_by_product.get(series.product, ())
        ):
            errors["source_value_field"] = "Use a reported source field for the series product."
    _require_text(instance.source_value_field, "source_value_field", errors, identifier=True)
    record = SourceRecord.objects.select_related("import_run").filter(pk=instance.source_record_id).first()
    if record is not None:
        payload = record.raw_payload
        if series is not None and series.family == family and isinstance(payload, dict):
            if family == SeriesDefinition.Family.BILATERAL_INTERCHANGE:
                _validate_bilateral_source(series, hour, record, instance.source_value_field, errors)
            elif instance.source_value_field == EIA_API_VALUE_FIELD:
                _validate_eia_api_nonbilateral_source(series, hour, payload, errors)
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


class FuelGenerationObservation(models.Model):
    """Reported net generation for one fuel in one retained source record."""

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(
        max_length=128,
        choices=[(field, field) for field in FUEL_GENERATION_REPORTED_FIELDS],
    )
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="fuel_generation_candidate_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(source_value_field__in=FUEL_GENERATION_REPORTED_FIELDS),
                name="fuel_generation_reported_field",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(
            self, SeriesDefinition.Family.FUEL_GENERATION,
            source_fields_by_product=FUEL_GENERATION_SOURCE_FIELDS,
        )

    def __str__(self):
        return f"Fuel generation {self.series_id}, hour {self.authority_hour_id}: {self.value_mw} MW"


class TotalInterchangeObservation(models.Model):
    """Signed reported total from the reporting authority's perspective."""

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(
        max_length=128,
        choices=[(field, field) for field in TOTAL_INTERCHANGE_SOURCE_FIELDS],
    )
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="total_interchange_candidate_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(source_value_field__in=TOTAL_INTERCHANGE_SOURCE_FIELDS),
                name="total_interchange_reported_field",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(self, SeriesDefinition.Family.TOTAL_INTERCHANGE)

    def __str__(self):
        return f"Total interchange {self.authority_hour_id}: {self.value_mw} MW"


class BilateralInterchangeObservation(models.Model):
    """Signed reported flow to one counterparty from one retained source record."""

    series = models.ForeignKey(SeriesDefinition, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    source_record = models.ForeignKey(SourceRecord, on_delete=models.PROTECT)
    source_value_field = models.CharField(max_length=128)
    value_mw = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "authority_hour", "source_record"],
                name="bilateral_interchange_candidate_unique",
            ),
        ]

    def clean(self):
        super().clean()
        _validate_observation(self, SeriesDefinition.Family.BILATERAL_INTERCHANGE)

    def __str__(self):
        return f"Bilateral interchange {self.series_id}, hour {self.authority_hour_id}: {self.value_mw} MW"
