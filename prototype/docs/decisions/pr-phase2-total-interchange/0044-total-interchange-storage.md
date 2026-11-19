# ADR-0044: Store reported total interchange as exact signed whole MW

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request for approval of this decision and its listed implementation scope.

## Context

[ADR-0005](../pr-phase0-design/0005-relational-record-families.md) requires separate total and bilateral interchange families. [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) governs use of the official archives and workbook supplements. [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md) uses the reporting authority's signed total as a lagged regression input. The approved whole-MW storage decisions for the other electricity families do not cover interchange.

In EIA data, negative interchange is net inflow and positive interchange is net outflow from the reporting authority's perspective. EIA publishes hourly totals in its BALANCE files and hourly flows with individual neighbors in its INTERCHANGE files. EIA collects the total earlier than the bilateral reports, so the observed series can differ. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

A read-only profile verified the hashes of two saved 2025 BALANCE parents, three authority workbooks and their three saved extracts. Every populated reported total passed the existing exact whole-MW parser. The bulk and workbook values agreed at every overlapping 2025 hour, including blanks. Including workbook-only UTC-boundary hours produced these results.

| Reporting authority | Populated 2025 hours | Blank reported cells | Negative values | Reported zeros | Range (MW) | Workbook-only 2025 hours |
|---|---:|---:|---:|---:|---:|---:|
| SWPP | 8,760 | 0 | 3,138 | 3 | −4,061 to 33,305 | 6 |
| MISO | 8,760 | 0 | 6,939 | 1 | −11,027 to 5,234 | 5 |
| ERCO | 8,712 | 48 | 5,007 | 113 | −937 to 1,012 | 6 |

Each authority also had 744 populated December 2024 warm-up hours. The committed SWPP week has 168 reported totals, including 59 negative values and no reported zeros, ranging from −1,087 to 1,389 MW. All 168 totals match the verified BALANCE parent by UTC hour, original label and parent record. The first hour is `15` MW at `2025-07-07T00:00Z`, with the original UTC hour-ending label `07/07/2025 1:00:00 AM` at parent record `216567`. This profile describes the saved snapshot.

## Decision

Add a `total_interchange` family to `SeriesDefinition` with product `TI` and units `MW`. Add a separate `TotalInterchangeObservation` model with protected references to the series, reporting authority-hour and source record. The logical key is the reporting authority and canonical UTC interval. The candidate key is series, authority-hour and source record. Distinct source records can therefore preserve equal or conflicting revisions for the same hour under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md). Reuse `AuthorityHour` and the existing source lineage under [ADR-0007](../pr-phase0-design/0007-time-conventions.md).

Accept the reported field `Total Interchange (MW)` from BALANCE CSVs and `Total interchange` from authority workbook extracts. Enforce the allowed family/product/unit combination, candidate uniqueness and approved field names in SQLite. Reuse the existing electricity model validation to require matching series and hour authorities, the correct series family, exact agreement with the retained raw field and immutable candidate evidence.

Store the normalized value in a Django `BigIntegerField` using the existing `parse_whole_mw()` policy. Preserve negatives, positives and zeros exactly as reported. Blank, malformed, non-integral and out-of-range values are ineligible for a numeric candidate and remain available in raw evidence. Accept only the reported total field for candidates. The adjusted and imputed totals, `Sum(Valid DIBAs) (MW)` and individual neighbor values remain source evidence for their own purposes.

The proposed implementation covers the storage model, migration and schema validation. A subsequent task will define import execution and source-linked diagnostics. Reviewed selection, bilateral storage and full-study preparation and quality verification have their own review scopes.

## Alternatives Considered

- Use a fixed-scale decimal. Every inspected reported value is integral, and the saved sources offer no basis for choosing a scale. Floating-point storage would lose the guarantee of exact signed 64-bit values.
- Derive the total from bilateral records or use `Sum(Valid DIBAs) (MW)`. That would replace the reported total with a value affected by neighbor coverage and differences between the two reporting processes.
- Store total and bilateral interchange in one table with an optional counterparty. The two families have different keys and source contracts. An optional counterparty complicates uniqueness rules for hourly totals and invites unintended joins.

## Rationale

The dedicated family keeps the reporting authority's signed total available for the existing regression design and allows later analysis of discrepancies with component flows. The existing source record and UTC hour link preserve the evidence needed to trace each value. The same exact integer parser and immutable candidate pattern already used for generation keep the Django schema and validation straightforward.

## Consequences

SQLite may rebuild the series table when its check constraint changes. Existing series, candidate rows, decisions and saved analysis references must survive the migration. The 48 blank ERCO cells remain visible as missing evidence during preparation. A future source with fractional reported totals would need a reviewed precision decision before those values could enter numeric analysis. Coverage and physical consistency will be assessed under [ADR-0009](../pr-phase0-design/0009-quality-gates.md).

## Verification

- Test that candidates preserve reported negatives, positives and zeros and accept both reported field names. Test wrong family, mismatched authority, missing field, raw-value mismatch, immutability, invalid or fractional input, signed bounds and rejection of adjusted, imputed and bilateral fields.
- Test database constraints on series combinations, field names and candidate uniqueness. Verify that distinct revisions can share a series and hour, and that an identical series/hour/source candidate is rejected. Trace at least the authentic `15` MW anchor to the verified extract, its original locator and canonical UTC hour.
- Run Django system and migration-drift checks and the electricity, authority-spine, selection, EIA import and slice tests. Apply the migration to a disposable copy of a prepared SQLite database. Check existing application rows, foreign keys, SQLite integrity and the prepared reliability HTTP response before and after migration. Verify the ordinary database digest is unchanged.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/electricity.py`, `prototype/gridforecast/models/__init__.py` | Add the `TI` series and the candidate model. Register the model for Django discovery. |
| `prototype/gridforecast/migrations/0013_total_interchange.py` | Create the candidate table and extend the series constraint. |
| `prototype/gridforecast/tests/test_electricity.py`, `prototype/gridforecast/tests/test_authority_spine.py` | Verify model behavior, storage constraints, authentic lineage and Django discovery. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval, index the decision and document verification. |
