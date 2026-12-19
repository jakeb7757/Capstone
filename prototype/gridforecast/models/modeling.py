"""Immutable Phase 4 modeling, constituent availability ledger, and prediction models (ADRs 0058, 0060, 0061)."""

from datetime import UTC, datetime, timedelta
import math

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.utils.timezone import is_naive

from gridforecast.ingestion.identity import configuration_identity
from .analysis import classify_hour_calendar
from .authorities import Authority, AuthorityHour
from .provenance import _reject_evidence_changes, _require_text, sha256_validator
from .weather_proxies import WeatherProxyRun


EXPERIMENT_LABEL = "retrospective_under_availability_assumptions"
MODEL_PARTITIONS = ("train", "validation", "holdout")
EVALUATION_PARTITIONS = ("validation", "holdout")
LINEAR_RAW_COMPARATORS = ("ols_lagged", "ridge_lagged", "huber_lagged")
RESIDUAL_DELTA_COMPARATORS = ("quantile_delta_lagged", "hist_gbr_delta_lagged")
PARAMETRIC_COMPARATORS = (*LINEAR_RAW_COMPARATORS, *RESIDUAL_DELTA_COMPARATORS)
MODEL_COMPARATORS = (*PARAMETRIC_COMPARATORS, "seasonal_naive_168h")
GRID_DELAY_HOURS = 48
WEATHER_DELAY_HOURS = 24


def _related(instance, field):
    try:
        return getattr(instance, field)
    except ObjectDoesNotExist:
        return None


def _is_whole_utc_hour(value):
    if not isinstance(value, datetime) or is_naive(value):
        return False
    utc_val = value.astimezone(UTC)
    return utc_val.minute == 0 and utc_val.second == 0 and utc_val.microsecond == 0


def _validate_whole_utc_hour(value, field, errors):
    if not isinstance(value, datetime) or is_naive(value):
        errors[field] = "Use a timezone-aware datetime."
        return False
    if not _is_whole_utc_hour(value):
        errors[field] = "Timestamp must align on a whole UTC hour."
        return False
    return True


def _validate_aware_datetime(value, field, errors):
    if not isinstance(value, datetime) or is_naive(value):
        errors[field] = "Use a timezone-aware datetime."
        return False
    return True


