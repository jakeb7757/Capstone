# GridForecast Phase 4 Model Evaluation Report

> **Retrospective under availability assumptions** — Single-fit per-authority models (`2025-08-31T17:00:00Z` cutoff, `55`-hour training embargo): 17-feature OLS, 15-feature Ridge & HuberRegressor on raw demand (`annual_sin`/`annual_cos` omitted), and 18-feature QuantileRegressor (`q=0.5`) & HistGradientBoostingRegressor (`loss='absolute_error'`) on weekly delta `Dt - D(t-168h)` using `D(t-96h)` and `WeatherProxy(t-72h)` vs. elapsed-168h seasonal-naive baseline (`ADRs 0004, 0009, 0010, 0011, 0019, 0058, 0060, 0061`).

## 1. Headline Holdout & Validation Comparison (Identical Common-Sample Rows)

| Authority | Partition | Common Hrs | OLS MAE | Ridge MAE | Huber MAE | Quantile ΔD MAE | HistGBR ΔD MAE | Naive MAE | Quantile − Naive | HistGBR − Naive | OLS WAPE | Ridge WAPE | Huber WAPE | Quantile ΔD WAPE | HistGBR ΔD WAPE | Naive WAPE | Lowest MAE |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `SWPP` | `validation` | 1,433 | 8,946.00 | 3,103.95 | 2,844.29 | 2,392.89 | 2,649.48 | 2,520.39 | -127.49 | 129.09 | 27.17 | 9.43 | 8.64 | 7.27 | 8.05 | 7.65 | Quantile ΔD (18f) |
| `SWPP` | `holdout` | 1,457 | 6,799.36 | 2,646.72 | 2,689.32 | 2,540.74 | 2,227.74 | 2,824.82 | -284.09 | -597.08 | 20.62 | 8.03 | 8.16 | 7.70 | 6.76 | 8.57 | HistGBR ΔD (18f) |
| `MISO` | `validation` | 1,429 | 16,739.15 | 5,609.44 | 6,052.11 | 3,954.10 | 4,926.29 | 4,510.42 | -556.32 | 415.87 | 23.03 | 7.72 | 8.33 | 5.44 | 6.78 | 6.20 | Quantile ΔD (18f) |
| `MISO` | `holdout` | 1,459 | 11,651.50 | 4,719.40 | 5,251.26 | 4,438.24 | 4,993.92 | 5,449.07 | -1,010.83 | -455.14 | 15.89 | 6.44 | 7.16 | 6.05 | 6.81 | 7.43 | Quantile ΔD (18f) |
| `ERCO` | `validation` | 1,433 | 9,318.18 | 4,017.16 | 4,383.42 | 3,503.98 | 3,578.44 | 3,694.15 | -190.17 | -115.70 | 16.07 | 6.93 | 7.56 | 6.04 | 6.17 | 6.37 | Quantile ΔD (18f) |
| `ERCO` | `holdout` | 1,288 | 10,124.09 | 4,545.74 | 3,981.02 | 3,613.97 | 3,563.77 | 3,941.42 | -327.45 | -377.65 | 20.32 | 9.12 | 7.99 | 7.25 | 7.15 | 7.91 | HistGBR ΔD (18f) |

## 2. Complete-Local-Day Peak Metrics (Earliest-Tie UTC Rule)

