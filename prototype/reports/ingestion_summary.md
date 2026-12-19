# GridForecast Full-Study Ingestion & ADR-0009 Quality Summary

- **Schema Version:** `gridforecast-study-quality-report-v2`
- **Target Study Window:** `2025-01-01T00:00:00Z` to `2026-01-01T00:00:00Z` (`26,280` expected authority-hours = `8,760` x 3 authorities)
- **Warm-Up Window (Separated):** `2024-12-01T00:00:00Z` to `2025-01-01T00:00:00Z` (`2,232` expected authority-hours = `744` x 3 authorities)
- **Overall ADR-0009 Gate Status:** **FAILED (16 gate failure(s) disclosed)**
- **Join Multiplicity Check:** Verified `zero_duplication_verified=True` (`26,280` target hours across 83 EIA series and 13 weather stations with zero row fan-out)
- **Conditional Regression Sample Gate (>= 90% Monthly):** Explicitly **deferred to Phase 4 (PR #43 / PR #44)** where the 48h grid / 24h weather availability ledger and lagged predictors are materialized; raw paired `D+DF` and `D+DF+Weather` coverage are reported below.
- **Reported-Demand Anomaly Diagnostics (ADR-0064):** Flagged **695** target hours (`18` contiguous stale runs `>=6h` totaling `694` hrs; `1` outlier hrs) without altering raw `SourceRecord` or `SelectionDecision` rows.

## 1. ADR-0009 Failed Gates Inventory

| Category | Authority | Series / Station | Scope | Observed / Expected | Coverage % | Threshold % | Detail |
|---|---|---|---|---:|---:|---:|---|
| `bilateral_interchange` | SWPP | SWPP-AECI | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-AECI below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-EPE | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-EPE below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-ERCO | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-ERCO below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-MISO | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-MISO below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-PNM | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-PNM below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-PSCO | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-PSCO below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-SIKE | `annual_source_present` | 4,200 / 5,137 | 81.76% | 95.00% | Bilateral series SWPP-SIKE below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-SPA | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-SPA below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-SPC | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-SPC below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-WACM | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-WACM below 95% of source-present hours |
| `bilateral_interchange` | SWPP | SWPP-WAUW | `annual_source_present` | 7,829 / 8,760 | 89.37% | 95.00% | Bilateral series SWPP-WAUW below 95% of source-present hours |
| `bilateral_interchange` | MISO | MISO-SIKE | `annual_source_present` | 24 / 5,136 | 0.47% | 95.00% | Bilateral series MISO-SIKE below 95% of source-present hours |
| `core_D` | ERCO | ERCO D | `2025-12` | 696 / 744 | 93.55% | 95.00% | ERCO D 2025-12 coverage below 95% |
| `core_DF` | ERCO | ERCO DF | `2025-12` | 696 / 744 | 93.55% | 95.00% | ERCO DF 2025-12 coverage below 95% |
| `fuel_generation` | ERCO | ERCO FUEL_UES | `annual` | 8,310 / 8,760 | 94.86% | 95.00% | Active fuel series ERCO FUEL_UES annual coverage below 95% |
| `weather_station_primary` | ERCO | KMAF (USW00023023) | `2025-10` | 621 / 744 | 83.47% | 90.00% | Primary station KMAF 2025-10 coverage below 90% |

## 2. Authority-Hour Spine & Warm-Up Reconciliation (Dec 2024 vs 2025 Target)

| Authority | Warm-Up Hours (Dec 2024) | Warm-Up D | Warm-Up DF | Warm-Up NG | Warm-Up TI | Warm-Up Fuel Obs | Warm-Up Bilateral Obs | Warm-Up Composite Weather | Target 2025 Expected Hours |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| SWPP | 744 | 744 | 744 | 744 | 744 | 5,952 | 7,440 | 744 | 8,760 |
| MISO | 744 | 744 | 744 | 744 | 744 | 5,208 | 6,696 | 739 | 8,760 |
| ERCO | 744 | 744 | 744 | 744 | 744 | 6,696 | 1,488 | 744 | 8,760 |

## 3. Core Balance Coverage (`D`, `DF`, `NG`, `TI`, Paired Samples — 2025 Target)

| Authority | D (Gate >=99%) | DF (Gate >=99%) | NG (Diagnostic) | TI (Diagnostic) | Paired D+DF | Paired D+DF+Weather |
|---|---|---|---|---|---|---|
| SWPP | 8,760/8,760 (100.00%, PASS) | 8,736/8,760 (99.73%, PASS) | 8,760/8,760 (100.00%) | 8,760/8,760 (100.00%) | 8,736/8,760 (99.73%) | 8,722/8,760 (99.57%) |
| MISO | 8,737/8,760 (99.74%, PASS) | 8,760/8,760 (100.00%, PASS) | 8,737/8,760 (99.74%) | 8,760/8,760 (100.00%) | 8,737/8,760 (99.74%) | 8,721/8,760 (99.55%) |
| ERCO | 8,712/8,760 (99.45%, PASS) | 8,712/8,760 (99.45%, PASS) | 8,712/8,760 (99.45%) | 8,712/8,760 (99.45%) | 8,688/8,760 (99.18%) | 8,671/8,760 (98.98%) |

### Monthly `D` and `DF` Coverage (ADR-0009 Monthly Gate >= 95%)

| Month | SWPP D | SWPP DF | MISO D | MISO DF | ERCO D | ERCO DF |
|---|---|---|---|---|---|---|
| `2025-01` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-02` | 672/672 (100.00% PASS) | 672/672 (100.00% PASS) | 672/672 (100.00% PASS) | 672/672 (100.00% PASS) | 672/672 (100.00% PASS) | 672/672 (100.00% PASS) |
| `2025-03` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-04` | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) |
| `2025-05` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-06` | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) |
| `2025-07` | 744/744 (100.00% PASS) | 720/744 (96.77% PASS) | 721/744 (96.91% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-08` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-09` | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) |
| `2025-10` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) |
| `2025-11` | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) | 720/720 (100.00% PASS) |
| `2025-12` | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 744/744 (100.00% PASS) | 696/744 (93.55% **FAIL**) | 696/744 (93.55% **FAIL**) |

## 4. Generation by Fuel (`217,641` Valid 2025 Observations)

All-blank fuel columns in EIA-930 (`0` valid observations and `QualityIssue.Code.MISSING` on every hour) are classified as **structurally non-reporting** and separated from missing-observation gate failures on active series (`>= 95%` annual threshold).

| Authority | Total Fuel Series | Active Series | Structurally Non-Reporting Series | 2025 Valid Fuel Obs | Active Gate Failures (<95%) |
|---|---:|---:|---:|---:|---|
| SWPP | 16 | 8 | 8 (`FUEL_PS, FUEL_SNB, FUEL_WNB, FUEL_BAT, FUEL_OES, FUEL_UES, FUEL_GEO, FUEL_UNK`) | 70,080 | None |
| MISO | 16 | 8 | 8 (`FUEL_OIL, FUEL_PS, FUEL_SNB, FUEL_WNB, FUEL_OES, FUEL_UES, FUEL_GEO, FUEL_UNK`) | 69,555 | None |
| ERCO | 16 | 9 | 7 (`FUEL_OIL, FUEL_PS, FUEL_SNB, FUEL_WNB, FUEL_OES, FUEL_GEO, FUEL_UNK`) | 78,006 | FUEL_UES (8,310/8,760 = 94.86%) |

## 5. Bilateral Interchange (`178,778` Valid 2025 Observations)

Pre-June 2025 `SIKE` non-existence in EIA-930 six-month CSVs (`absent_source_hour`) is tracked separately from reported blanks within source-present hours; ADR-0009 `>= 95%` gates evaluate valid observations over source-present hours while full-year `/ 8,760` percentages remain disclosed beside them.

| Authority | Counterparty | Valid Obs | Reported Blanks | Absent Source Hrs | Source-Present Hrs | Eligible % (>=95%) | Full-Year % | Status |
|---|---|---:|---:|---:|---:|---:|---:|---|
| SWPP | `AECI` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `EPE` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `ERCO` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `MISO` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `PNM` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `PSCO` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `SIKE` | 4,200 | 937 | 3,623 | 5,137 | 81.76% | 47.95% | **FAIL** |
| SWPP | `SPA` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `SPC` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `WACM` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| SWPP | `WAUW` | 7,829 | 931 | 0 | 8,760 | 89.37% | 89.37% | **FAIL** |
| MISO | `AECI` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `IESO` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `LGEE` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `MHEB` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `PJM` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `SIKE` | 24 | 5,112 | 3,624 | 5,136 | 0.47% | 0.27% | **FAIL** |
| MISO | `SOCO` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `SPA` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `SWPP` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| MISO | `TVA` | 8,760 | 0 | 0 | 8,760 | 100.00% | 100.00% | PASS |
| ERCO | `CEN` | 8,712 | 48 | 0 | 8,760 | 99.45% | 99.45% | PASS |
| ERCO | `SWPP` | 8,712 | 48 | 0 | 8,760 | 99.45% | 99.45% | PASS |

## 6. NOAA Weather Stations & Regional Composites (2025 Target)

### Regional Primary Composites (ADR-0009 Annual Gate >= 98%)

| Authority | Primaries (Min Required) | Excluded Backup | Usable / Expected | Coverage % | Gate Status | Renormalized Hrs | Insufficient Primaries Hrs |
|---|---|---|---|---:|---|---:|---:|
| SWPP | KOKC, KICT, KOMA (2/3) | `KAMA` | 8,746 / 8,760 | 99.84% | PASS | 121 | 14 |
| MISO | KMSP, KDTW, KMSY (2/3) | `KIND` | 8,744 / 8,760 | 99.82% | PASS | 85 | 16 |
| ERCO | KDFW, KIAH, KSAT, KMAF (3/4) | `KAUS` | 8,743 / 8,760 | 99.81% | PASS | 183 | 17 |

### Station Coverage (10 Primary Stations Gated >=95% Annual / >=90% Monthly; 3 Backups Informational)

| Station | GHCNh ID | Authority | Role | Warm-Up Selected | 2025 Annual Observed / Expected | Annual % | Lowest 2025 Month | Station Gate Status |
|---|---|---|---|---:|---:|---:|---|---|
| `KOKC` | `USW00013967` | SWPP | primary | 743 | 8,744 / 8,760 | 99.82% | `2025-09` (98.61%) | PASS |
| `KICT` | `USW00003928` | SWPP | primary | 736 | 8,711 / 8,760 | 99.44% | `2025-04` (96.11%) | PASS |
| `KOMA` | `USW00014942` | SWPP | primary | 740 | 8,666 / 8,760 | 98.93% | `2025-09` (96.11%) | PASS |
| `KAMA` | `USW00023047` | SWPP | backup | 744 | 8,715 / 8,760 | 99.49% | `2025-09` (97.08%) | Backup (Informational) |
| `KMSP` | `USW00014922` | MISO | primary | 738 | 8,682 / 8,760 | 99.11% | `2025-09` (95.69%) | PASS |
| `KDTW` | `USW00094847` | MISO | primary | 739 | 8,742 / 8,760 | 99.79% | `2025-09` (97.92%) | PASS |
| `KMSY` | `USW00012916` | MISO | primary | 738 | 8,729 / 8,760 | 99.65% | `2025-09` (98.33%) | PASS |
| `KIND` | `USW00093819` | MISO | backup | 744 | 8,742 / 8,760 | 99.79% | `2025-09` (98.61%) | Backup (Informational) |
| `KDFW` | `USW00003927` | ERCO | primary | 738 | 8,736 / 8,760 | 99.73% | `2025-09` (97.92%) | PASS |
| `KIAH` | `USW00012960` | ERCO | primary | 744 | 8,737 / 8,760 | 99.74% | `2025-09` (98.47%) | PASS |
| `KSAT` | `USW00012921` | ERCO | primary | 740 | 8,739 / 8,760 | 99.76% | `2025-09` (98.33%) | PASS |
| `KMAF` | `USW00023023` | ERCO | primary | 744 | 8,591 / 8,760 | 98.07% | `2025-10` (83.47%) | **FAIL** (months <90%: 2025-10) |
| `KAUS` | `USW00013904` | ERCO | backup | 743 | 8,739 / 8,760 | 99.76% | `2025-09` (98.33%) | Backup (Informational) |

## 7. Contiguous Missing-Data Gaps Strictly Exceeding 24 UTC Hours (> 24h)

| Category | Authority | Target Series / Station | Gap Start (UTC) | Last Missing Hour (UTC) | Resume Exclusive (UTC) | Missing Hours |
|---|---|---|---|---|---|---:|
| `bilateral_interchange` | ERCO | `ERCO-CEN` | `2025-12-03T06:00:00Z` | `2025-12-05T05:00:00Z` | `2025-12-05T06:00:00Z` | 48 |
| `bilateral_interchange` | ERCO | `ERCO-SWPP` | `2025-12-03T06:00:00Z` | `2025-12-05T05:00:00Z` | `2025-12-05T06:00:00Z` | 48 |
| `bilateral_interchange` | MISO | `MISO-SIKE` | `2025-06-01T05:00:00Z` | `2025-11-13T04:00:00Z` | `2025-11-13T05:00:00Z` | 3,960 |
| `bilateral_interchange` | MISO | `MISO-SIKE` | `2025-11-14T05:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 1,147 |
| `bilateral_interchange` | SWPP | `SWPP-AECI` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-AECI` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-AECI` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-AECI` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-EPE` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-EPE` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-EPE` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-EPE` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-ERCO` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-ERCO` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-ERCO` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-ERCO` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-MISO` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-MISO` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-MISO` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-MISO` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-PNM` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-PNM` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-PNM` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-PNM` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-PSCO` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-PSCO` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-PSCO` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-PSCO` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-SIKE` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SIKE` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-SIKE` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SIKE` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-SPA` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SPA` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-SPA` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SPA` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-SPC` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SPC` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-SPC` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-SPC` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-WACM` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-WACM` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-WACM` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-WACM` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `bilateral_interchange` | SWPP | `SWPP-WAUW` | `2025-09-26T05:00:00Z` | `2025-09-28T04:00:00Z` | `2025-09-28T05:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-WAUW` | `2025-11-02T05:00:00Z` | `2025-11-03T05:00:00Z` | `2025-11-03T06:00:00Z` | 25 |
| `bilateral_interchange` | SWPP | `SWPP-WAUW` | `2025-11-14T06:00:00Z` | `2025-11-16T05:00:00Z` | `2025-11-16T06:00:00Z` | 48 |
| `bilateral_interchange` | SWPP | `SWPP-WAUW` | `2025-12-01T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 738 |
| `electricity_core` | ERCO | `ERCO:D` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `electricity_core` | ERCO | `ERCO:DF` | `2025-12-05T06:00:00Z` | `2025-12-07T05:00:00Z` | `2025-12-07T06:00:00Z` | 48 |
| `electricity_core` | ERCO | `ERCO:NG` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `electricity_core` | ERCO | `ERCO:TI` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_BAT` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_COL` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_NG` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_NUC` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_OTH` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_SUN` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_UES` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_UES` | `2025-12-15T06:00:00Z` | `2025-12-31T23:00:00Z` | `2026-01-01T00:00:00Z` | 402 |
| `fuel_generation` | ERCO | `ERCO:FUEL_WAT` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | ERCO | `ERCO:FUEL_WND` | `2025-12-04T06:00:00Z` | `2025-12-06T05:00:00Z` | `2025-12-06T06:00:00Z` | 48 |
| `fuel_generation` | MISO | `MISO:FUEL_BAT` | `2025-01-01T00:00:00Z` | `2025-01-15T04:00:00Z` | `2025-01-15T05:00:00Z` | 341 |
| `weather_station_primary` | ERCO | `KMAF` | `2025-10-10T15:00:00Z` | `2025-10-15T14:00:00Z` | `2025-10-15T15:00:00Z` | 120 |
| `weather_station_primary` | SWPP | `KICT` | `2025-04-12T12:00:00Z` | `2025-04-13T15:00:00Z` | `2025-04-13T16:00:00Z` | 28 |

