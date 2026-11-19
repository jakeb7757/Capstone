# ADR-0038: Store reported aggregate net generation as exact whole MW

**Status:** Approved
**Date:** 2026-11-18
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-18. The developer said “ADR is approved, go ahead and get started,” authorizing the storage decision and the model, migration, and tests listed below.

## Context

[ADR-0005](../pr-phase0-design/0005-relational-record-families.md) calls for a separate aggregate generation family. [ADR-0025](../pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md) governs the precision of demand and archived forecasts. Phase 2 needs a numeric representation for aggregate net generation that can preserve original values and distinguish candidate revisions at the same authority-hour.

A read-only profile checked the reported `Net Generation (MW)` column in both archived 2025 BALANCE CSVs and the reported `Net generation` column in all three saved workbook extracts. Both bulk-file hashes matched the saved retrieval metadata. Each workbook and its extract matched the parent and output hashes in the saved lineage manifest. Workbook cells were profiled through these extracts.

| Authority | 2025 hours in bulk files | Populated workbook-only boundary hours | Populated 2025 hours after supplementation | Blank 2025 hours |
|---|---:|---:|---:|---:|
| SWPP | 8,754 | 6 | 8,760 | 0 |
| MISO | 8,755 | 5 | 8,737 | 23 |
| ERCO | 8,754 | 6 | 8,712 | 48 |

The two inputs agreed on reported cells at every overlapping 2025 hour, including blanks. The extracts also contain 744 populated December 2024 warm-up hours per authority. Every populated cell in the inspected files, including their out-of-study boundary rows, was a whole number in signed 64-bit range. The observed values were all positive and ranged from 24,265 to 115,691 MW. These counts describe the inspected archives and do not certify physical accuracy.

## Decision

Map product `NG` to aggregate net generation. Use the reported column names above for the respective sources. Retain the exact raw values, original UTC hour-ending labels and source locators under the existing provenance contract. Adjusted and imputed columns remain available as raw evidence.

Use a Django `BigIntegerField` for normalized MW in `AggregateGenerationObservation`. Reuse `parse_whole_mw()` to validate exact signed integral text without float conversion. Accept exact zero and negative values, and accept spelling variants whose fractional digits are all zero. Keep source text unchanged. Missing, malformed, out-of-range or nonintegral fields cannot produce a numeric candidate. The subsequent importer must retain their source records and report the applicable quality issue.

Link each candidate to its `NG` series, authority-hour, source record and original field. Require the series and hour to share an authority. Preserve one candidate per series, hour and source record, and retain distinct source revisions at the same logical hour under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md). This decision covers candidate storage and validation. Import execution, revision selection, and the numeric representation of other families remain separate tasks.

## Alternatives Considered

- Fixed-scale decimal storage would require a scale and a migration policy for future precision. The inspected reported values provide no basis for choosing a scale.
- Floating-point storage gives no exact representation guarantee for fractional MW or integers near the accepted storage bounds.
- Reconstructing aggregate generation from fuel rows would change the record's meaning and make the result depend on coverage of the component series.

## Rationale

Signed integer storage represents every observed numeric value exactly and uses a validator already exercised by the Phase 1 pipeline. A separate candidate table lets later work reference the EIA aggregate directly and compare it with component totals while preserving both families.

## Consequences

A future archive with nonzero fractional MW will need an explicit precision decision before those records can enter numerical analysis. Its exact raw values remain traceable. The populated boundary hours do not repair the 71 blank reported values observed elsewhere in 2025. The schema task stores candidates and leaves data preparation and selection to their own review.

## Verification

The available source anchor is SWPP's `43,941` MW at `2025-07-07T00:00Z`, with original UTC hour-ending label `07/07/2025 1:00:00 AM` at BALANCE parent record `216567`. The value and locator agree with the committed development extract.

After approval, test family/product/source-field validation, raw-value agreement and immutability, signed boundaries and zero, blank and fractional rejection, mismatched authorities, candidate uniqueness, and separate source revisions for the same hour. Check that the forward migration preserves existing Phase 1 rows in a disposable populated database. Run the electricity, authority-spine and EIA-import tests, plus Django's system and migration-drift checks. SQLite may rebuild the series table when its check constraint changes, so also check foreign-key integrity and an existing reliability-page regression.

## Implementation scope

- `prototype/gridforecast/models/electricity.py` and `prototype/gridforecast/models/__init__.py` for the `NG` series and candidate model.
- `prototype/gridforecast/migrations/0009_aggregate_generation.py` for the new candidate table and series constraint.
- `prototype/gridforecast/tests/test_electricity.py` for candidate evidence and constraint tests, and `prototype/gridforecast/tests/test_authority_spine.py` for the expanded model registry assertion.
- This ADR, `prototype/docs/decisions/README.md`, and `AI_LOG.md` for the approval, decision index, and actual verification.