| Authority | Partition | Complete Days (Excl.) | OLS Peak Mag MAE | Ridge Peak Mag MAE | Huber Peak Mag MAE | Quantile ΔD Peak Mag MAE | HistGBR ΔD Peak Mag MAE | Naive Peak Mag MAE | OLS Timing (h) | Ridge Timing (h) | Huber Timing (h) | Quantile ΔD Timing (h) | HistGBR ΔD Timing (h) | Naive Timing (h) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `SWPP` | `validation` | 50 / 62 (12 excl.) | 9,299.94 | 3,978.95 | 3,304.22 | 3,851.96 | 3,670.34 | 4,117.46 | 2.32 | 2.36 | 2.28 | 2.48 | 2.20 | 3.50 |
| `SWPP` | `holdout` | 58 / 62 (4 excl.) | 6,820.06 | 2,648.14 | 2,741.66 | 2,448.52 | 2,296.96 | 2,678.38 | 5.98 | 5.78 | 5.72 | 6.76 | 5.38 | 6.21 |
| `MISO` | `validation` | 46 / 62 (16 excl.) | 18,947.21 | 8,986.34 | 5,947.53 | 6,036.68 | 8,485.78 | 7,861.57 | 1.07 | 1.13 | 1.28 | 1.02 | 1.13 | 1.00 |
| `MISO` | `holdout` | 60 / 62 (2 excl.) | 10,928.50 | 4,847.40 | 5,233.10 | 4,713.05 | 4,988.87 | 5,693.10 | 4.33 | 3.72 | 3.42 | 3.00 | 3.07 | 4.20 |
| `ERCO` | `validation` | 46 / 62 (16 excl.) | 8,560.23 | 4,132.68 | 5,097.23 | 4,185.68 | 4,725.71 | 4,436.76 | 0.43 | 0.50 | 0.48 | 0.28 | 0.52 | 0.43 |
| `ERCO` | `holdout` | 49 / 62 (13 excl.) | 10,774.58 | 6,260.88 | 4,659.75 | 5,135.96 | 5,188.68 | 5,549.31 | 2.78 | 2.98 | 2.49 | 3.04 | 2.61 | 3.02 |

## 3. Separately Qualified 7-Way Comparison Including Currently Archived EIA DF

Archived EIA `DF` has unverified historical issue times and is strictly excluded from regression predictors.

| Authority | Partition | 7-Way Hrs (Dropped Missing DF) | OLS MAE | Ridge MAE | Huber MAE | Quantile ΔD MAE | HistGBR ΔD MAE | Naive MAE | Archived DF MAE | Quantile ΔD WAPE | HistGBR ΔD WAPE | Naive WAPE | Archived DF WAPE |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `SWPP` | `validation` | 1,433 (0 dropped) | 8,946.00 | 3,103.95 | 2,844.29 | 2,392.89 | 2,649.48 | 2,520.39 | 3,385.04 | 7.27 | 8.05 | 7.65 | 10.28 |
| `SWPP` | `holdout` | 1,457 (0 dropped) | 6,799.36 | 2,646.72 | 2,689.32 | 2,540.74 | 2,227.74 | 2,824.82 | 3,911.66 | 7.70 | 6.76 | 8.57 | 11.86 |
| `MISO` | `validation` | 1,429 (0 dropped) | 16,739.15 | 5,609.44 | 6,052.11 | 3,954.10 | 4,926.29 | 4,510.42 | 1,732.48 | 5.44 | 6.78 | 6.20 | 2.38 |
| `MISO` | `holdout` | 1,459 (0 dropped) | 11,651.50 | 4,719.40 | 5,251.26 | 4,438.24 | 4,993.92 | 5,449.07 | 2,059.36 | 6.05 | 6.81 | 7.43 | 2.81 |
| `ERCO` | `validation` | 1,433 (0 dropped) | 9,318.18 | 4,017.16 | 4,383.42 | 3,503.98 | 3,578.44 | 3,694.15 | 1,240.15 | 6.04 | 6.17 | 6.37 | 2.14 |
| `ERCO` | `holdout` | 1,264 (24 dropped) | 10,126.61 | 4,545.12 | 3,992.53 | 3,632.38 | 3,579.41 | 3,954.45 | 1,274.34 | 7.29 | 7.18 | 7.93 | 2.56 |

## 4. Sample Eligibility & Exclusion Funnel (26,280 Expected 2025 Target Hours)