class ModelRun(models.Model):
    """Immutable per-authority fixed-fit parametric and baseline evaluation run (ADRs 0004/0011/0019/0058/0060/0061)."""

    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    weather_proxy_run = models.ForeignKey(WeatherProxyRun, on_delete=models.PROTECT)
    start_utc = models.DateTimeField()
    end_utc = models.DateTimeField()
    fit_cutoff_utc = models.DateTimeField()
    algorithm_version = models.CharField(max_length=64)
    experiment_label = models.CharField(
        max_length=64,
        default=EXPERIMENT_LABEL,
        choices=[(EXPERIMENT_LABEL, "Retrospective under availability assumptions")],
    )
    configuration = models.JSONField()
    configuration_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    input_evidence = models.JSONField()
    input_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    preprocessing = models.JSONField()
    coefficients = models.JSONField()
    results = models.JSONField()
    result_sha256 = models.CharField(max_length=64, validators=[sha256_validator])
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_utc__gt=models.F("start_utc")),
                name="model_run_interval",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(fit_cutoff_utc__gte=models.F("start_utc"))
                    & models.Q(fit_cutoff_utc__lte=models.F("end_utc"))
                ),
                name="model_run_fit_cutoff_within_window",
            ),
            models.CheckConstraint(
                condition=models.Q(experiment_label=EXPERIMENT_LABEL),
                name="model_run_experiment_label_valid",
            ),
            models.UniqueConstraint(
                fields=["configuration_sha256", "input_sha256"],
                name="model_run_input_unique",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        start_ok = _validate_whole_utc_hour(self.start_utc, "start_utc", errors)
        end_ok = _validate_whole_utc_hour(self.end_utc, "end_utc", errors)
        cutoff_ok = _validate_whole_utc_hour(self.fit_cutoff_utc, "fit_cutoff_utc", errors)
        _validate_aware_datetime(self.created_at, "created_at", errors)

        if start_ok and end_ok:
            if self.end_utc <= self.start_utc:
                errors["end_utc"] = "Model run requires end_utc > start_utc."
            elif cutoff_ok and not (self.start_utc <= self.fit_cutoff_utc <= self.end_utc):
                errors["fit_cutoff_utc"] = "Fit cutoff must fall within [start_utc, end_utc]."

        _require_text(self.algorithm_version, "algorithm_version", errors, identifier=True)
        if self.experiment_label != EXPERIMENT_LABEL:
            errors["experiment_label"] = f"experiment_label must equal {EXPERIMENT_LABEL!r}."

        for field, digest_field in (
            ("configuration", "configuration_sha256"),
            ("input_evidence", "input_sha256"),
            ("results", "result_sha256"),
        ):
            try:
                expected = configuration_identity(getattr(self, field))[1]
            except (ValueError, TypeError) as error:
                errors[field] = str(error)
            else:
                if expected != getattr(self, digest_field):
                    errors[digest_field] = "Digest must match the complete retained JSON object."

        for field in ("preprocessing", "coefficients"):
            try:
                configuration_identity(getattr(self, field))
            except (ValueError, TypeError) as error:
                errors[field] = str(error)

        weather_run = _related(self, "weather_proxy_run")
        if weather_run is not None and self.authority_id is not None:
            definition = _related(weather_run, "definition")
            if definition is not None and definition.authority_id != self.authority_id:
                errors["weather_proxy_run"] = "Weather proxy run must belong to the same authority."

        _reject_evidence_changes(
            self,
            (
                "authority_id", "weather_proxy_run_id", "start_utc", "end_utc", "fit_cutoff_utc",
                "algorithm_version", "experiment_label",
                "configuration", "configuration_sha256",
                "input_evidence", "input_sha256",
                "preprocessing", "coefficients",
                "results", "result_sha256", "created_at",
            ),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"ModelRun {self.authority.code} ({self.algorithm_version})"


class AvailabilityCheck(models.Model):
    """Normalized immutable constituent-level availability ledger row per target hour (ADR-0010/0058)."""

    run = models.ForeignKey(ModelRun, on_delete=models.PROTECT, related_name="availability_checks")
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    interval_start_utc = models.DateTimeField()
    partition = models.CharField(max_length=16, choices=[(p, p) for p in MODEL_PARTITIONS])
    local_date = models.DateField()
    local_hour = models.PositiveSmallIntegerField()
    local_fold = models.PositiveSmallIntegerField()
    origin_utc = models.DateTimeField()
    target_label_available_at_utc = models.DateTimeField()
    latest_grid_available_at_utc = models.DateTimeField(null=True, blank=True)
    latest_weather_observed_at_utc = models.DateTimeField(null=True, blank=True)
    latest_weather_available_at_utc = models.DateTimeField(null=True, blank=True)
    grid_delay_hours = models.PositiveSmallIntegerField(default=GRID_DELAY_HOURS)
    weather_delay_hours = models.PositiveSmallIntegerField(default=WEATHER_DELAY_HOURS)
    structural_eligible = models.BooleanField()
    target_demand_present = models.BooleanField()
    baseline_eligible = models.BooleanField()
    ols_feature_eligible = models.BooleanField()
    demand_quality_eligible = models.BooleanField(default=True)
    common_eligible = models.BooleanField()
    rejection_reasons = models.JSONField(default=list, blank=True)
    constituent_summary = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["run", "authority_hour"],
                name="avail_check_run_hour_unique",
            ),
            models.UniqueConstraint(
                fields=["run", "interval_start_utc"],
                name="avail_check_run_utc_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(partition__in=MODEL_PARTITIONS),
                name="avail_check_partition_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(local_hour__lte=23, local_fold__lte=1),
                name="avail_check_local_clock_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(grid_delay_hours=GRID_DELAY_HOURS, weather_delay_hours=WEATHER_DELAY_HOURS),
                name="avail_check_delays_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        common_eligible=True,
                        structural_eligible=True,
                        target_demand_present=True,
                        baseline_eligible=True,
                        ols_feature_eligible=True,
                        demand_quality_eligible=True,
                        latest_grid_available_at_utc__isnull=False,
                        latest_weather_observed_at_utc__isnull=False,
                        latest_weather_available_at_utc__isnull=False,
                    )
                    | models.Q(common_eligible=False)
                ),
                name="avail_check_common_eligible_shape",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        latest_weather_observed_at_utc__isnull=True,
                        latest_weather_available_at_utc__isnull=True,
                    )
                    | models.Q(
                        latest_weather_observed_at_utc__isnull=False,
                        latest_weather_available_at_utc__isnull=False,
                    )
                ),
                name="avail_check_weather_timestamps_paired",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "partition"], name="ac_run_partition_idx"),
            models.Index(fields=["run", "local_date"], name="ac_run_local_date_idx"),
            models.Index(fields=["run", "common_eligible"], name="ac_run_common_elig_idx"),
        ]

    def clean(self):
        super().clean()
        from gridforecast.availability import prediction_origin_utc

        errors = {}
        instant_ok = _validate_whole_utc_hour(self.interval_start_utc, "interval_start_utc", errors)
        origin_ok = _validate_whole_utc_hour(self.origin_utc, "origin_utc", errors)
        label_ok = _validate_whole_utc_hour(
            self.target_label_available_at_utc, "target_label_available_at_utc", errors
        )

        if self.latest_grid_available_at_utc is not None:
            _validate_aware_datetime(self.latest_grid_available_at_utc, "latest_grid_available_at_utc", errors)
        if (self.latest_weather_observed_at_utc is None) != (self.latest_weather_available_at_utc is None):
            errors["latest_weather_available_at_utc"] = (
                "Weather observed and available timestamps must both be set or both be null."
            )
        elif self.latest_weather_observed_at_utc is not None:
            w_obs_ok = _validate_aware_datetime(
                self.latest_weather_observed_at_utc, "latest_weather_observed_at_utc", errors
            )
            w_avail_ok = _validate_aware_datetime(
                self.latest_weather_available_at_utc, "latest_weather_available_at_utc", errors
            )
            if w_obs_ok and w_avail_ok:
                expected_w_avail = (
                    self.latest_weather_observed_at_utc.astimezone(UTC) + timedelta(hours=self.weather_delay_hours)
                )
                if self.latest_weather_available_at_utc.astimezone(UTC) != expected_w_avail:
                    errors["latest_weather_available_at_utc"] = (
                        "Weather availability timestamp must equal observed_at_utc + weather_delay_hours."
                    )

        if self.partition not in MODEL_PARTITIONS:
            errors["partition"] = f"Partition must be one of {MODEL_PARTITIONS}."
        if self.grid_delay_hours != GRID_DELAY_HOURS:
            errors["grid_delay_hours"] = f"grid_delay_hours must equal {GRID_DELAY_HOURS}."
        if self.weather_delay_hours != WEATHER_DELAY_HOURS:
            errors["weather_delay_hours"] = f"weather_delay_hours must equal {WEATHER_DELAY_HOURS}."

        if instant_ok and label_ok:
            expected_label_avail = self.interval_start_utc.astimezone(UTC) + timedelta(hours=1 + self.grid_delay_hours)
            if self.target_label_available_at_utc.astimezone(UTC) != expected_label_avail:
                errors["target_label_available_at_utc"] = (
                    "Target label availability must equal interval_start_utc + 1h + grid_delay_hours."
                )

        run = _related(self, "run")
        hour = _related(self, "authority_hour")
        if run is not None and hour is not None:
            if hour.authority_id != run.authority_id:
                errors["authority_hour"] = "Authority hour must match the model run authority."
            if instant_ok:
                utc_instant = self.interval_start_utc.astimezone(UTC)
                if hour.interval_start_utc != utc_instant:
                    errors["interval_start_utc"] = "Timestamp must match the linked authority hour."
                if not run.start_utc <= utc_instant < run.end_utc:
                    errors["interval_start_utc"] = "Timestamp falls outside the model run window."
                cal = classify_hour_calendar(utc_instant, run.authority)
                for field in ("local_date", "local_hour", "local_fold"):
                    if getattr(self, field) != cal[field]:
                        errors[field] = f"{field} disagrees with canonical operating-clock derivation."
                if origin_ok:
                    expected_origin = prediction_origin_utc(utc_instant, run.authority)
                    if self.origin_utc.astimezone(UTC) != expected_origin:
                        errors["origin_utc"] = "Origin must equal preceding local operating-day noon in UTC."

        expected_common = bool(
            self.structural_eligible
            and self.target_demand_present
            and self.baseline_eligible
            and self.ols_feature_eligible
            and self.demand_quality_eligible
        )
        if self.common_eligible != expected_common:
            errors["common_eligible"] = "common_eligible must equal the conjunction of all five eligibility flags."

        if self.common_eligible:
            if self.rejection_reasons != []:
                errors["rejection_reasons"] = "Eligible hours must not carry rejection reasons."
            if origin_ok:
                origin_utc = self.origin_utc.astimezone(UTC)
                if (
                    self.latest_grid_available_at_utc is None
                    or self.latest_grid_available_at_utc.astimezone(UTC) > origin_utc
                ):
                    errors["latest_grid_available_at_utc"] = (
                        "Common-eligible rows require latest grid availability <= origin_utc."
                    )
                if (
                    self.latest_weather_available_at_utc is None
                    or self.latest_weather_available_at_utc.astimezone(UTC) > origin_utc
                ):
                    errors["latest_weather_available_at_utc"] = (
                        "Common-eligible rows require latest weather availability <= origin_utc."
                    )
        else:
            if (
                not isinstance(self.rejection_reasons, list)
                or not self.rejection_reasons
                or any(not isinstance(r, str) or not r.strip() for r in self.rejection_reasons)
            ):
                errors["rejection_reasons"] = "Ineligible hours must retain non-empty rejection reasons."

        try:
            configuration_identity(self.constituent_summary)
        except (ValueError, TypeError) as error:
            errors["constituent_summary"] = str(error)

        _reject_evidence_changes(
            self,
            (
                "run_id", "authority_hour_id", "interval_start_utc", "partition",
                "local_date", "local_hour", "local_fold", "origin_utc",
                "target_label_available_at_utc", "latest_grid_available_at_utc",
                "latest_weather_observed_at_utc", "latest_weather_available_at_utc",
                "grid_delay_hours", "weather_delay_hours",
                "structural_eligible", "target_demand_present",
                "baseline_eligible", "ols_feature_eligible", "demand_quality_eligible", "common_eligible",
                "rejection_reasons", "constituent_summary",
            ),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"AvailabilityCheck {self.run_id} — {self.interval_start_utc.isoformat()}"


class Prediction(models.Model):
    """Normalized immutable out-of-sample comparator prediction row (ADRs 0058, 0060, 0061)."""

    run = models.ForeignKey(ModelRun, on_delete=models.PROTECT, related_name="predictions")
    availability_check = models.ForeignKey(
        AvailabilityCheck, on_delete=models.PROTECT, related_name="predictions",
    )
    authority_hour = models.ForeignKey(AuthorityHour, on_delete=models.PROTECT)
    comparator = models.CharField(max_length=24, choices=[(c, c) for c in MODEL_COMPARATORS])
    interval_start_utc = models.DateTimeField()
    partition = models.CharField(max_length=16, choices=[(p, p) for p in EVALUATION_PARTITIONS])
    local_date = models.DateField()
    actual_mw = models.BigIntegerField()
    predicted_mw = models.FloatField()
    error_mw = models.FloatField()
    absolute_error_mw = models.FloatField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["run", "authority_hour", "comparator"],
                name="prediction_run_hour_comp_unique",
            ),
            models.UniqueConstraint(
                fields=["run", "interval_start_utc", "comparator"],
                name="prediction_run_utc_comp_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(comparator__in=MODEL_COMPARATORS),
                name="prediction_comparator_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(partition__in=EVALUATION_PARTITIONS),
                name="prediction_partition_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(absolute_error_mw__gte=0.0),
                name="prediction_abs_error_nonnegative",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "partition", "comparator"], name="pred_run_part_comp_idx"),
            models.Index(fields=["run", "comparator", "local_date"], name="pred_run_comp_date_idx"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        instant_ok = _validate_whole_utc_hour(self.interval_start_utc, "interval_start_utc", errors)

        if self.comparator not in MODEL_COMPARATORS:
            errors["comparator"] = f"Comparator must be one of {MODEL_COMPARATORS}."
        if self.partition not in EVALUATION_PARTITIONS:
            errors["partition"] = f"Prediction partition must be one of {EVALUATION_PARTITIONS}."

        run = _related(self, "run")
        check = _related(self, "availability_check")
        hour = _related(self, "authority_hour")

        if check is not None:
            if run is not None and check.run_id != run.pk:
                errors["availability_check"] = "Availability check must belong to the same model run."
            if hour is not None and check.authority_hour_id != hour.pk:
                errors["availability_check"] = "Availability check must match the linked authority hour."
            if instant_ok and check.interval_start_utc != self.interval_start_utc.astimezone(UTC):
                errors["interval_start_utc"] = "Timestamp must match the linked availability check."
            if check.partition != self.partition:
                errors["partition"] = "Partition must match the linked availability check."
            if check.local_date != self.local_date:
                errors["local_date"] = "local_date must match the linked availability check."
            if not check.common_eligible:
                errors["availability_check"] = "Predictions require a common_eligible availability check."
        if run is not None and hour is not None and hour.authority_id != run.authority_id:
            errors["authority_hour"] = "Authority hour must match the model run authority."

        numeric_ok = True
        for field in ("predicted_mw", "error_mw", "absolute_error_mw"):
            val = getattr(self, field)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                errors[field] = f"{field} must be a finite numeric value."
                numeric_ok = False
        if numeric_ok and self.actual_mw is not None:
            expected_err = float(self.predicted_mw) - float(self.actual_mw)
            if not math.isclose(float(self.error_mw), expected_err, rel_tol=1e-9, abs_tol=1e-6):
                errors["error_mw"] = "error_mw must equal predicted_mw - actual_mw."
            if float(self.absolute_error_mw) < 0.0 or not math.isclose(
                float(self.absolute_error_mw), abs(float(self.error_mw)), rel_tol=1e-9, abs_tol=1e-6
            ):
                errors["absolute_error_mw"] = "absolute_error_mw must equal abs(error_mw)."

        _reject_evidence_changes(
            self,
            (
                "run_id", "availability_check_id", "authority_hour_id", "comparator",
                "interval_start_utc", "partition", "local_date",
                "actual_mw", "predicted_mw", "error_mw", "absolute_error_mw",
            ),
            errors,
        )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Prediction {self.run_id} {self.comparator} — {self.interval_start_utc.isoformat()}"
