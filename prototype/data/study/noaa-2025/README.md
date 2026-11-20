# Frozen NOAA GHCNh v1.1 weather sources (Dec 2024 warm-up and 2025)

This package preserves raw extracted observations from the official NOAA/NCEI Global Historical Climatology Network - Hourly (GHCNh v1.1) archives and HOMR station-identity responses across all 13 approved ADR-0008 stations (10 primaries across SWPP, MISO, ERCO plus 3 backup sensitivity stations).

- Dataset: https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly
- Metadata: https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01688
- License / Reuse: CC0-1.0 (retain NOAA attribution and actual acquisition dates in [manifest.json](manifest.json)).
- Study scope: December 2024 warm-up `[2024-12-01T00:00Z, 2025-01-01T00:00Z)` and 2025 target `[2025-01-01T00:00Z, 2026-01-01T00:00Z)`.

## Station row counts (raw reports, before QC/selection)

| ICAO | GHCNh ID | Authority | Role | NCDC Station ID | Dec 2024 Rows | 2025 Rows |
|---|---|---|---|---|---:|---:|
| KOKC | `USW00013967` | SWPP | primary | 10009317 | 1,202 | 13,196 |
| KICT | `USW00003928` | SWPP | primary | 10004615 | 1,119 | 13,157 |
| KOMA | `USW00014942` | SWPP | primary | 20013226 | 1,183 | 13,102 |
| KAMA | `USW00023047` | SWPP | backup | 20025849 | 1,064 | 13,805 |
| KMSP | `USW00014922` | MISO | primary | 20010769 | 1,283 | 13,380 |
| KDTW | `USW00094847` | MISO | primary | 20009972 | 1,383 | 14,403 |
| KMSY | `USW00012916` | MISO | primary | 20008704 | 1,231 | 13,338 |
| KIND | `USW00093819` | MISO | backup | 20006268 | 1,289 | 13,521 |
| KDFW | `USW00003927` | ERCO | primary | 20025974 | 1,179 | 12,892 |
| KIAH | `USW00012960` | ERCO | primary | 20024558 | 1,179 | 12,767 |
| KSAT | `USW00012921` | ERCO | primary | 20024426 | 1,191 | 13,249 |
| KMAF | `USW00023023` | ERCO | primary | 20025211 | 1,099 | 12,283 |
| KAUS | `USW00013904` | ERCO | backup | 20024650 | 940 | 10,372 |
| **Total** | **13 stations** | **3 BAs** | **10 primary + 3 backup** | — | **15,342** | **169,465** |

- Manifest SHA-256: `ee29df191b59d90081551fc14479db5120b2597366715bdf4ad2990bca835a37`
- Verified stored extract/HOMR/locator/manifest bytes: `14,590,247`
- Clock & unit contract: UTC observation minutes (`DATE` matches ASCII `Year..Minute`); exact original temperatures preserved in `.psv.gz` without unit conversion or interpolation. Offline checks: `python manage.py verify_noaa_study` ([ADR-0056](../../../docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)).
