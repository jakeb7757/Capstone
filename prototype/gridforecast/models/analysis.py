"""Immutable reliability results, normalized hourly rows, and selected inputs (ADRs 0037, 0057)."""

from datetime import UTC, datetime
from fractions import Fraction

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.demand_quality import DEMAND_ANOMALY_REASONS
from gridforecast.ingestion.identity import configuration_identity
from .authorities import Authority, AuthorityHour
from .electricity import DemandObservation, PublishedForecastObservation
from .provenance import _reject_evidence_changes, sha256_validator
from .revisions import SelectionDecision
from .weather_proxies import AuthorityWeatherHour, WeatherProxyRun


ANALYSIS_SEASONS = ("winter", "spring", "summer", "fall")
TEMP_REGIMES = ("freezing", "cool", "mild", "warm", "hot", "missing")
MONTH_TO_SEASON = {
    1: "winter", 2: "winter", 12: "winter",
    3: "spring", 4: "spring", 5: "spring",
    6: "summer", 7: "summer", 8: "summer",
    9: "fall", 10: "fall", 11: "fall",
}


def classify_hour_calendar(interval_start_utc, authority):
    """Derive canonical UTC month, meteorological season, and ADR-0007 operating clock fields."""
    utc_dt = interval_start_utc.astimezone(UTC)
    local_dt = utc_dt.astimezone(authority.operating_timezone)
    return {
        "utc_month": f"{utc_dt.year:04d}-{utc_dt.month:02d}",
        "season": MONTH_TO_SEASON[utc_dt.month],
        "local_date": local_dt.date(),
        "local_hour": local_dt.hour,
        "local_fold": local_dt.fold,
    }


def classify_temp_regime(temperature_numerator, temperature_denominator):
    """Classify exact rational Celsius temperature using 0 C and ADR-0004's 18 C anchor."""
    if temperature_numerator is None:
        return "missing"
    temp_c = Fraction(temperature_numerator, temperature_denominator)
    if temp_c < 0:
        return "freezing"
    if temp_c < 10:
        return "cool"
    if temp_c < 18:
        return "mild"
    if temp_c < 28:
        return "warm"
    return "hot"


def _related(instance, field):
    try:
        return getattr(instance, field)
    except ObjectDoesNotExist:
        return None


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
        from gridforecast.study_reliability import AnalysisError, validate_study_analysis_evidence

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
                validate_study_analysis_evidence(self)
            except AnalysisError as error:
                errors["input_evidence"] = f"{error.code}: {error}"
        if errors:
            raise ValidationError(errors)


