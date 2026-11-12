"""Authority/hour identities governed by ADRs 0005, 0006 and 0007."""

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.timezone import is_naive


class Authority(models.Model):
    class Code(models.TextChoices):
        SWPP = "SWPP", "Southwest Power Pool"
        MISO = "MISO", "Midcontinent Independent System Operator"
        ERCO = "ERCO", "Electric Reliability Council of Texas"

    class OperatingClock(models.TextChoices):
        CENTRAL = "America/Chicago", "Central (with daylight saving time)"
        FIXED_EST = "UTC-05:00", "Fixed EST (UTC-05:00)"

    code = models.CharField(max_length=4, unique=True, choices=Code.choices)
    name = models.CharField(max_length=120)
    operating_clock = models.CharField(
        max_length=32, choices=OperatingClock.choices
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        code__in=["SWPP", "ERCO"],
                        operating_clock="America/Chicago",
                    )
                    | models.Q(code="MISO", operating_clock="UTC-05:00")
                ),
                name="authority_code_clock_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if self.code not in self.Code.values:
            return  # Field choices report unsupported authority codes.
        expected_clock = (
            self.OperatingClock.FIXED_EST
            if self.code == self.Code.MISO
            else self.OperatingClock.CENTRAL
        )
        if self.operating_clock != expected_clock:
            raise ValidationError(
                {"operating_clock": f"{self.code} requires {expected_clock}."}
            )

    @property
    def operating_timezone(self):
        if self.operating_clock == self.OperatingClock.CENTRAL:
            return ZoneInfo("America/Chicago")
        if self.operating_clock == self.OperatingClock.FIXED_EST:
            return timezone(timedelta(hours=-5))
        raise ValueError(f"Unsupported operating clock: {self.operating_clock}")

    def __str__(self):
        return f"{self.code} — {self.name}"


class AuthorityHour(models.Model):
    """An expected interval, independently of any observed value or coverage."""

    authority = models.ForeignKey(Authority, on_delete=models.PROTECT)
    interval_start_utc = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["authority", "interval_start_utc"],
                name="authority_hour_unique_utc",
            ),
        ]

    def clean(self):
        super().clean()
        instant = self.interval_start_utc
        if not isinstance(instant, datetime):
            return  # Field validation handles missing/unparseable values.
        if is_naive(instant):
            raise ValidationError(
                {"interval_start_utc": "Use a timezone-aware interval start."}
            )
        utc_start = instant.astimezone(UTC)
        if utc_start.minute or utc_start.second or utc_start.microsecond:
            raise ValidationError(
                {"interval_start_utc": "Interval start must be a whole UTC hour."}
            )

    def __str__(self):
        return f"{self.authority.code} — {self.interval_start_utc.isoformat()}"
