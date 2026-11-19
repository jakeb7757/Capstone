# ADR-0047: Store bilateral interchange by reporting authority and counterparty

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request for approval of this decision and its listed implementation scope.

## Context

[ADR-0005](../pr-phase0-design/0005-relational-record-families.md) requires separate aggregate and bilateral interchange records. [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) covers the official bulk archives and workbook supplements. The `Authority` table currently represents the three study reporters and their operating clocks. EIA's bilateral files also identify neighbors outside the study. EIA reports each flow from the reporting authority's perspective. Negative values indicate net inflow and positive values indicate net outflow. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

A read-only profile checked both archived 2025 INTERCHANGE CSV hashes against retrieval metadata and checked the three workbook and extract hashes against their saved metadata and lineage. Each populated studied value passed the existing exact whole-MW parser. The bulk CSV stores the reporter in `Balancing Authority`, the neighbor in `Directly Interconnected Balancing Authority`, and the value in `Interchange (MW)`. The workbook extracts use `BA` for the reporter and a separate column named for each neighbor. Every inspected bulk neighbor code had two to four uppercase ASCII letters or digits. The bulk files had no duplicate reporter, neighbor, and UTC-start keys for the three study authorities during calendar 2025 UTC.

| Reporter | Numeric bulk values | Blank bulk cells | Negative bulk values | Reported bulk zeros | Additional numeric workbook keys |
|---|---:|---:|---:|---:|---:|
| SWPP | 82,430 | 10,241 | 26,529 | 14,404 | 60 |
| MISO | 78,819 | 5,107 | 48,746 | 50 | 45 |
| ERCO | 17,412 | 96 | 8,150 | 1,863 | 12 |

These are saved-source counts for 2025 UTC. Blank cells count existing source rows. Expected hours without a source row require a separate coverage check. The SWPP development week has 1,848 numeric bilateral records across 11 neighbors and 168 UTC hours. At `2025-07-07T00:00:00Z`, SWPP reported `-157` MW with MISO at July–December INTERCHANGE parent record `1085892`. MISO reported `157` MW with SWPP at parent record `610930`. Both preserve the UTC hour-ending label `07/07/2025 1:00:00 AM`. A record ordinal here counts the CSV header as record 1.

## Decision

Add a `bilateral_interchange` family and `BI` product to `SeriesDefinition`. Store `counterparty_code` as a four-character-capacity field with an empty string for existing families. Enforce the family, product, units, and presence or absence of a counterparty in the database. Extend series uniqueness to `(authority, family, product, counterparty_code)`. Model validation requires a two- to four-character uppercase ASCII alphanumeric code distinct from the reporter's code. Store the reported neighbor code directly, so neighbors outside the study need no `Authority` row or hour spine. The ordered pair identifies the reporting perspective. Include the counterparty in the bilateral series' display string and protect it from edits with the other series identifiers.

Add `BilateralInterchangeObservation` with protected links to the series, reporting authority-hour, and source record. The logical key is `(reporting authority, counterparty code, UTC interval start)`. Enforce candidate uniqueness on `(series, authority_hour, source_record)`. Distinct source records can preserve equal or conflicting values. Both reporting perspectives can coexist, and each retains its original signed value. The reporting authority-hour remains the same independent spine used by demand. [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) and [ADR-0007](../pr-phase0-design/0007-time-conventions.md) govern revision identity and time normalization.

Reuse the exact whole-MW parser and `BigIntegerField` for signed values, including source-reported zero. Model validation checks that the series family and reporting hour agree, the original UTC hour-ending label maps to the linked hour, and the named raw field matches the exact stored value. For a bulk row, require the exact reporter and counterparty fields and read `Interchange (MW)`. For a workbook extract row, require the `BA` reporter field and read the field whose name is the exact counterparty code. Validate the UTC ending label using the source format, including the UTC ISO datetime used in saved workbook extracts. Preserve raw evidence for blank, malformed, fractional, and out-of-range values. A later ingestion decision will govern package verification, workbook neighbor-column identification and diagnostics.

## Alternatives Considered

- Use a foreign key from the series to `Authority` for the counterparty. The supported authority codes and required operating clocks are specific to the study reporters. A new shared BA catalog or expansion of the study authority model would add reference data and migration work for this increment.
- Encode the counterparty in `product`. This would combine the EIA product and neighbor into one string and complicate product validation and queries.
- Normalize pairs to a single undirected series. That would require reconciling separate reports and choosing whose values and signs to keep, losing original reporting evidence.

## Rationale

Keeping the counterparty in the series key allows the existing series-and-hour structure to represent multiple neighbors and independent revisions. A dedicated observation model retains the source perspective and the exact MW value. Distinct series also give a future review task a natural key for neighbor-specific coverage and selection.

## Consequences

SQLite may rebuild the series table to replace its constraints. The migration must preserve all existing series IDs and their references. Bilateral records create multiple candidates per reporting hour, so later analytical joins must use explicit series keys or a deliberate reduction. Observed blanks, absent hours, and failed coverage remain separate evidence under [ADR-0009](../pr-phase0-design/0009-quality-gates.md). A later source with fractional values or longer codes would need a reviewed expansion. The scope below covers storage and model validation. Bounded acquisition/import, reviewed selection, and full-study quality checks are separate increments.

## Verification

- Test database constraints for existing families, bilateral series identity and candidate uniqueness. Test a neighbor outside the study, two neighbors at one hour, opposite reporting perspectives, distinct sources for one logical key, protected references and immutable evidence.
- Test bulk and workbook source contracts, reporter/counterparty/hour mismatches, substitutes, exact signed values, source-reported zero, signed bounds, and blank, malformed, fractional and out-of-range rejection. Trace the `-157` MW SWPP anchor using a captured verified row and its original locator.
- Run `manage.py check`, `manage.py makemigrations --check --dry-run`, and the electricity, authority-spine, selection, EIA import, and slice tests. Apply the migration to a disposable copy of prepared SQLite. Compare existing rows and IDs, foreign keys, SQLite integrity, and the prepared reliability response. Check that the ordinary database digest is unchanged.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/electricity.py`, `prototype/gridforecast/models/__init__.py` | Extend the series identity and add the dedicated candidate model with source validation and Django discovery. |
| `prototype/gridforecast/migrations/0015_bilateral_interchange.py` | Add the field, replace the series constraints and create the candidate table. |
| `prototype/gridforecast/tests/test_electricity.py`, `prototype/gridforecast/tests/test_authority_spine.py` | Verify model validation, database constraints, the authentic anchor and Django discovery. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval, index the decision and document verification. |