## 8. Accounting Residuals & Partial Component Sums

In EIA-930 `BALANCE` reports, `Total Interchange (TI)` represents net exports (`Demand ~ Net Generation - Total Interchange`), so the accounting balance residual is signed `D - (NG - TI)` (`= D - NG + TI`). Missing fuel or bilateral observations are never zero-filled.

### Balance Accounting Residual: `D - (NG - TI)` (MW)

| Authority | Paired Hours | Zero Residual Hrs | Min (MW) | Median (MW) | Mean (MW) | Median Abs (MW) | P95 Abs (MW) | Max Abs (MW) | Max (MW) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| SWPP | 8,760 | 4,895 | -7175 | 0.0 | -33.75 | 0.0 | 51.0 | 10663 | 10663 |
| MISO | 8,737 | 0 | -3499 | -1620.0 | -1633.7 | 1620.0 | 2438.2 | 3499 | -373 |
| ERCO | 8,712 | 4,920 | -185 | 0.0 | 0.13 | 0.0 | 1.0 | 185 | 82 |

### Partial Component Sums: `sum(fuel) - NG` and `sum(bilateral) - TI`

| Comparison | Authority | Aggregate Hrs | Complete-Active Hrs | Complete Median Abs Diff (MW) | Partial Hrs | Partial Median Abs Diff (MW) | Zero-Component Hrs |
|---|---|---:|---:|---:|---:|---:|---:|
| Fuel Sum vs NG | SWPP | 8,760 | 8,760 | 1.0 | 0 | N/A | 0 |
| Fuel Sum vs NG | MISO | 8,737 | 8,396 | 1.0 | 341 | 1.0 | 0 |
| Fuel Sum vs NG | ERCO | 8,712 | 8,310 | 1.0 | 402 | 1.0 | 0 |
| Bilateral Sum vs TI | SWPP | 8,760 | 4,200 | 42.0 | 3,629 | 70.0 | 931 |
| Bilateral Sum vs TI | MISO | 8,760 | 24 | 76.0 | 8,736 | 0.0 | 0 |
| Bilateral Sum vs TI | ERCO | 8,712 | 8,688 | 0.0 | 0 | N/A | 24 |

