# EIA-930 SWPP bilateral interchange development sample

This package contains the original header and all SWPP-reported INTERCHANGE rows with UTC interval starts from July 7, 2025 at 00:00 through July 14, 2025 at 00:00, end exclusive. The U.S. Energy Information Administration's Form EIA-930 archive reports the flows from SWPP's perspective. Negative values indicate net inflow. Positive values indicate net outflow. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

- `interchange.csv.gz` preserves the exact selected CSV bytes. The 1,848 rows contain 583 negative, 200 zero, and 1,065 positive values from 11 counterparties, with 168 distinct hours per counterparty.
- `records.json` preserves the scope, parent and extract hashes, and the original record ordinals and line spans. At UTC interval start `2025-07-07T00:00Z`, parent record 1085892 reports `-157` MW from SWPP's perspective for the tie with MISO.
- `retrieval.json` records the original [July–December 2025 INTERCHANGE CSV](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_INTERCHANGE_2025_Jul_Dec.csv) acquisition at `2026-10-27T12:57:13Z`. The 104,382,552-byte parent has SHA-256 `6e9a627d9266975a65cf6a14f39a532332288d06c0ec1c228200585beecf13be`.

The [prototype README](../../../README.md#import-reported-bilateral-interchange-for-the-development-week) gives import and rebuild commands. This sample supports development on the SWPP week. [ADR-0048](../../../docs/decisions/pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md)
