# GridForecast Phase 4 Model Evaluation Report

> **Retrospective under availability assumptions** — Single-fit per-authority OLS regression (`2025-08-31T17:00:00Z` cutoff, `55`-hour training embargo) vs. elapsed-168h seasonal-naive baseline (`ADRs 0004, 0009, 0010, 0011, 0019, 0058`).

## 1. Headline Holdout & Validation Comparison (Identical Common-Sample Rows)

| Authority | Partition | Common Hrs | OLS MAE (MW) | Seasonal-Naive MAE (MW) | OLS − Naive (MW) | OLS WAPE (%) | Naive WAPE (%) | Outcome |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `SWPP` | `validation` | 1,446 | 8,927.46 | 2,524.08 | 6,403.38 | 27.08 | 7.66 | Seasonal-naive lower MAE (OLS lost) |
| `SWPP` | `holdout` | 1,458 | 6,801.24 | 2,822.93 | 3,978.31 | 20.63 | 8.56 | Seasonal-naive lower MAE (OLS lost) |
| `MISO` | `validation` | 1,444 | 16,869.70 | 4,509.05 | 12,360.66 | 23.19 | 6.20 | Seasonal-naive lower MAE (OLS lost) |
| `MISO` | `holdout` | 1,459 | 11,729.69 | 5,449.07 | 6,280.62 | 16.00 | 7.43 | Seasonal-naive lower MAE (OLS lost) |
| `ERCO` | `validation` | 1,446 | 9,304.76 | 3,681.00 | 5,623.76 | 16.03 | 6.34 | Seasonal-naive lower MAE (OLS lost) |
| `ERCO` | `holdout` | 1,338 | 10,071.94 | 3,923.17 | 6,148.77 | 20.19 | 7.86 | Seasonal-naive lower MAE (OLS lost) |

## 2. Complete-Local-Day Peak Metrics (Earliest-Tie UTC Rule)

| Authority | Partition | Complete Days (Excl.) | OLS Peak Mag MAE (MW) | Naive Peak Mag MAE (MW) | OLS At-Peak Err (MW) | Naive At-Peak Err (MW) | OLS Timing Err (h) | Naive Timing Err (h) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `SWPP` | `validation` | 55 / 62 (7 excl.) | 9,200.49 | 4,117.47 | 8,128.56 | 3,627.47 | 2.16 | 3.22 |
| `SWPP` | `holdout` | 59 / 62 (3 excl.) | 6,870.00 | 2,644.44 | 5,875.99 | 3,053.88 | 5.92 | 6.14 |
| `MISO` | `validation` | 53 / 62 (9 excl.) | 18,368.08 | 7,629.45 | 17,264.04 | 7,355.77 | 1.00 | 0.96 |
| `MISO` | `holdout` | 60 / 62 (2 excl.) | 11,019.84 | 5,693.10 | 10,041.61 | 5,558.22 | 4.35 | 4.20 |
| `ERCO` | `validation` | 53 / 62 (9 excl.) | 8,240.60 | 4,202.75 | 8,070.65 | 4,051.64 | 0.47 | 0.49 |
| `ERCO` | `holdout` | 53 / 62 (9 excl.) | 10,407.49 | 5,251.02 | 9,139.00 | 5,807.94 | 2.77 | 3.02 |

## 3. Separately Qualified 3-Way Comparison Including Currently Archived EIA DF

Archived EIA `DF` has unverified historical issue times and is strictly excluded from regression predictors.

| Authority | Partition | 3-Way Hrs (Dropped Missing DF) | OLS MAE (MW) | Seasonal-Naive MAE (MW) | Archived DF MAE (MW) | OLS WAPE (%) | Naive WAPE (%) | Archived DF WAPE (%) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `SWPP` | `validation` | 1,446 (0 dropped) | 8,927.46 | 2,524.08 | 3,375.96 | 27.08 | 7.66 | 10.24 |
| `SWPP` | `holdout` | 1,458 (0 dropped) | 6,801.24 | 2,822.93 | 3,911.35 | 20.63 | 8.56 | 11.86 |
| `MISO` | `validation` | 1,444 (0 dropped) | 16,869.70 | 4,509.05 | 1,737.28 | 23.19 | 6.20 | 2.39 |
| `MISO` | `holdout` | 1,459 (0 dropped) | 11,729.69 | 5,449.07 | 2,059.36 | 16.00 | 7.43 | 2.81 |
| `ERCO` | `validation` | 1,446 (0 dropped) | 9,304.76 | 3,681.00 | 1,241.10 | 16.03 | 6.34 | 2.14 |
| `ERCO` | `holdout` | 1,314 (24 dropped) | 10,073.32 | 3,935.37 | 1,302.35 | 20.18 | 7.88 | 2.61 |

