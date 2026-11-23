# Frozen EIA-930 electricity sources for 2025

This package contains extracts of the official U.S. Energy Information Administration Form EIA-930 archives retrieved on October 27, 2026. It covers SWPP, MISO, and ERCO. The [manifest](manifest.json) records each parent URL, retrieval time, size, and SHA-256, plus extract and locator identities. The [prototype README](../../../README.md#verify-or-rebuild-frozen-packages-offline) documents the offline verification and rebuild commands. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html), [EIA reuse terms](https://www.eia.gov/about/copyrights_reuse.php)

## Files

- `EIA930_*_2025_*.csv.gz` files preserve the original CSV headers and record spans. An accompanying `.locators.csv.gz` table maps each logical extract record to the corresponding logical parent record and inclusive physical line range. The headers are logical record 1. BALANCE includes demand, archived demand forecasts, aggregate and fuel net generation, and reported total interchange. INTERCHANGE preserves each studied reporter's bilateral values and counterparty codes.
- `SWPP.cells.jsonl.gz`, `MISO.cells.jsonl.gz`, and `ERCO.cells.jsonl.gz` preserve sparse rows from each original `Published Hourly Data` sheet. Each line contains the original `row` number and a `cells` object keyed by worksheet column. A cell's value is its original scalar text, with shared strings resolved. A `null` is an explicit cell with no value. An omitted key means that cell reference is absent. Use the ordered column-to-header list and Excel epoch in the manifest to interpret the values. The UTC hour-ending serial at `B83325` is `45658.041666666664` in all three workbooks, corresponding to the interval beginning `2025-01-01T00:00Z`.

## Scope and counts

| Reporter | Target BALANCE CSV rows | Target INTERCHANGE CSV rows | Target workbook rows | Warm-up workbook rows |
|---|---:|---:|---:|---:|
| SWPP | 8,754 | 92,671 | 6 | 744 |
| MISO | 8,755 | 83,926 | 5 | 744 |
| ERCO | 8,754 | 17,508 | 6 | 744 |

UTC interval starts are one hour before the original ending labels. The target window is `[2025-01-01T00:00Z, 2026-01-01T00:00Z)`. The 17 early January workbook rows supply the leading hours omitted from the bulk partition. December 2024 warm-up has a separate denominator. Raw data, locator tables, and the manifest total 4,433,445 stored bytes. Blank fields, signed values, and source revisions remain visible. The counts describe raw evidence. Usable observations and archived forecast reliability will be assessed during later preparation and analysis. [ADR-0050](../../../docs/decisions/pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md)