## 9. Read-Only Backup-Station Sensitivity (`KAMA`, `KIND`, `KAUS`)

Backup stations remain strictly excluded from `WeatherProxyMembership` and `AuthorityWeatherHour`. This diagnostic measures backup coverage during primary composite missing hours and overlapping-hour temperature differences (`backup - primary`).

| Authority | Backup ICAO (`GHCNh`) | Backup Annual Coverage | Primary Composite Missing Hrs | Backup Available During Gaps | Gap Hrs Recoverable w/ Backup | Unrecoverable Even w/ Backup | Overlap Hrs | Mean Diff (C) | Median Abs Diff (C) | P95 Abs Diff (C) | Max Abs Diff (C) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| SWPP | `KAMA` (`USW00023047`) | 8,715/8,760 (99.49%) | 14 | 1 | 1 | 13 | 8,714 | 0.73 | 2.37 | 7.41 | 25.5 |
| MISO | `KIND` (`USW00093819`) | 8,742/8,760 (99.79%) | 16 | 6 | 5 | 11 | 8,736 | -1.44 | 2.37 | 6.87 | 14.87 |
| ERCO | `KAUS` (`USW00013904`) | 8,739/8,760 (99.76%) | 17 | 4 | 4 | 13 | 8,735 | 0.13 | 1.4 | 4.47 | 10.28 |