## 4. Sample Eligibility & Exclusion Funnel (26,280 Expected 2025 Target Hours)

| Authority | Partition | Expected Hrs | Structural Eligible | Common Eligible | Excluded Hrs | Primary Exclusion Counts |
|---|---|---:|---:|---:|---:|---|
| `SWPP` | `train` | 5,832 | 5,777 | 5,777 | 55 | `train_label_embargo`=55 |
| `SWPP` | `validation` | 1,464 | 1,459 | 1,446 | 18 | `missing_weather_proxy_lag_168h`=13, `origin_before_fit_cutoff`=5 |
| `SWPP` | `holdout` | 1,464 | 1,459 | 1,458 | 6 | `missing_weather_proxy_lag_168h`=1, `split_boundary_prior_local_day`=5 |
| `MISO` | `train` | 5,832 | 5,777 | 5,707 | 125 | `missing_aggregate_ng_lag_168h`=23, `missing_demand_lag_168h`=23, `missing_demand_window_191h_168h`=46, `missing_fuel_ng_lag_168h`=23, `missing_fuel_wnd_lag_168h`=23, `missing_target_demand`=23, `missing_weather_proxy_lag_168h`=1, `train_label_embargo`=55 |
| `MISO` | `validation` | 1,464 | 1,459 | 1,444 | 20 | `missing_weather_proxy_lag_168h`=15, `origin_before_fit_cutoff`=5 |
| `MISO` | `holdout` | 1,464 | 1,459 | 1,459 | 5 | `split_boundary_prior_local_day`=5 |
| `ERCO` | `train` | 5,832 | 5,777 | 5,775 | 57 | `missing_weather_proxy_lag_168h`=2, `train_label_embargo`=55 |
| `ERCO` | `validation` | 1,464 | 1,459 | 1,446 | 18 | `missing_weather_proxy_lag_168h`=13, `origin_before_fit_cutoff`=5 |
| `ERCO` | `holdout` | 1,464 | 1,459 | 1,338 | 126 | `missing_aggregate_ng_lag_168h`=48, `missing_demand_lag_168h`=48, `missing_demand_window_191h_168h`=71, `missing_fuel_ng_lag_168h`=48, `missing_fuel_wnd_lag_168h`=48, `missing_target_demand`=48, `missing_total_interchange_lag_168h`=48, `missing_weather_proxy_lag_168h`=2, `split_boundary_prior_local_day`=5 |

## 5. ADR-0009 Monthly Conditional Regression Sample Gate (>= 90% Monthly)

