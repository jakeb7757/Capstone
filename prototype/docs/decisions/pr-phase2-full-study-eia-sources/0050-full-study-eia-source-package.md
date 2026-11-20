# ADR-0050: Build the full-study EIA source package

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-20. The developer replied “ADR approved” to the request for approval of this decision and its implementation file plan.

## Context

PR #31 completed reviewed bilateral interchange selection for the SWPP development week. The [Phase 2 roadmap](../../IMPLEMENTATION_PLAN.md) now calls for full-year inputs for SWPP, MISO, and ERCO. [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) approves using official EIA bulk files and bounded workbook supplements. [ADR-0007](../pr-phase0-design/0007-time-conventions.md) governs UTC identity. [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md) approves frozen extracts and official-source rebuild tools. EIA supplies BALANCE CSVs, INTERCHANGE CSVs, and individual BA workbooks. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

A read-only probe verified the size and SHA-256 of all seven October 27, 2026 source parents against the saved acquisition metadata. It also verified the cached workbook extracts against their recorded lineage hashes. The following counts describe raw target-scope CSV rows and supplemental workbook hours in those saved files. A raw row can contain a blank reported value.

| Reporter | BALANCE CSV rows | INTERCHANGE CSV rows | Workbook hours at start of 2025 | Workbook December 2024 hours |
|---|---:|---:|---:|---:|
| SWPP | 8,754 | 92,671 | 6 | 744 |
| MISO | 8,755 | 83,926 | 5 | 744 |
| ERCO | 8,754 | 17,508 | 6 | 744 |

All three workbooks have a `Published Hourly Data` sheet. At the first 2025 interval, each original worksheet has the UTC hour-ending serial `45658.041666666664` at `B83325`. Both 2025 daylight-saving transitions and the final UTC-year interval fall within the bulk scope.

## Decision

1. Freeze the electricity part of the study from the seven saved acquisitions: January–June and July–December 2025 BALANCE and INTERCHANGE CSVs and the three BA workbooks. Require matching parent hashes, sizes, and saved public acquisition evidence. Record each official URL, acquisition timestamp, product and parent identity in a versioned manifest. A mismatched parent fails exact rebuild before publication of package files.
2. For each CSV retain the original header and every reported row for SWPP, MISO, or ERCO with canonical UTC interval start in `[2025-01-01T00:00Z, 2026-01-01T00:00Z)`. Reuse the development CSV parser and hour-ending conversion from ADRs [0026](../pr-phase1-eia-import/0026-eia-balance-csv-contract.md) and [0048](../pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md). Preserve whole row spans in parent order, including blank or malformed values, duplicate records, and conflicts. Store a compressed locator table for each CSV with the logical parent ordinal and physical start/end lines. Retain bilateral rows as reported by the three study authorities, with the original counterparty and sign.
3. For each workbook retain `Published Hourly Data` rows for canonical starts in `[2024-12-01T00:00Z, 2025-01-01T00:00Z)` and the leading 2025 UTC boundary hours. The target supplement ends before `2025-01-01T06:00Z` for SWPP and ERCO and before `2025-01-01T05:00Z` for MISO. Resolve the worksheet by name and read cell tokens from the original workbook. Preserve the original UTC serial, sheet name, row number, ordered column references, headers and cell values. Decode the serial using the declared Excel epoch and derive UTC interval start by subtracting one hour. Record the decoding contract and retain reported, adjusted, and imputed cells as distinct source fields. The scope of the supplement comes from the declared time windows. Missing rows or cells later in 2025 remain visible, and any overlap within the declared supplement retains both original records.
4. Write one versioned manifest for the seven compressed extracts and four compressed CSV locator tables. Record scopes, counts, extraction versions, hashes of compressed and uncompressed content, and worksheet header-to-column mappings. Build deterministically with a fixed serialization and compression configuration, and verify frozen package integrity with an offline command. Report warm-up and target counts separately. Existing development packages retain their current contract.

The increment ends at verified source extracts. EIA import and quality reporting, annual fuel and counterparty eligibility, NOAA packaging, and network retrieval for exact rebuild follow in separate tasks.

## Alternatives Considered

- Import directly from the national archives. This avoids creating extracts and requires large upstream files at preparation time. The approved frozen package keeps the reviewer independent of that transfer and of source changes.
- Ship only normalized MW tables. This saves space and simplifies reads but omits rejected input and source details needed for audit.
- Extend the development package identity to accept arbitrary dates and authorities. It would change the scope and validation assumptions of existing development commands and their replay evidence. A versioned study manifest can reuse their parsing primitives while preserving their published scope.
- Turn every missing 2025 key into a workbook lookup. This expands the supplement beyond the documented boundary and changes how archive gaps and revisions are interpreted.

## Rationale

Seven bounded extracts provide all approved electricity source families for the three authorities while retaining traceability to the originals. The fixed workbook windows recover December 2024 warm-up and the 17 leading target intervals omitted by the bulk partition. Separate locator formats reflect how CSV logical records and workbook cells are addressed in the original files.

## Consequences

Worksheet parsing must preserve cell identity even when columns are sparse or numeric cells are styled as dates. Compact locator tables keep the compressed package reviewable within the ADR-0017 study budget. Measure the actual size before staging. Fresh official downloads can have different hashes, which requires separate vintage review. The 26,280 expected target authority-hours and 2,232 expected warm-up authority-hours are calendar denominators. Source-row totals and usable observations have their own counts.

## Verification

- Build twice from hash-verified parents and compare the generated bytes and manifests. Verify a clean copy with only the frozen artifacts. Confirm the four original CSV headers, all retained row spans, locator membership, all three worksheet names, cell/row mappings, and the `B83325` UTC anchors against the parents.
- Reconcile the 26,263 raw BALANCE rows, 194,105 raw INTERCHANGE rows, 17 leading 2025 workbook rows and 2,232 warm-up workbook rows. Check the separate expected-hour counts and UTC end boundary. Report any differences and measure package size.
- Exercise bad parent hashes, untrusted acquisition metadata, corrupt package/locator files, sparse worksheet cells, malformed timestamps, blank and conflicting values, out-of-scope reporters and UTC intervals, and a differing existing output. Verify exact repeated rebuild on the project runtime.
- Run the new source tests, the existing EIA and bilateral source tests, `manage.py check`, and `git diff --check`. Compare the development package verification against the current baseline.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_study.py`, `prototype/gridforecast/ingestion/eia_workbook.py` | Build and verify the study package and retain original workbook cells and locators. |
| `prototype/gridforecast/management/commands/build_eia_study.py`, `prototype/gridforecast/management/commands/verify_eia_study.py` | Expose offline build from saved original parents and offline verification of frozen extracts. |
| `prototype/gridforecast/tests/test_eia_study.py` | Test scope, provenance, deterministic rebuild, and integrity failures. |
| `prototype/data/study/eia-2025/` | Add `manifest.json`, `.gitattributes`, `README.md`, four compressed CSV extracts with locator tables, and three compressed workbook extracts. |
| `prototype/README.md` | Document the saved parent inputs, frozen verification, and rebuild commands. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval and verification. |