| Authority | Partition | Expected Hrs | Structural Eligible | Common Eligible | Excluded Hrs | Primary Exclusion Counts |
|---|---|---:|---:|---:|---:|---|
| `SWPP` | `train` | 5,832 | 5,777 | 5,777 | 55 | `train_label_embargo`=55 |
| `SWPP` | `validation` | 1,464 | 1,459 | 1,433 | 31 | `missing_weather_proxy_lag_168h`=13, `missing_weather_proxy_lag_72h`=13, `origin_before_fit_cutoff`=5 |
| `SWPP` | `holdout` | 1,464 | 1,459 | 1,457 | 7 | `missing_weather_proxy_lag_168h`=1, `missing_weather_proxy_lag_72h`=1, `split_boundary_prior_local_day`=5 |
| `MISO` | `train` | 5,832 | 5,777 | 5,683 | 149 | `missing_aggregate_ng_lag_168h`=23, `missing_demand_lag_168h`=23, `missing_demand_lag_96h`=23, `missing_demand_window_191h_168h`=46, `missing_fuel_ng_lag_168h`=23, `missing_fuel_wnd_lag_168h`=23, `missing_target_demand`=23, `missing_weather_proxy_lag_168h`=1, `missing_weather_proxy_lag_72h`=1, `train_label_embargo`=55 |
| `MISO` | `validation` | 1,464 | 1,459 | 1,429 | 35 | `missing_weather_proxy_lag_168h`=15, `missing_weather_proxy_lag_72h`=15, `origin_before_fit_cutoff`=5 |
| `MISO` | `holdout` | 1,464 | 1,459 | 1,459 | 5 | `split_boundary_prior_local_day`=5 |
| `ERCO` | `train` | 5,832 | 5,777 | 5,773 | 59 | `missing_weather_proxy_lag_168h`=2, `missing_weather_proxy_lag_72h`=2, `train_label_embargo`=55 |
| `ERCO` | `validation` | 1,464 | 1,459 | 1,433 | 31 | `missing_weather_proxy_lag_168h`=13, `missing_weather_proxy_lag_72h`=13, `origin_before_fit_cutoff`=5 |
| `ERCO` | `holdout` | 1,464 | 1,459 | 1,288 | 176 | `missing_aggregate_ng_lag_168h`=48, `missing_demand_lag_168h`=48, `missing_demand_lag_96h`=48, `missing_demand_window_191h_168h`=71, `missing_fuel_ng_lag_168h`=48, `missing_fuel_wnd_lag_168h`=48, `missing_target_demand`=48, `missing_total_interchange_lag_168h`=48, `missing_weather_proxy_lag_168h`=2, `missing_weather_proxy_lag_72h`=2, `split_boundary_prior_local_day`=5 |

## 5. ADR-0009 Monthly Conditional Regression Sample Gate (>= 90% Monthly)

| Month | SWPP Eligible / Exp | SWPP Status | MISO Eligible / Exp | MISO Status | ERCO Eligible / Exp | ERCO Status |
|---|---|---|---|---|---|---|
| `2025-01` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-02` | 672 / 672 | 100.00% (PASS) | 672 / 672 | 100.00% (PASS) | 670 / 672 | 99.70% (PASS) |
| `2025-03` | 744 / 744 | 100.00% (PASS) | 742 / 744 | 99.73% (PASS) | 742 / 744 | 99.73% (PASS) |
| `2025-04` | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) |
| `2025-05` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-06` | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) | 720 / 720 | 100.00% (PASS) |
| `2025-07` | 744 / 744 | 100.00% (PASS) | 680 / 744 | 91.40% (PASS) | 744 / 744 | 100.00% (PASS) |
| `2025-08` | 689 / 744 | 92.61% (PASS) | 661 / 744 | 88.84% (**FAIL**) | 689 / 744 | 92.61% (PASS) |
| `2025-09` | 695 / 720 | 96.53% (PASS) | 692 / 720 | 96.11% (PASS) | 695 / 720 | 96.53% (PASS) |
| `2025-10` | 738 / 744 | 99.19% (PASS) | 737 / 744 | 99.06% (PASS) | 738 / 744 | 99.19% (PASS) |
| `2025-11` | 713 / 720 | 99.03% (PASS) | 715 / 720 | 99.31% (PASS) | 713 / 720 | 99.03% (PASS) |
| `2025-12` | 744 / 744 | 100.00% (PASS) | 744 / 744 | 100.00% (PASS) | 575 / 744 | 77.28% (**FAIL**) |

## 6. Frozen August 31 Model Parameters, Importances & Provenance

