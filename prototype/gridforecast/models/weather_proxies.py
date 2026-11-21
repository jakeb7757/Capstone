"""Versioned mappings and immutable hourly weather lineage (ADR-0036)."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from .authorities import Authority, AuthorityHour
from .provenance import SourceArtifact, _reject_evidence_changes, _require_aware, _require_text, sha256_validator
from .weather import WeatherObservation, WeatherStation
from .weather_review import WeatherSelectionDecision


def _related(instance, field):
    try:
        return getattr(instance, field)
    except ObjectDoesNotExist:
        return None  # Field validation reports missing/foreign references.


def _whole_hour(value, field, errors):
    _require_aware(value, field, errors)
    if isinstance(value, datetime) and not is_naive(value):
        utc = value.astimezone(UTC)
        if utc.minute or utc.second or utc.microsecond:
            errors[field] = "Use a whole UTC hour."


def _digest(value, digest, field, errors):
    try:
        actual = configuration_identity(value)[1]
    except (ValueError, TypeError):
        errors[field] = "Use canonical configuration JSON with no floating-point values."
    else:
        if actual != digest:
            errors[field] = "Digest must match the complete retained evidence."


def _object(value, field, errors):
    try:
        configuration_identity(value)
    except (ValueError, TypeError):
        errors[field] = "Use a canonical JSON object."


def _slot_scope(run, hour, errors):
    if run is None or hour is None:
        return
    definition = _related(run, "definition")
    if definition is not None and (
        hour.authority_id != definition.authority_id
        or not definition.start_utc <= hour.interval_start_utc < definition.end_utc
    ):
        errors["authority_hour"] = "Hour must belong to the run's authority and effective interval."


class WeatherProxyDefinition(models.Model):
    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    version = models.CharField(max_length=64)
    start_utc = models.DateTimeField()
    end_utc = models.DateTimeField()
    primary_count = models.PositiveSmallIntegerField()
    minimum_stations = models.PositiveSmallIntegerField()
    configuration = models.JSONField()
    configuration_sha256 = models.CharField(max_length=64, unique=True, validators=[sha256_validator])

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(end_utc__gt=models.F("start_utc")), name="proxy_definition_interval"),
            models.CheckConstraint(condition=models.Q(primary_count__gt=0, minimum_stations__gt=0)
                                   & models.Q(minimum_stations__lte=models.F("primary_count")), name="proxy_definition_minimum"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _require_text(self.version, "version", errors, identifier=True)
        for field in ("start_utc", "end_utc"):
            _whole_hour(getattr(self, field), field, errors)
        _digest(self.configuration, self.configuration_sha256, "configuration", errors)
        config = self.configuration
        authority = _related(self, "authority")
        if isinstance(config, dict):
            scope = config.get("scope")
            if (not isinstance(scope, dict) or authority is not None and scope.get("authority") != authority.code
                    or config.get("version") != self.version
                    or type(config.get("primary_count")) is not int or config["primary_count"] != self.primary_count
                    or type(config.get("minimum_stations")) is not int or config["minimum_stations"] != self.minimum_stations):
                errors["configuration"] = "Configuration must agree with definition fields."
            elif not errors.get("start_utc") and not errors.get("end_utc") and all(
                isinstance(v, datetime) for v in (self.start_utc, self.end_utc)
            ):
                if (scope.get("start_utc") != self.start_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")
                        or scope.get("end_exclusive_utc") != self.end_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")):
                    errors["configuration"] = "Configuration interval must match definition fields."
        _reject_evidence_changes(self, ("authority_id", "version", "start_utc", "end_utc", "primary_count",
                                       "minimum_stations", "configuration", "configuration_sha256"), errors)
        if errors:
            raise ValidationError(errors)


class WeatherProxyMembership(models.Model):
    definition = models.ForeignKey(WeatherProxyDefinition, on_delete=models.PROTECT)
    station = models.ForeignKey(WeatherStation, on_delete=models.PROTECT)
    homr_artifact = models.ForeignKey(SourceArtifact, on_delete=models.PROTECT)
    icao = models.CharField(max_length=4)
    ordinal = models.PositiveSmallIntegerField()
    fixed_weight_units = models.PositiveSmallIntegerField()
    mapping_evidence = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["definition", "station"], name="proxy_member_station_unique"),
            models.UniqueConstraint(fields=["definition", "icao"], name="proxy_member_icao_unique"),
            models.UniqueConstraint(fields=["definition", "ordinal"], name="proxy_member_ordinal_unique"),
            models.CheckConstraint(condition=models.Q(ordinal__gt=0, fixed_weight_units__gt=0), name="proxy_member_positive"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _object(self.mapping_evidence, "mapping_evidence", errors)
        definition, station, artifact = (_related(self, field) for field in ("definition", "station", "homr_artifact"))
        if self.fixed_weight_units != 1:
            errors["fixed_weight_units"] = "The approved primary weights are equal unit weights."
        if definition is not None and isinstance(definition.configuration, dict):
            members = definition.configuration.get("memberships", [])
            expected = next((m for m in members if isinstance(m, dict) and m.get("icao") == self.icao), None) if isinstance(members, list) else None
            if (expected is None or station is not None and expected.get("ghcnh_id") != station.ghcnh_id
                    or expected.get("ordinal") != self.ordinal or expected.get("fixed_weight_units") != self.fixed_weight_units
                    or expected.get("mapping_evidence") != self.mapping_evidence):
                errors["mapping_evidence"] = "Membership must match the versioned mapping definition."
        if artifact is not None and isinstance(self.mapping_evidence, dict):
            if self.mapping_evidence.get("original") != {"sha256": artifact.sha256, "byte_size": artifact.byte_size}:
                errors["homr_artifact"] = "Reference the exact original HOMR response artifact."
        _reject_evidence_changes(self, ("definition_id", "station_id", "homr_artifact_id", "icao", "ordinal",
                                       "fixed_weight_units", "mapping_evidence"), errors)
        if errors:
            raise ValidationError(errors)


class WeatherProxyRun(models.Model):
    definition = models.ForeignKey(WeatherProxyDefinition, on_delete=models.PROTECT)
    input_evidence = models.JSONField()
    input_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    algorithm_version = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    summary = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["definition", "input_sha256"], name="proxy_run_input_unique"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        _digest(self.input_evidence, self.input_sha256, "input_evidence", errors)
        _object(self.summary, "summary", errors)
        _require_aware(self.created_at, "created_at", errors)
        _require_text(self.algorithm_version, "algorithm_version", errors, identifier=True)
        definition = _related(self, "definition")
        if definition is not None and isinstance(self.input_evidence, dict):
            if (self.input_evidence.get("definition_sha256") != definition.configuration_sha256
                    or self.input_evidence.get("definition_id") != definition.pk
                    or self.input_evidence.get("scope") != definition.configuration.get("scope")
                    or self.input_evidence.get("algorithm_version") != self.algorithm_version
                    or self.algorithm_version != definition.configuration.get("algorithm_version")):
                errors["input_evidence"] = "Run identity must agree with its definition and algorithm."
        _reject_evidence_changes(self, ("definition_id", "input_evidence", "input_sha256", "algorithm_version",
                                       "created_at", "summary"), errors)
        if errors:
            raise ValidationError(errors)


class StationHour(models.Model):
    run = models.ForeignKey(WeatherProxyRun, on_delete=models.PROTECT)
    station = models.ForeignKey(WeatherStation, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    review_decision = models.ForeignKey(WeatherSelectionDecision, on_delete=models.PROTECT)
    candidate = models.ForeignKey(WeatherObservation, on_delete=models.PROTECT, null=True, blank=True)
    outcome = models.CharField(max_length=12, choices=[("selected", "Selected"), ("excluded", "Excluded")])
    exclusion_reasons = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "station", "authority_hour"], name="station_hour_run_unique"),
            models.CheckConstraint(condition=(models.Q(outcome="selected", candidate__isnull=False)
                | models.Q(outcome="excluded", candidate__isnull=True)), name="station_hour_pointer_shape"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        run, hour, decision, candidate = (_related(self, field) for field in ("run", "authority_hour", "review_decision", "candidate"))
        _slot_scope(run, hour, errors)
        if run is not None and not WeatherProxyMembership.objects.filter(definition_id=run.definition_id, station_id=self.station_id).exists():
            errors["station"] = "Station is not a primary in this run's definition."
        if decision is not None and (decision.station_id != self.station_id
                or hour is not None and decision.interval_start_utc != hour.interval_start_utc
                or decision.outcome != self.outcome or decision.candidate_id != self.candidate_id):
            errors["review_decision"] = "Station/hour, outcome and candidate must match the retained review."
        if candidate is not None and (candidate.station_id != self.station_id or hour is not None and not
                hour.interval_start_utc <= candidate.observed_at_utc < hour.interval_start_utc + timedelta(hours=1)):
            errors["candidate"] = "Candidate must identify this station's in-hour point."
        reasons = self.exclusion_reasons
        if (not isinstance(reasons, list) or any(not isinstance(v, str) or not v for v in reasons)
                or self.outcome == "selected" and reasons != [] or self.outcome == "excluded" and not reasons):
            errors["exclusion_reasons"] = "Selected slots have no reasons; excluded slots retain nonblank reasons."
        _reject_evidence_changes(self, ("run_id", "station_id", "authority_hour_id", "review_decision_id",
                                       "candidate_id", "outcome", "exclusion_reasons"), errors)
        if errors:
            raise ValidationError(errors)


class AuthorityWeatherHour(models.Model):
    run = models.ForeignKey(WeatherProxyRun, on_delete=models.PROTECT)
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    contributor_count = models.PositiveSmallIntegerField()
    temperature_numerator = models.BigIntegerField(null=True, blank=True)
    temperature_denominator = models.PositiveSmallIntegerField(null=True, blank=True)
    exclusion_reason = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "authority_hour"], name="authority_weather_run_unique"),
            models.CheckConstraint(condition=models.Q(contributor_count__lte=4), name="proxy_contributor_count_max"),
            models.CheckConstraint(condition=(
                models.Q(contributor_count__gte=2, temperature_numerator__isnull=False,
                         temperature_denominator__isnull=False, temperature_denominator__gt=0, exclusion_reason="")
                | models.Q(contributor_count__lte=3, temperature_numerator__isnull=True,
                           temperature_denominator__isnull=True, exclusion_reason="insufficient_primaries")
            ), name="authority_weather_value_shape"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        run = _related(self, "run")
        _slot_scope(run, _related(self, "authority_hour"), errors)
        definition = _related(run, "definition") if run is not None else None
        if definition is not None and type(self.contributor_count) is int:
            if self.contributor_count > definition.primary_count:
                errors["contributor_count"] = (
                    f"Contributor count exceeds primary station count ({definition.primary_count})."
                )
            elif self.contributor_count >= definition.minimum_stations:
                if self.temperature_numerator is None or self.temperature_denominator != 10 * self.contributor_count:
                    errors["temperature_denominator"] = (
                        "Celsius denominator must be ten times the contributor count."
                    )
                if self.exclusion_reason != "":
                    errors["exclusion_reason"] = "Valid proxy hours must have an empty exclusion reason."
            else:
                if self.temperature_numerator is not None or self.temperature_denominator is not None:
                    errors["temperature_denominator"] = "Insufficient primaries cannot store a numeric proxy value."
                if self.exclusion_reason != "insufficient_primaries":
                    errors["exclusion_reason"] = "Insufficient primaries must record exclusion_reason='insufficient_primaries'."
        elif type(self.contributor_count) is int and self.temperature_numerator is not None:
            if self.temperature_denominator != 10 * self.contributor_count:
                errors["temperature_denominator"] = "Celsius denominator must be ten times the contributor count."
        _reject_evidence_changes(self, ("run_id", "authority_hour_id", "contributor_count", "temperature_numerator",
                                       "temperature_denominator", "exclusion_reason"), errors)
        if errors:
            raise ValidationError(errors)

    @property
    def temperature_c(self):
        if self.temperature_numerator is None:
            return None
        return Fraction(self.temperature_numerator, self.temperature_denominator)


class WeatherContributor(models.Model):
    authority_weather_hour = models.ForeignKey(AuthorityWeatherHour, on_delete=models.PROTECT)
    station_hour = models.ForeignKey(StationHour, on_delete=models.PROTECT)
    effective_weight_numerator = models.PositiveSmallIntegerField(null=True, blank=True)
    effective_weight_denominator = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["authority_weather_hour", "station_hour"], name="weather_contributor_unique"),
            models.CheckConstraint(condition=(
                models.Q(effective_weight_numerator__isnull=True, effective_weight_denominator__isnull=True)
                | models.Q(effective_weight_numerator__isnull=False, effective_weight_denominator__isnull=False,
                           effective_weight_numerator__gt=0, effective_weight_denominator__gt=0)
            ), name="weather_contributor_weight_shape"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        result, slot = (_related(self, field) for field in ("authority_weather_hour", "station_hour"))
        if result is not None and slot is not None:
            if (result.run_id != slot.run_id or result.authority_hour_id != slot.authority_hour_id
                    or slot.outcome != "selected" or slot.candidate_id is None):
                errors["station_hour"] = "Contributor must be a selected station point from the same run/hour."
            expected = (1, result.contributor_count) if result.temperature_numerator is not None else (None, None)
            if (self.effective_weight_numerator, self.effective_weight_denominator) != expected:
                errors["effective_weight_denominator"] = "Use exact equal weights, or NULL when the proxy is missing."
        _reject_evidence_changes(self, ("authority_weather_hour_id", "station_hour_id", "effective_weight_numerator",
                                       "effective_weight_denominator"), errors)
        if errors:
            raise ValidationError(errors)