| Month | SWPP Eligible / Exp | SWPP Status | MISO Eligible / Exp | MISO Status | ERCO Eligible / Exp | ERCO Status |
|---|---|---|---|---|---|---|
| `2025-01` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-02` | 672 / 672 | 100.00% (PASS) | 672 / 672 | 100.00% (PASS) | 671 / 672 | 99.85% (PASS) |
| `2025-03` | 744 / 744 | 100.00% (PASS) | 743 / 744 | 99.87% (PASS) | 743 / 744 | 99.87% (PASS) |
| `2025-04` | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) |
| `2025-05` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-06` | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) |
| `2025-07` | 744 / 744 | 100.00% (PASS) | 703 / 744 | 94.49% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-08` | 689 / 744 | 92.61% (PASS) | 661 / 744 | 88.84% (**FAIL**) | 689 / 744 | 92.61% (PASS) |
| `2025-09` | 705 / 720 | 97.92% (PASS) | 704 / 720 | 97.78% (PASS) | 705 / 720 | 97.92% (PASS) |
| `2025-10` | 741 / 744 | 99.60% (PASS) | 740 / 744 | 99.46% (PASS) | 741 / 744 | 99.60% (PASS) |
| `2025-11` | 714 / 720 | 99.17% (PASS) | 715 / 720 | 99.31% (PASS) | 714 / 720 | 99.17% (PASS) |
| `2025-12` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 624 / 744 | 83.87% (**FAIL**) |

## 6. Frozen August 31 Original-Unit OLS Parameters & Provenance

| Feature / Parameter | SWPP | MISO | ERCO |
|---|---:|---:|---:|
| `(Intercept)` | 40464.2090274810 | 81723.6840931545 | 60272.5426223484 |
| `hour_sin` | -1357.7950332771 | -916.1619741053 | -2116.4969986885 |
| `hour_cos` | -1094.4453370719 | 860.0034606066 | -622.5265152396 |
| `annual_sin` | -5803.5736757470 | -10256.5501101876 | -8606.6328838101 |
| `annual_cos` | -646.5387729103 | -455.6180758729 | -4231.4099410465 |
| `dow_tue` | 600.4257816044 | 2186.3323519766 | 674.1754465894 |
| `dow_wed` | 824.4685508080 | 2277.1311382116 | 588.6518365773 |
| `dow_thu` | 834.3441365360 | 1867.3235570502 | 769.6510441090 |
| `dow_fri` | 983.2727313685 | 2016.2445408750 | 948.7425110840 |
| `dow_sat` | -333.3792789740 | -1328.8760708235 | -132.4496312404 |
| `dow_sun` | -744.3951978318 | -3096.8068484362 | -1205.5467202942 |
| `demand_lag_168h_mw` | 0.5448891950 | 0.8729297534 | 0.7202101943 |
| `demand_mean_191h_168h_mw` | -0.5482688004 | -0.6779600636 | -0.6734985523 |
| `gas_share_lag_168h` | -9969.7449976408 | -34770.3208824873 | -4541.4317332724 |
| `wind_share_lag_168h` | -8034.7157558792 | -31929.5147286809 | -7722.7635263141 |
| `total_interchange_lag_168h_mw` | 0.6244942634 | 0.3249113168 | -1.7589853478 |
| `hdd_18c_lag_168h` | 141.0585629451 | 100.0048347289 | 10.5464281893 |
| `cdd_18c_lag_168h` | 195.5158675455 | 299.8401717528 | -89.5422651718 |

### ModelRun Identities

| Authority | Run ID | Fit Cutoff (UTC) | `configuration_sha256` | `input_sha256` | `result_sha256` |
|---|---:|---|---|---|---|
| `SWPP` | 1 | `2025-08-31T17:00:00Z` | `e6f0c44c9843ab7e...` | `f4bed07a1aaa6092...` | `b948847c8f486c0c...` |
| `MISO` | 2 | `2025-08-31T17:00:00Z` | `bc1f62aa6fce22dd...` | `c0374a9fcb721312...` | `262e8107542f6685...` |
| `ERCO` | 3 | `2025-08-31T17:00:00Z` | `46c207ca537464de...` | `5cf9dfd373010adb...` | `e710b088128b41ca...` |

## 7. Honest Scope & Analytical Caveats

1. Retrospective under availability assumptions: 48h grid and 24h weather reporting delays are design assumptions, not verified historical release timestamps.
2. Each authority fits StandardScaler and OLS once as of 2025-08-31T17:00:00Z with a 55-hour training embargo [2025-08-29T17:00Z, 2025-09-01T00:00Z) and zero validation tuning or refitting.
3. Published EIA-930 Demand Forecast (DF) is strictly excluded from regression predictors and shown separately on the 3-way intersection as a currently archived comparator with unverified issue times.
4. FUEL_WNB is 100% structurally non-reporting across SWPP, MISO, and ERCO; wind generation share uses active FUEL_WND / positive aggregate NG without zero-filling.
5. Failed ADR-0009 monthly >=90% conditional regression sample gates (including ERCO December 2025) and disappointing OLS-vs-baseline results are retained honestly without threshold waivers.
