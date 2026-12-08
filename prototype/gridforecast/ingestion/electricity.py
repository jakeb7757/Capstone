"""Electricity candidate registration and exact MW validation."""

import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone


CONFLICT_MESSAGE = "Different retained MW values require explicit revision review."


class MWValueError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def parse_whole_mw(token):
    """Normalize exact integral text without float conversion or rounding."""
    if token is None or isinstance(token, str) and not token.strip():
        raise MWValueError("missing", "The source value is missing; no numeric candidate is created.")
    match = re.fullmatch(r"([+-]?)([0-9]+)(?:\.([0-9]+))?", token.strip()) if isinstance(token, str) else None
    if match is None:
        raise MWValueError("invalid_numeric", "Use signed decimal number text without grouping or exponents.")
    sign, whole, fraction = match.groups()
    if fraction and any(digit != "0" for digit in fraction):
        raise MWValueError("unsupported_precision", "Fractional MW is preserved as evidence, never rounded.")
    # Strip zeros before int(): large malformed inputs need not hit Python's digit limit.
    magnitude = whole.lstrip("0") or "0"
    if len(magnitude) > 19:
        raise MWValueError("invalid_numeric", "MW is outside the signed 64-bit range.")
    value = int(("-" if sign == "-" else "") + magnitude)
    if not -(2**63) <= value <= 2**63 - 1:
        raise MWValueError("invalid_numeric", "MW is outside the signed 64-bit range.")
    return value


def _record_issue(*, series, authority_hour, source_record, code, message):
    from gridforecast.models import QualityIssue

    fields = dict(
        series=series, authority_hour=authority_hour, source_record=source_record,
        code=code, message=message,
    )
    existing = QualityIssue.objects.filter(**fields).first()
    if existing is not None:
        return existing
    issue = QualityIssue(**fields, created_at=timezone.now())
    issue.full_clean()
    issue.save()
    return issue


@transaction.atomic
def register_candidate(*, series, authority_hour, source_record, source_value_field):
    """Return a retained candidate or None plus issue evidence for rejected text.

    Always reload stored parents; cached or caller-mutated evidence is not an input.
    Writes are serialized locally. Locking/uniqueness errors propagate, with rollback.
    """
    from gridforecast.models import (
        AggregateGenerationObservation, AuthorityHour, BilateralInterchangeObservation, FuelGenerationObservation,
        SeriesDefinition, SourceRecord, TotalInterchangeObservation,
    )
    from gridforecast.models.electricity import (
        AGGREGATE_GENERATION_SOURCE_FIELDS, EIA_API_VALUE_FIELD, FUEL_GENERATION_SOURCE_FIELDS,
        TOTAL_INTERCHANGE_SOURCE_FIELDS, _validate_bilateral_source,
    )
    from gridforecast.selection import candidate_model

    series = SeriesDefinition.objects.get(pk=series.pk)
    authority_hour = AuthorityHour.objects.get(pk=authority_hour.pk)
    source_record = SourceRecord.objects.get(pk=source_record.pk)
    for parent in (series, authority_hour, source_record):
        parent.full_clean()
    if series.authority_id != authority_hour.authority_id:
        raise ValidationError({"authority_hour": "The hour and series must have the same authority."})
    if (
        not isinstance(source_value_field, str) or not source_value_field.strip()
        or source_value_field != source_value_field.strip() or len(source_value_field) > 128
        or not isinstance(source_record.raw_payload, dict)
        or source_value_field not in source_record.raw_payload
    ):
        raise ValidationError({"source_value_field": "Identify an existing named raw field (maximum 128 characters)."})
    if series.family == SeriesDefinition.Family.AGGREGATE_GENERATION:
        if source_value_field not in AGGREGATE_GENERATION_SOURCE_FIELDS:
            raise ValidationError({"source_value_field": "Identify a reported aggregate generation field."})
        model = AggregateGenerationObservation
    elif series.family == SeriesDefinition.Family.FUEL_GENERATION:
        if (
            source_value_field not in FUEL_GENERATION_SOURCE_FIELDS[series.product]
            and source_value_field != EIA_API_VALUE_FIELD
        ):
            raise ValidationError({"source_value_field": "Identify a reported field for this fuel product."})
        model = FuelGenerationObservation
    elif series.family == SeriesDefinition.Family.TOTAL_INTERCHANGE:
        if source_value_field not in TOTAL_INTERCHANGE_SOURCE_FIELDS:
            raise ValidationError({"source_value_field": "Identify a reported total interchange field."})
        model = TotalInterchangeObservation
    elif series.family == SeriesDefinition.Family.BILATERAL_INTERCHANGE:
        errors = {}
        _validate_bilateral_source(series, authority_hour, source_record.raw_payload, source_value_field, errors)
        if errors:
            raise ValidationError(errors)
        model = BilateralInterchangeObservation
    else:
        model = candidate_model(series)
    key = dict(series=series, authority_hour=authority_hour, source_record=source_record)
    existing = model.objects.filter(**key).first()
    try:
        value = parse_whole_mw(source_record.raw_payload[source_value_field])
    except MWValueError as error:
        if existing is not None:
            raise ValidationError("Contradictory reuse of a retained candidate.") from error
        _record_issue(
            **key, code=error.code, message=f"{source_value_field}: {error}",
        )
        return None
    if existing is not None:
        if existing.source_value_field != source_value_field or existing.value_mw != value:
            raise ValidationError("Contradictory reuse of a retained candidate.")
        existing.full_clean()
        return existing
    conflicting = model.objects.filter(series=series, authority_hour=authority_hour).exclude(value_mw=value).exists()
    candidate = model(**key, source_value_field=source_value_field, value_mw=value)
    candidate.full_clean()
    candidate.save()
    if conflicting:
        _record_issue(**key, code="conflict", message=CONFLICT_MESSAGE)
    return candidate