## 10. Reported-Demand Stale-Run & Outlier Diagnostics (ADR-0064, `stale-run-6h-tukey-3iqr-nonpositive-v1`)

Post-selection diagnostics detect contiguous `>=6h` identical reported-demand (`D`) runs and exact Tukey extreme (`[Q1 - 3*IQR, Q3 + 3*IQR]`) or non-positive (`D <= 0`) outliers without mutating raw source or selection records.

| Authority | Stale Runs (>=6h) | Stale Hours | Max Run (h) | Outliers | Total Flagged Hrs | Raw D Annual | Clean D Annual | Warm-Up Flagged |
|---|---:|---:|---:|---:|---:|---|---|---:|
| SWPP | 18 | 694 | 155 | 1 | 695 | 8,760/8,760 (100.00%) | 8,065/8,760 (92.07%) | 0 |
| MISO | 0 | 0 | 0 | 0 | 0 | 8,737/8,760 (99.74%) | 8,737/8,760 (99.74%) | 0 |
| ERCO | 0 | 0 | 0 | 0 | 0 | 8,712/8,760 (99.45%) | 8,712/8,760 (99.45%) | 0 |

### Contiguous Repeated-Value Demand Runs (`>= 6` UTC Hours)

| Authority | Start (UTC) | Last Hour (UTC) | End Exclusive (UTC) | Hours | Repeated D (MW) |
|---|---|---|---|---:|---:|
| SWPP | `2025-02-18T06:00:00Z` | `2025-02-19T05:00:00Z` | `2025-02-19T06:00:00Z` | 24 | 42,374 |
| SWPP | `2025-02-19T19:00:00Z` | `2025-02-20T05:00:00Z` | `2025-02-20T06:00:00Z` | 11 | 44,644 |
| SWPP | `2025-03-20T17:00:00Z` | `2025-03-21T04:00:00Z` | `2025-03-21T05:00:00Z` | 12 | 31,987 |
| SWPP | `2025-03-21T09:00:00Z` | `2025-03-22T04:00:00Z` | `2025-03-22T05:00:00Z` | 20 | 28,770 |
| SWPP | `2025-03-24T05:00:00Z` | `2025-03-25T04:00:00Z` | `2025-03-25T05:00:00Z` | 24 | 25,599 |
| SWPP | `2025-04-10T19:00:00Z` | `2025-04-12T04:00:00Z` | `2025-04-12T05:00:00Z` | 34 | 31,029 |
| SWPP | `2025-04-14T15:00:00Z` | `2025-04-16T04:00:00Z` | `2025-04-16T05:00:00Z` | 38 | 30,635 |
| SWPP | `2025-05-19T16:00:00Z` | `2025-05-24T04:00:00Z` | `2025-05-24T05:00:00Z` | 109 | 33,813 |
| SWPP | `2025-05-27T05:00:00Z` | `2025-05-28T04:00:00Z` | `2025-05-28T05:00:00Z` | 24 | 26,572 |
| SWPP | `2025-06-16T14:00:00Z` | `2025-06-18T04:00:00Z` | `2025-06-18T05:00:00Z` | 39 | 33,630 |
| SWPP | `2025-06-18T05:00:00Z` | `2025-06-19T04:00:00Z` | `2025-06-19T05:00:00Z` | 24 | 38,722 |
| SWPP | `2025-07-10T18:00:00Z` | `2025-07-11T04:00:00Z` | `2025-07-11T05:00:00Z` | 11 | 47,720 |
| SWPP | `2025-07-11T05:00:00Z` | `2025-07-12T04:00:00Z` | `2025-07-12T05:00:00Z` | 24 | 48,701 |
| SWPP | `2025-07-14T14:00:00Z` | `2025-07-15T04:00:00Z` | `2025-07-15T05:00:00Z` | 15 | 36,885 |
| SWPP | `2025-10-07T19:00:00Z` | `2025-10-11T04:00:00Z` | `2025-10-11T05:00:00Z` | 82 | 33,915 |
| SWPP | `2025-10-12T05:00:00Z` | `2025-10-13T04:00:00Z` | `2025-10-13T05:00:00Z` | 24 | 33,915 |
| SWPP | `2025-12-15T19:00:00Z` | `2025-12-22T05:00:00Z` | `2025-12-22T06:00:00Z` | 155 | 37,455 |
| SWPP | `2025-12-22T06:00:00Z` | `2025-12-23T05:00:00Z` | `2025-12-23T06:00:00Z` | 24 | 30,854 |