| Authority | Ridge Alpha (CV) | Huber Scale (sigma) | Quantile Alpha (CV) | HistGBR Trees | HistGBR Min Leaf |
|---|---:|---:|---:|---:|---:|
| `SWPP` | `100.0` (`time_series_split_5fold_mae`) | `2552.6201299040` | `0.1` (`time_series_split_5fold_mae`) | 150 | 50 |
| `MISO` | `100.0` (`time_series_split_5fold_mae`) | `5606.0523643584` | `0.01` (`time_series_split_5fold_mae`) | 150 | 50 |
| `ERCO` | `100.0` (`time_series_split_5fold_mae`) | `4269.2503824274` | `0.1` (`time_series_split_5fold_mae`) | 150 | 50 |

### Linear Model Original-Unit Coefficients (Implied Raw-Dt Equivalent for `Quantile ΔD`)

| Feature / Parameter | SWPP OLS (17f) | SWPP Ridge (15f) | SWPP Huber (15f) | SWPP Quantile ΔD (18f) | MISO OLS (17f) | MISO Ridge (15f) | MISO Huber (15f) | MISO Quantile ΔD (18f) | ERCO OLS (17f) | ERCO Ridge (15f) | ERCO Huber (15f) | ERCO Quantile ΔD (18f) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `(Intercept)` | 40464.2090274809 | 25927.1462790250 | 20348.6922215544 | 371.0019581943 | 81261.0117354407 | 55083.8727936898 | 49783.1321549323 | 30588.8639074327 | 60282.0105328188 | 34051.2538549067 | 35726.4423073830 | 2420.9333794111 |
| `hour_sin` | -1357.7950332771 | -826.9851085005 | -956.3236900417 | 0.0000000000 | -949.6032427333 | -1312.5990073123 | -1730.6315971716 | -209.9980388433 | -2116.9631540654 | -1062.0422311888 | -2033.1294689620 | 0.0000000000 |
| `hour_cos` | -1094.4453370719 | -568.6190744907 | -599.9149563211 | 0.0000000000 | 803.8112687004 | 389.6587319778 | -1373.2227744375 | 0.0000000000 | -620.0460678988 | -19.2835219077 | -917.2828138180 | 0.0000000000 |
| `annual_sin` | -5803.5736757470 | — (omitted) | — (omitted) | — (omitted) | -10132.6132059409 | — (omitted) | — (omitted) | — (omitted) | -8605.4826348355 | — (omitted) | — (omitted) | — (omitted) |
| `annual_cos` | -646.5387729103 | — (omitted) | — (omitted) | — (omitted) | -372.5283647874 | — (omitted) | — (omitted) | — (omitted) | -4228.3351172791 | — (omitted) | — (omitted) | — (omitted) |
| `dow_tue` | 600.4257816044 | 321.2091139847 | 237.2810528500 | 0.0000000000 | 2460.9648993881 | 1008.8842210456 | 478.0480541589 | 447.8425692611 | 669.0919733494 | 176.7065573849 | 152.6582832520 | 0.0000000000 |
| `dow_wed` | 824.4685508080 | 375.9580091563 | 266.4601282293 | 0.0000000000 | 2571.4250017515 | 1139.2659528838 | 469.9101415533 | 1129.9028871820 | 586.6661381578 | 140.1453630055 | -43.4464861363 | 0.0000000000 |
| `dow_thu` | 834.3441365360 | 302.2342425025 | 155.8461367125 | 0.0000000000 | 2150.0921908697 | 959.3255714062 | 364.2349566203 | 1469.6155830767 | 764.1694686481 | 180.5135968312 | 189.9844019783 | 0.0000000000 |
| `dow_fri` | 983.2727313685 | 564.0733493603 | 161.1372913412 | 0.0000000000 | 2292.8324633265 | 1225.5710730604 | 291.4359558137 | 0.0000000000 | 943.5572569469 | 191.4457170743 | 36.1952963458 | 0.0000000000 |
| `dow_sat` | -333.3792789740 | -134.9866913827 | -160.3833198635 | 0.0000000000 | -1069.3147931479 | -1426.8598135585 | -1024.2759106597 | -3584.3731978182 | -137.3281457574 | -367.4890036666 | -296.4519639640 | 0.0000000000 |
| `dow_sun` | -744.3951978318 | -338.3554658764 | -383.4499844792 | 0.0000000000 | -2843.4985333527 | -2360.8295501150 | -1080.7657792828 | -3967.3034842283 | -1210.5853227730 | -700.6416900960 | -369.1244331447 | 0.0000000000 |
| `demand_lag_168h_mw` | 0.5448891950 | 0.5126709307 | 0.2277706246 | 1.0000000000 | 0.8612632593 | 0.6783088141 | 0.1870195901 | 0.8068642399 | 0.7199486436 | 0.6336826755 | 0.2140219363 | 1.0000000000 |
| `demand_mean_191h_168h_mw` | -0.5482688004 | -0.1153968219 | 0.1499418234 | 0.0000000000 | -0.6733605116 | -0.2531643761 | 0.1173856959 | -0.2086430203 | -0.6734767270 | -0.2051927786 | 0.1280717571 | -0.0339742129 |
| `gas_share_lag_168h` | -9969.7449976407 | -6511.9825408969 | 6302.6734528485 | 0.0000000000 | -33564.8296656214 | -21095.6680054398 | 10689.2351056211 | 0.0000000000 | -4526.4118154304 | 158.9610864334 | 2291.6556509717 | 0.0000000000 |
| `wind_share_lag_168h` | -8034.7157558791 | -12006.1195503806 | -3920.7832591213 | -161.3460929510 | -31096.5074482694 | -34672.9077957004 | -12680.3481798450 | -13450.3916967316 | -7724.3455390671 | -11132.2201123829 | -6935.3096198217 | 0.0000000000 |
| `total_interchange_lag_168h_mw` | 0.6244942634 | 0.9240785162 | 0.3166836426 | 0.0000000000 | 0.3145768114 | 0.1824348615 | 0.0612858291 | 0.1213913483 | -1.7434903239 | -2.7840245363 | 0.2007494772 | 0.0000000000 |
| `hdd_18c_lag_168h` | 141.0585629451 | -0.6954109913 | 0.4170068848 | 0.0000000000 | 106.8163533864 | 33.2896431477 | 3.0742206728 | -259.4594887483 | 10.6909833172 | -298.0089505975 | -170.4272317980 | 0.0000000000 |
| `cdd_18c_lag_168h` | 195.5158675455 | 304.8635664926 | 229.3106782353 | 0.0000000000 | 329.9348161170 | 804.1927626494 | 440.3178706150 | 0.0000000000 | -88.9430321272 | 368.4961296337 | 386.2019817983 | 0.0000000000 |
| `demand_diff_96h_168h_mw` | — (omitted) | — (omitted) | — (omitted) | 0.2818646805 | — (omitted) | — (omitted) | — (omitted) | 0.3968680374 | — (omitted) | — (omitted) | — (omitted) | 0.3018521342 |
| `hdd_18c_lag_72h` | — (omitted) | — (omitted) | — (omitted) | 0.0000000000 | — (omitted) | — (omitted) | — (omitted) | 408.3448210080 | — (omitted) | — (omitted) | — (omitted) | 0.0000000000 |
| `cdd_18c_lag_72h` | — (omitted) | — (omitted) | — (omitted) | 0.0000000000 | — (omitted) | — (omitted) | — (omitted) | 845.8387852811 | — (omitted) | — (omitted) | — (omitted) | 0.0000000000 |

