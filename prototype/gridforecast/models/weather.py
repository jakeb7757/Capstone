"""Source-linked temperature report candidates, not hourly choices (ADR-0029)."""

from datetime import UTC, datetime
import re

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.temperature import parse_temperature_tenths

from .provenance import SourceRecord, _reject_evidence_changes, _require_text


class WeatherStation(models.Model):
    ghcnh_id = models.CharField(max_length=32, unique=True)

    def clean(self):
        super().clean()
        errors = {}
        _require_text(self.ghcnh_id, "ghcnh_id", errors, identifier=True)
        _reject_evidence_changes(self, ("ghcnh_id",), errors)
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.ghcnh_id


class WeatherObservation(models.Model):
    """One row's temperature component; raw values/QC remain on SourceRecord."""

    station = models.ForeignKey(WeatherStation, on_delete=models.PROTECT)
    source_record = models.OneToOneField(SourceRecord, on_delete=models.PROTECT)
    observed_at_utc = models.DateTimeField()
    report_type = models.CharField(max_length=64, blank=True, default="")
    source_code = models.CharField(max_length=64, blank=True, default="")
    source_station_id = models.CharField(max_length=128, blank=True, default="")
    temperature_tenths_c = models.BigIntegerField(null=True, blank=True, default=None)

    class Meta:
        indexes = [
            models.Index(
                fields=["station", "observed_at_utc"], name="weather_station_time_idx",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        instant = self.observed_at_utc
        if isinstance(instant, datetime) and is_naive(instant):
            errors["observed_at_utc"] = "Use a timezone-aware observation instant."

        record = SourceRecord.objects.filter(pk=self.source_record_id).first()
        station = WeatherStation.objects.filter(pk=self.station_id).first()
        if record is not None:
            raw = record.raw_payload
            date_fields = ("Year", "Month", "Day", "Hour", "Minute")
            identity_fields = {
                "report_type": "temperature_Report_Type",
                "source_code": "temperature_Source_Code",
                "source_station_id": "temperature_Source_Station_ID",
            }
            required = (
                "STATION", *date_fields, *identity_fields.values(),
                "temperature", "temperature_Measurement_Code", "temperature_Quality_Code",
            )
            if not isinstance(raw, dict) or any(
                not isinstance(raw.get(field), str) for field in required
            ):
                errors["source_record"] = "Retain every required weather field as source text."
            else:
                if station is not None and raw["STATION"] != station.ghcnh_id:
                    errors["station"] = "Station must agree with the retained STATION."
                temperature, _ = parse_temperature_tenths(raw["temperature"])
                if self.temperature_tenths_c != temperature:
                    errors["temperature_tenths_c"] = (
                        "Temperature must agree exactly with retained source text; "
                        "missing or unrepresentable values require NULL."
                    )
                for field, source_field in identity_fields.items():
                    if getattr(self, field) != raw[source_field]:
                        errors[field] = "Identity must agree exactly with retained source text."
                try:
                    if any(re.fullmatch(r"[0-9]+", raw[field]) is None for field in date_fields):
                        raise ValueError("Date components require decimal digits.")
                    expected = datetime(*(int(raw[field]) for field in date_fields), tzinfo=UTC)
                except (ValueError, OverflowError):
                    errors["source_record"] = "Weather date components must identify a valid UTC minute."
                else:
                    if (
                        isinstance(instant, datetime) and not is_naive(instant)
                        and instant != expected
                    ):
                        errors["observed_at_utc"] = "Observation instant must agree with retained UTC fields."

        _reject_evidence_changes(
            self,
            ("station_id", "source_record_id", "observed_at_utc", "report_type",
             "source_code", "source_station_id", "temperature_tenths_c"),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Weather station {self.station_id} — {self.observed_at_utc}"