class AnalysisHour(models.Model):
    """Normalized immutable hourly reliability row for full-study SQL filtering (ADR-0057)."""

    run = models.ForeignKey(AnalysisRun, on_delete=models.PROTECT, related_name="hourly_rows")
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    interval_start_utc = models.DateTimeField()
    utc_month = models.CharField(max_length=7)
    local_date = models.DateField()
    local_hour = models.PositiveSmallIntegerField()
    local_fold = models.PositiveSmallIntegerField()
    season = models.CharField(max_length=12, choices=[(s, s) for s in ANALYSIS_SEASONS])
    demand_observation = models.ForeignKey(
        DemandObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    forecast_observation = models.ForeignKey(
        PublishedForecastObservation, on_delete=models.PROTECT, null=True, blank=True,
    )
    demand_decision = models.ForeignKey(
        SelectionDecision, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    forecast_decision = models.ForeignKey(
        SelectionDecision, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    actual_mw = models.BigIntegerField(null=True, blank=True)
    forecast_mw = models.BigIntegerField(null=True, blank=True)
    error_mw = models.BigIntegerField(null=True, blank=True)
    absolute_error_mw = models.BigIntegerField(null=True, blank=True)
    paired = models.BooleanField()
    exclusion_reasons = models.JSONField(default=list, blank=True)
    demand_anomaly_flagged = models.BooleanField(default=False)
    demand_anomaly_reasons = models.JSONField(default=list, blank=True)
    authority_weather_hour = models.ForeignKey(AuthorityWeatherHour, on_delete=models.PROTECT)
    temperature_numerator = models.BigIntegerField(null=True, blank=True)
    temperature_denominator = models.PositiveSmallIntegerField(null=True, blank=True)
    weather_contributor_count = models.PositiveSmallIntegerField()
    weather_matched = models.BooleanField()
    temp_regime = models.CharField(max_length=16, choices=[(r, r) for r in TEMP_REGIMES])

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "authority_hour"], name="analysis_hour_run_hour_unique"),
            models.UniqueConstraint(fields=["run", "interval_start_utc"], name="analysis_hour_run_utc_unique"),
            models.CheckConstraint(
                condition=models.Q(local_hour__lte=23, local_fold__lte=1),
                name="analysis_hour_local_clock_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(season__in=ANALYSIS_SEASONS),
                name="analysis_hour_season_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(temp_regime__in=TEMP_REGIMES),
                name="analysis_hour_temp_regime_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        paired=True,
                        actual_mw__isnull=False,
                        forecast_mw__isnull=False,
                        error_mw__isnull=False,
                        absolute_error_mw__isnull=False,
                        absolute_error_mw__gte=0,
                        demand_observation__isnull=False,
                        forecast_observation__isnull=False,
                        demand_decision__isnull=False,
                        forecast_decision__isnull=False,
                    )
                    | models.Q(
                        paired=False,
                        error_mw__isnull=True,
                        absolute_error_mw__isnull=True,
                        weather_matched=False,
                    )
                ),
                name="analysis_hour_paired_shape",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(
                            temperature_numerator__isnull=False,
                            temperature_denominator__isnull=False,
                            temperature_denominator__gt=0,
                        )
                        & ~models.Q(temp_regime="missing")
                    )
                    | models.Q(
                        temperature_numerator__isnull=True,
                        temperature_denominator__isnull=True,
                        temp_regime="missing",
                        weather_matched=False,
                    )
                ),
                name="analysis_hour_weather_shape",
            ),
            models.CheckConstraint(
                condition=models.Q(weather_matched=False) | models.Q(paired=True, temperature_numerator__isnull=False),
                name="analysis_hour_weather_matched_requires_pair",
            ),
            models.CheckConstraint(
                condition=models.Q(demand_anomaly_flagged=False) | models.Q(demand_observation__isnull=False),
                name="analysis_hour_demand_anomaly_requires_demand",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "utc_month"], name="ah_run_month_idx"),
            models.Index(fields=["run", "season"], name="ah_run_season_idx"),
            models.Index(fields=["run", "local_hour"], name="ah_run_local_hour_idx"),
            models.Index(fields=["run", "temp_regime"], name="ah_run_temp_regime_idx"),
            models.Index(fields=["run", "paired", "absolute_error_mw"], name="ah_run_paired_abs_err_idx"),
            models.Index(
                fields=["run", "paired", "demand_anomaly_flagged", "absolute_error_mw"],
                name="ah_run_paired_anom_err_idx",
            ),
        ]

    @property
    def temperature_c(self):
        if self.temperature_numerator is None:
            return None
        return Fraction(self.temperature_numerator, self.temperature_denominator)

    def clean(self):
        super().clean()
        errors = {}
        instant = self.interval_start_utc
        usable_instant = isinstance(instant, datetime) and not is_naive(instant)
        if not usable_instant:
            errors["interval_start_utc"] = "Use a timezone-aware datetime."
        else:
            utc_instant = instant.astimezone(UTC)
            if utc_instant.minute or utc_instant.second or utc_instant.microsecond:
                errors["interval_start_utc"] = "Interval start must be a whole UTC hour."
                usable_instant = False

        run = _related(self, "run")
        hour = _related(self, "authority_hour")
        weather_hour = _related(self, "authority_weather_hour")
        demand_obs = _related(self, "demand_observation")
        forecast_obs = _related(self, "forecast_observation")
        demand_dec = _related(self, "demand_decision")
        forecast_dec = _related(self, "forecast_decision")

        if run is not None and hour is not None:
            if hour.authority_id != run.authority_id:
                errors["authority_hour"] = "Authority hour must match the run authority."
            if usable_instant:
                utc_instant = self.interval_start_utc.astimezone(UTC)
                if hour.interval_start_utc != utc_instant:
                    errors["interval_start_utc"] = "Timestamp must match the linked authority hour."
                if not run.start_utc <= utc_instant < run.end_utc:
                    errors["interval_start_utc"] = "Timestamp falls outside the analysis run window."
                cal = classify_hour_calendar(utc_instant, run.authority)
                for field in ("utc_month", "season", "local_date", "local_hour", "local_fold"):
                    if getattr(self, field) != cal[field]:
                        errors[field] = f"{field} disagrees with canonical operating-clock derivation."

        if run is not None and weather_hour is not None:
            if weather_hour.run_id != run.weather_proxy_run_id or weather_hour.authority_hour_id != self.authority_hour_id:
                errors["authority_weather_hour"] = "Weather hour must belong to the run's proxy graph and hour."
            if (
                self.temperature_numerator != weather_hour.temperature_numerator
                or self.temperature_denominator != weather_hour.temperature_denominator
                or self.weather_contributor_count != weather_hour.contributor_count
            ):
                errors["authority_weather_hour"] = "Stored weather fields disagree with the linked weather proxy."

        if (self.temperature_numerator is None) != (self.temperature_denominator is None):
            errors["temperature_denominator"] = "Temperature numerator and denominator must both be set or both be null."
        elif self.temperature_denominator is not None and self.temperature_denominator <= 0:
            errors["temperature_denominator"] = "Temperature denominator must be positive."
        else:
            expected_regime = classify_temp_regime(self.temperature_numerator, self.temperature_denominator)
            if self.temp_regime != expected_regime:
                errors["temp_regime"] = "Temperature regime disagrees with exact proxy temperature."

        if (self.actual_mw is None) != (self.demand_observation_id is None):
            errors["actual_mw"] = "Actual MW and demand observation must both be present or both be null."
        if demand_obs is not None:
            if (
                demand_obs.authority_hour_id != self.authority_hour_id
                or demand_obs.value_mw != self.actual_mw
                or demand_obs.series.product != "D"
                or (run is not None and demand_obs.series.authority_id != run.authority_id)
            ):
                errors["demand_observation"] = "Demand observation must match authority, hour, and actual MW."
            if self.demand_decision_id is None:
                errors["demand_decision"] = "Selected demand observation requires its selection decision."
        if demand_dec is not None and (
            demand_dec.authority_hour_id != self.authority_hour_id
            or demand_dec.series.product != "D"
            or (run is not None and demand_dec.series.authority_id != run.authority_id)
        ):
            errors["demand_decision"] = "Demand decision must belong to this authority and hour."

        if (self.forecast_mw is None) != (self.forecast_observation_id is None):
            errors["forecast_mw"] = "Forecast MW and forecast observation must both be present or both be null."
        if forecast_obs is not None:
            if (
                forecast_obs.authority_hour_id != self.authority_hour_id
                or forecast_obs.value_mw != self.forecast_mw
                or forecast_obs.series.product != "DF"
                or (run is not None and forecast_obs.series.authority_id != run.authority_id)
            ):
                errors["forecast_observation"] = "Forecast observation must match authority, hour, and forecast MW."
            if self.forecast_decision_id is None:
                errors["forecast_decision"] = "Selected forecast observation requires its selection decision."
        if forecast_dec is not None and (
            forecast_dec.authority_hour_id != self.authority_hour_id
            or forecast_dec.series.product != "DF"
            or (run is not None and forecast_dec.series.authority_id != run.authority_id)
        ):
            errors["forecast_decision"] = "Forecast decision must belong to this authority and hour."

        if self.paired:
            if (
                self.actual_mw is None or self.forecast_mw is None
                or self.demand_observation_id is None or self.forecast_observation_id is None
                or self.demand_decision_id is None or self.forecast_decision_id is None
            ):
                errors["paired"] = "Paired hours require eligible demand and forecast selections."
            else:
                expected_err = self.forecast_mw - self.actual_mw
                if self.error_mw != expected_err or self.absolute_error_mw != abs(expected_err):
                    errors["error_mw"] = "Paired error values disagree with forecast minus actual."
            if self.exclusion_reasons != []:
                errors["exclusion_reasons"] = "Paired hours must not carry exclusion reasons."
        else:
            if self.error_mw is not None or self.absolute_error_mw is not None:
                errors["error_mw"] = "Excluded hours cannot retain numeric errors."
            if self.weather_matched:
                errors["weather_matched"] = "Excluded hours cannot be weather matched."
            if (
                not isinstance(self.exclusion_reasons, list)
                or not self.exclusion_reasons
                or any(not isinstance(r, str) or not r.strip() for r in self.exclusion_reasons)
            ):
                errors["exclusion_reasons"] = "Excluded hours must retain non-empty exclusion reasons."

        expected_weather_matched = bool(self.paired) and self.temperature_numerator is not None
        if self.weather_matched != expected_weather_matched:
            errors["weather_matched"] = "weather_matched must equal (paired and valid temperature proxy)."

        if (
            not isinstance(self.demand_anomaly_reasons, list)
            or any(not isinstance(r, str) or r not in DEMAND_ANOMALY_REASONS for r in self.demand_anomaly_reasons)
            or len(set(self.demand_anomaly_reasons)) != len(self.demand_anomaly_reasons)
            or self.demand_anomaly_reasons != sorted(self.demand_anomaly_reasons)
        ):
            errors["demand_anomaly_reasons"] = "Demand anomaly reasons must be a sorted list of unique allowed tokens."
        elif bool(self.demand_anomaly_flagged) != bool(self.demand_anomaly_reasons):
            errors["demand_anomaly_flagged"] = "demand_anomaly_flagged must match whether demand_anomaly_reasons is non-empty."
        if self.demand_anomaly_flagged and self.demand_observation_id is None:
            errors["demand_anomaly_flagged"] = "Demand anomaly flags require a selected demand observation."

        _reject_evidence_changes(
            self,
            (
                "run_id", "authority_hour_id", "interval_start_utc", "utc_month", "local_date",
                "local_hour", "local_fold", "season",
                "demand_observation_id", "forecast_observation_id",
                "demand_decision_id", "forecast_decision_id",
                "actual_mw", "forecast_mw", "error_mw", "absolute_error_mw",
                "paired", "exclusion_reasons",
                "demand_anomaly_flagged", "demand_anomaly_reasons",
                "authority_weather_hour_id",
                "temperature_numerator", "temperature_denominator",
                "weather_contributor_count", "weather_matched", "temp_regime",
            ),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"AnalysisRun {self.run_id} — {self.interval_start_utc.isoformat()}"