### HistGBR ΔD (18f) Training Permutation Feature Importances (MAE MW)

| Feature | SWPP Mean (MW) | SWPP Std (MW) | MISO Mean (MW) | MISO Std (MW) | ERCO Mean (MW) | ERCO Std (MW) |
|---|---:|---:|---:|---:|---:|---:|
| `hour_sin` | 12.738616 | 0.590256 | 15.055380 | 1.249351 | 21.992392 | 1.389379 |
| `hour_cos` | 6.192727 | 0.564978 | 16.033871 | 1.303440 | 4.711130 | 0.611353 |
| `dow_tue` | 3.771273 | 0.152562 | 42.885586 | 4.476724 | 1.574820 | 0.045733 |
| `dow_wed` | 26.047972 | 1.006729 | 134.289592 | 7.106406 | 19.814525 | 1.547518 |
| `dow_thu` | 54.034253 | 0.971594 | 91.580941 | 4.083917 | 52.310228 | 2.700201 |
| `dow_fri` | 3.308460 | 0.118345 | 20.578941 | 1.718767 | 21.071685 | 1.209275 |
| `dow_sat` | 51.599820 | 1.523010 | 237.052964 | 9.044814 | 17.164440 | 2.651259 |
| `dow_sun` | 68.697303 | 3.093578 | 283.515639 | 14.501705 | 44.636597 | 2.129282 |
| `demand_lag_168h_mw` | 310.398213 | 8.026899 | 265.689670 | 4.471990 | 198.447857 | 9.402641 |
| `demand_mean_191h_168h_mw` | 812.155955 | 12.900249 | 2838.457576 | 18.652145 | 1008.583826 | 20.941204 |
| `gas_share_lag_168h` | 70.533197 | 2.897920 | 67.052768 | 2.807077 | 110.511251 | 3.883129 |
| `wind_share_lag_168h` | 379.774582 | 7.514528 | 382.479485 | 9.931141 | 235.558867 | 9.958821 |
| `total_interchange_lag_168h_mw` | 112.086602 | 3.340620 | 128.986209 | 6.316222 | 19.988841 | 1.626932 |
| `hdd_18c_lag_168h` | 323.425113 | 5.099761 | 471.510910 | 8.786447 | 808.552499 | 13.185135 |
| `cdd_18c_lag_168h` | 46.327373 | 1.932815 | 150.468097 | 4.936551 | 133.544582 | 5.029010 |
| `demand_diff_96h_168h_mw` | 711.163516 | 10.001011 | 1236.983999 | 10.302599 | 1404.331358 | 24.102853 |
| `hdd_18c_lag_72h` | 190.912257 | 12.510478 | 875.616751 | 6.630805 | 452.339848 | 11.211289 |
| `cdd_18c_lag_72h` | 162.014662 | 4.661225 | 1463.361315 | 27.700596 | 616.443467 | 22.315559 |

