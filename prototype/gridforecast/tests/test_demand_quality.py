"""Unit tests for deterministic post-selection demand stale-run and outlier checks (ADR-0064)."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction

from django.test import SimpleTestCase

from gridforecast.demand_quality import (
    DEFAULT_MIN_STALE_RUN_HOURS,
    DEMAND_ANOMALY_REASONS,
    DEMAND_QUALITY_POLICY,
    check_causal_demand_hour,
    compute_tukey_fence,
    detect_demand_anomalies,
    exact_linear_quartile,
)


class DemandQualityDetectorTests(SimpleTestCase):
    def setUp(self):
        self.base = datetime(2025, 6, 1, 0, tzinfo=UTC)

    def _series(self, values):
        return [(self.base + timedelta(hours=i), v) for i, v in enumerate(values)]

    def test_exact_linear_quartile_matches_type7_interpolation(self):
        self.assertEqual(exact_linear_quartile([10], Fraction(1, 4)), Fraction(10))
        self.assertEqual(exact_linear_quartile([10, 20, 30, 40], Fraction(1, 4)), Fraction(35, 2))
        self.assertEqual(exact_linear_quartile([10, 20, 30, 40], Fraction(3, 4)), Fraction(65, 2))

    def test_stale_run_detection_respects_length_nulls_and_time_gaps(self):
        # 5 identical hours (< 6) -> NOT flagged; 6 identical hours -> flagged;
        # 6 identical hours split by a 2-hour gap (missing timestamp) -> NOT flagged.
        values = [30000, 31000, 31000, 31000, 31000, 31000, 32000]
        values.extend([35000] * 6)  # indices 7..12 -> flagged
        values.extend([33000, 33000, 33000, None, 33000, 33000, 33000])  # broken by None -> not flagged
        hourly = self._series(values)
        # Add 6 identical hours with a 2-hour jump in the middle -> not contiguous, not flagged.
        jump_start = self.base + timedelta(hours=len(values) + 5)
        for offset in (0, 1, 2, 4, 5, 6):
            hourly.append((jump_start + timedelta(hours=offset), 34000))

        # Pass unsorted input to verify chronological sorting + determinism.
        result = detect_demand_anomalies(list(reversed(hourly)))
        self.assertEqual(result["policy"], DEMAND_QUALITY_POLICY)
        self.assertEqual(result["min_stale_run_hours"], DEFAULT_MIN_STALE_RUN_HOURS)
        self.assertEqual(result["stale_run_count"], 1)
        self.assertEqual(result["stale_run_hours"], 6)
        self.assertEqual(result["max_stale_run_hours"], 6)
        self.assertEqual(result["outlier_hours"], 0)
        self.assertEqual(result["flagged_hours"], 6)
        self.assertEqual(
            result["stale_runs"][0],
            {
                "start_utc": "2025-06-01T07:00:00Z",
                "end_utc": "2025-06-01T12:00:00Z",
                "end_exclusive_utc": "2025-06-01T13:00:00Z",
                "hours": 6,
                "value_mw": 35000,
            },
        )
        for idx in range(7, 13):
            self.assertEqual(result["reasons_by_hour"][self.base + timedelta(hours=idx)], ["demand_stale_run"])

    def test_tukey_extreme_fence_and_non_positive_outliers(self):
        # Normal values cluster in [30000, 36000] (Q1~31000, Q3~35000, IQR~4000, fence [19000, 47000]).
        normal = [30000 + (i % 7) * 1000 for i in range(20)]
        values = list(normal)
        values[5] = 1500     # below Tukey extreme fence
        values[12] = 60000   # above Tukey extreme fence
        values[17] = 0       # non-positive
        values[18] = -250    # non-positive

        result = detect_demand_anomalies(self._series(values))
        self.assertEqual(result["stale_run_count"], 0)
        self.assertEqual(result["outlier_hours"], 4)
        self.assertEqual(result["flagged_hours"], 4)
        triggers = {item["value_mw"]: item["trigger"] for item in result["outliers"]}
        self.assertEqual(
            triggers,
            {
                1500: "below_tukey_extreme_fence",
                60000: "above_tukey_extreme_fence",
                0: "non_positive",
                -250: "non_positive",
            },
        )

    def test_small_sample_and_zero_iqr_still_enforce_non_positive_and_combine_reasons(self):
        # 6 identical zeros: IQR == 0 skips Tukey fence, but D <= 0 triggers demand_outlier AND >=6 triggers demand_stale_run.
        res = detect_demand_anomalies(self._series([0] * 6))
        self.assertIsNone(res["tukey_fence"])
        self.assertEqual(res["stale_run_count"], 1)
        self.assertEqual(res["outlier_hours"], 6)
        self.assertEqual(res["flagged_hours"], 6)
        for idx in range(6):
            self.assertEqual(
                res["reasons_by_hour"][self.base + timedelta(hours=idx)],
                list(DEMAND_ANOMALY_REASONS),
            )

        # < 4 observations skips Tukey fence safely while catching negative values.
        small = detect_demand_anomalies(self._series([30000, -10, 31000]))
        self.assertIsNone(small["tukey_fence"])
        self.assertEqual(small["outlier_hours"], 1)

    def test_duplicate_timestamps_raise_value_error(self):
        with self.assertRaises(ValueError):
            detect_demand_anomalies([(self.base, 30000), (self.base, 30000)])

    def test_compute_tukey_fence_and_causal_truncation(self):
        self.assertIsNone(compute_tukey_fence([100, 200, 300]))
        self.assertIsNone(compute_tukey_fence([100, 100, 100, 100]))
        fence = compute_tukey_fence([100, 200, 300, 400])
        self.assertIsNotNone(fence)

        # 6-hour identical run from t+0h..t+5h:
        # At cutoff t+4h (only 5 hours visible), t+0h is NOT flagged; at cutoff t+5h (6 hours visible), it IS flagged.
        d_by_utc = {self.base + timedelta(hours=i): 30000 for i in range(6)}
        d_by_utc[self.base + timedelta(hours=6)] = 0
        self.assertEqual(
            check_causal_demand_hour(d_by_utc, self.base, available_cutoff_utc=self.base + timedelta(hours=4)),
            [],
        )
        self.assertEqual(
            check_causal_demand_hour(d_by_utc, self.base, available_cutoff_utc=self.base + timedelta(hours=5)),
            ["demand_stale_run"],
        )
        self.assertEqual(
            check_causal_demand_hour(
                d_by_utc, self.base + timedelta(hours=6), available_cutoff_utc=self.base + timedelta(hours=5),
            ),
            ["demand_outlier"],
        )