### Extreme Demand Outliers (`D <= 0` or Outside `[Q1 - 3*IQR, Q3 + 3*IQR]`)

| Authority | UTC Hour | D (MW) | DF (MW) | NG (MW) | TI (MW) | D - (NG - TI) | Trigger | Tukey Fence [Lower, Upper] (MW) |
|---|---|---:|---:|---:|---:|---:|---|---|
| SWPP | `2025-06-21T09:00:00Z` | 1,505 | 36,741 | 34,810 | 33,305 | 0 | `below_tukey_extreme_fence` | [8,927.00, 58,812.50] |

### Monthly Clean-Demand Coverage (Months with Flagged Hours)

| Authority | UTC Month | Raw D | Flagged Hrs (Stale / Outlier) | Clean D | Clean % | >=95% Reference |
|---|---|---:|---|---:|---:|---|
| SWPP | `2025-02` | 672/672 | 35 (35 / 0) | 637/672 | 94.79% | Below 95% |
| SWPP | `2025-03` | 744/744 | 56 (56 / 0) | 688/744 | 92.47% | Below 95% |
| SWPP | `2025-04` | 720/720 | 72 (72 / 0) | 648/720 | 90.00% | Below 95% |
| SWPP | `2025-05` | 744/744 | 133 (133 / 0) | 611/744 | 82.12% | Below 95% |
| SWPP | `2025-06` | 720/720 | 64 (63 / 1) | 656/720 | 91.11% | Below 95% |
| SWPP | `2025-07` | 744/744 | 50 (50 / 0) | 694/744 | 93.28% | Below 95% |
| SWPP | `2025-10` | 744/744 | 106 (106 / 0) | 638/744 | 85.75% | Below 95% |
| SWPP | `2025-12` | 744/744 | 179 (179 / 0) | 565/744 | 75.94% | Below 95% |

## 11. Honest Limitations & Analytical Scope Caveats

1. **Failed gates remain failures:** Passing ingestion/selection checks does not waive ADR-0009 thresholds; `ERCO` December 2025 `D`/`DF` (`93.55%`), `ERCO` `FUEL_UES` (`94.86%`), `SWPP` bilateral interchange (`738h` December outage + `SIKE`), `MISO-SIKE` (`0.47%`), and `KMAF` October 2025 (`83.47%`) are explicitly retained and surfaced alongside downstream metrics.
2. **Zero fabrication or interpolation:** Missing EIA values retain `QualityIssue(MISSING)` / `absent_source_hour`, insufficient-primary weather hours retain `NULL`, and partial component sums exclude unreported contributors without zero-fill.
3. **Regional airport proxies:** NOAA composite temperatures represent reviewed equal-weight point observations across selected airport stations (`KOKC`/`KICT`/`KOMA`, `KMSP`/`KDTW`/`KMSY`, `KDFW`/`KIAH`/`KSAT`/`KMAF`), not balancing-authority-wide meteorological exposure or historical forecasts.
4. **Retrospective archive status:** Archived EIA-930 observations and forecasts may incorporate post-publication revisions and lack verified historical forecast issue timestamps.