### ModelRun Identities

| Authority | Run ID | Fit Cutoff (UTC) | `configuration_sha256` | `input_sha256` | `result_sha256` |
|---|---:|---|---|---|---|
| `SWPP` | 4 | `2025-08-31T17:00:00Z` | `576cb5e526cfef2c...` | `446f065bf7f710ad...` | `6167e540989749a6...` |
| `MISO` | 5 | `2025-08-31T17:00:00Z` | `dbba6c1766a1606d...` | `84f34b6e2e343311...` | `6c0a6c3f93df9d4f...` |
| `ERCO` | 6 | `2025-08-31T17:00:00Z` | `815366fc12bc4286...` | `fea1f587d9fd0d71...` | `232f6bd405ac2f47...` |

## 7. Honest Scope & Analytical Caveats

1. Retrospective under availability assumptions: 48h grid and 24h weather reporting delays are design assumptions, not verified historical release timestamps.
2. Each authority fits StandardScaler and five parametric comparators once as of 2025-08-31T17:00:00Z with a 55-hour training embargo [2025-08-29T17:00Z, 2025-09-01T00:00Z): 17-feature OLS, 15-feature Ridge and HuberRegressor on raw demand (omitting annual_sin/annual_cos), and 18-feature QuantileRegressor (q=0.5) and HistGradientBoostingRegressor (loss='absolute_error') on residual weekly differences (Dt - D(t-168h)) using D(t-96h) and WeatherProxy(t-72h), with zero validation tuning or refitting.
3. Published EIA-930 Demand Forecast (DF) is strictly excluded from regression predictors and shown separately on the 7-way intersection as a currently archived comparator with unverified issue times.
4. FUEL_WNB is 100% structurally non-reporting across SWPP, MISO, and ERCO; wind generation share uses active FUEL_WND / positive aggregate NG without zero-filling.
5. Failed ADR-0009 monthly >=90% conditional regression sample gates (including ERCO December 2025) and any losses against the 168h seasonal-naive baseline are retained honestly without threshold waivers.
