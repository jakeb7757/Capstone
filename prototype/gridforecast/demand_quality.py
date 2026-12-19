"""Deterministic post-selection reported-demand stale-run and outlier detection (ADR-0064)."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from fractions import Fraction


DEMAND_QUALITY_POLICY = "stale-run-6h-tukey-3iqr-nonpositive-v1"
DEFAULT_MIN_STALE_RUN_HOURS = 6
TUKEY_EXTREME_MULTIPLIER = 3
DEMAND_ANOMALY_REASONS = ("demand_outlier", "demand_stale_run")


def _iso_z(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _fraction_dict(value: Fraction) -> dict[str, int]:
    return {"numerator": int(value.numerator), "denominator": int(value.denominator)}


def exact_linear_quartile(sorted_values: Sequence[int], q: Fraction) -> Fraction:
    """Compute exact type-7 linear-interpolated quantile over non-empty ascending integers."""
    if not sorted_values:
        raise ValueError("Cannot compute quartile of an empty sequence.")
    count = len(sorted_values)
    if count == 1:
        return Fraction(sorted_values[0])
    pos = q * (count - 1)
    low = int(pos)
    frac = pos - low
    if frac == 0 or low >= count - 1:
        return Fraction(sorted_values[min(low, count - 1)])
    return Fraction(sorted_values[low]) * (1 - frac) + Fraction(sorted_values[low + 1]) * frac


def detect_demand_anomalies(
    hourly_values: Sequence[tuple[datetime, int | None]],
    *,
    min_stale_run_hours: int = DEFAULT_MIN_STALE_RUN_HOURS,
    tukey_multiplier: int = TUKEY_EXTREME_MULTIPLIER,
) -> dict:
    """Detect contiguous repeated-value runs and exact Tukey/non-positive demand outliers.

    Operates strictly post-selection on (interval_start_utc, value_mw) pairs without
    modifying source records, quality issues, or selection decisions.
    """
    if min_stale_run_hours < 2:
        raise ValueError("min_stale_run_hours must be at least 2.")
    if tukey_multiplier <= 0:
        raise ValueError("tukey_multiplier must be positive.")

    ordered: list[tuple[datetime, int | None]] = sorted(
        ((instant.astimezone(UTC), value) for instant, value in hourly_values),
        key=lambda item: item[0],
    )
    for idx in range(1, len(ordered)):
        if ordered[idx][0] == ordered[idx - 1][0]:
            raise ValueError(f"Duplicate UTC timestamp in demand quality input: {_iso_z(ordered[idx][0])}")

    reasons_sets: dict[datetime, set[str]] = defaultdict(set)
    stale_runs: list[dict] = []
    one_hour = timedelta(hours=1)

    i = 0
    total = len(ordered)
    while i < total:
        start_hr, start_val = ordered[i]
        if start_val is None:
            i += 1
            continue
        j = i + 1
        while (
            j < total
            and ordered[j][1] == start_val
            and ordered[j][0] - ordered[j - 1][0] == one_hour
        ):
            j += 1
        run_len = j - i
        if run_len >= min_stale_run_hours:
            end_hr = ordered[j - 1][0]
            stale_runs.append({
                "start_utc": _iso_z(start_hr),
                "end_utc": _iso_z(end_hr),
                "end_exclusive_utc": _iso_z(end_hr + one_hour),
                "hours": run_len,
                "value_mw": int(start_val),
            })
            for k in range(i, j):
                reasons_sets[ordered[k][0]].add("demand_stale_run")
        i = j

    non_null_vals = sorted(int(val) for _, val in ordered if val is not None)
    tukey_fence: dict[str, dict[str, int]] | None = None
    lower_fence: Fraction | None = None
    upper_fence: Fraction | None = None
    if len(non_null_vals) >= 4:
        q1 = exact_linear_quartile(non_null_vals, Fraction(1, 4))
        q3 = exact_linear_quartile(non_null_vals, Fraction(3, 4))
        iqr = q3 - q1
        if iqr > 0:
            lower_fence = q1 - tukey_multiplier * iqr
            upper_fence = q3 + tukey_multiplier * iqr
            tukey_fence = {
                "q1_mw": _fraction_dict(q1),
                "q3_mw": _fraction_dict(q3),
                "iqr_mw": _fraction_dict(iqr),
                "lower_mw": _fraction_dict(lower_fence),
                "upper_mw": _fraction_dict(upper_fence),
            }

    outliers: list[dict] = []
    for utc_hr, val in ordered:
        if val is None:
            continue
        int_val = int(val)
        trigger: str | None = None
        if int_val <= 0:
            trigger = "non_positive"
        elif lower_fence is not None and Fraction(int_val) < lower_fence:
            trigger = "below_tukey_extreme_fence"
        elif upper_fence is not None and Fraction(int_val) > upper_fence:
            trigger = "above_tukey_extreme_fence"
        if trigger is not None:
            reasons_sets[utc_hr].add("demand_outlier")
            outliers.append({
                "interval_start_utc": _iso_z(utc_hr),
                "value_mw": int_val,
                "trigger": trigger,
            })

    reasons_by_hour = {utc_hr: sorted(reasons) for utc_hr, reasons in sorted(reasons_sets.items())}
    return {
        "policy": DEMAND_QUALITY_POLICY,
        "min_stale_run_hours": int(min_stale_run_hours),
        "tukey_multiplier": int(tukey_multiplier),
        "observed_hours": len(non_null_vals),
        "flagged_hours": len(reasons_by_hour),
        "stale_run_count": len(stale_runs),
        "stale_run_hours": sum(r["hours"] for r in stale_runs),
        "max_stale_run_hours": max((r["hours"] for r in stale_runs), default=0),
        "outlier_hours": len(outliers),
        "tukey_fence": tukey_fence,
        "stale_runs": stale_runs,
        "outliers": outliers,
        "reasons_by_hour": reasons_by_hour,
    }
