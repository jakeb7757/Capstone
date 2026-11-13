# ADR-0025: Store inspected demand and forecasts as integer MW

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "ADRs and Plan are approved." The developer also changed the status header to Approved. Historical proposal text below is preserved; this approval metadata governs.

Documentation drafting was explicitly authorized on November 13. This decision and its implementation await explicit review/approval.

## Context

The [initial electricity schema plan](../../PHASE1_ELECTRICITY_SCHEMA_PLAN.md) explicitly leaves normalized MW field type/precision unselected. Approved lineage decisions require preservation of original source representations and prohibit silent rounding, fabricated zeros and lost conflict evidence. SQLite is the approved database. Numeric storage for Task C needs source-precision evidence rather than an assumed decimal scale.

On November 13, a read-only Python csv/Decimal probe inspected the two saved EIA-930 BALANCE bulk files and all three saved workbook extracts under the external audit directory documented in [Phase 0](../../PHASE0_DESIGN.md). It examined D/DF columns for SWPP/MISO/ERCO across **all saved rows**, not a UTC-study-window coverage calculation. The probe tolerated commas for inspection; this is not an approved parser grammar. No source file was changed/copied, no download/API request was made, and workbook extraction was not rerun.

| Saved file | Numeric D / missing | Numeric DF / missing | Largest absolute D / DF (MW) |
|---|---|---|---|
| EIA930_BALANCE_2025_Jan_Jun.csv | 13,030 / 0 | 13,030 / 0 | 116,404 / 120,000 |
| EIA930_BALANCE_2025_Jul_Dec.csv | 13,179 / 71 | 13,178 / 72 | 118,106 / 124,970 |
| SWPP_extracted.csv | 9,552 / 0 | 9,528 / 24 | 54,411 / 58,277 |
| MISO_extracted.csv | 9,529 / 23 | 9,552 / 0 | 118,106 / 124,970 |
| ERCO_extracted.csv | 9,504 / 48 | 9,504 / 48 | 83,597 / 85,282 |

All inspected numeric D/DF tokens had decimal scale zero; no nonblank invalid token was found. Binary-float conversion error for these inspected integer values was zero. These overlapping bulk/workbook counts are precision evidence, **not additional authority-hours**, verified study counts or proof future source vintages use the same precision.

Computed SHA-256, in the same file order:

```text
fac4bb991dfa1dab3b4b35300ccab54ac99be13a40ce91954db8ddafb2816242
1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1
259d03cb5c28872da436dc8ed46c8fd6678a428a56adad62176bc6686294beef
130042864022eaa92ac7573085952cc617f167752d8c9e5dcedcf1c3f5a30ac5
a2feaf8ae6877e86138b783327ea6a986d229d764cd0aca55cc3ebad2a50e380
```

The bulk hashes match the values recorded in the saved retrieval metadata inspected during this task. The workbook-extract hashes identify inspected extract bytes; they are not a new verification of parent-workbook fidelity. This external evidence directory is not a reviewer runtime dependency or the final committed data package.

## Decision

Propose Django **BigIntegerField for normalized signed whole MW** in DemandObservation and PublishedForecastObservation only. Accept exact integral values within signed 64-bit range. Do not choose a representation for temperature, generation, interchange, derived shares or analytics metrics here.

Keep original values in immutable SourceRecord.raw_payload. Each observation identifies the dictionary key through `source_value_field`; its validation rederives the integer from that original string and checks agreement with value_mw. Original hour-ending labels and locator/source/transform evidence stay in SourceRecord and its provenance chain. Do not reconstruct source formatting from a normalized number.

The conversion helper accepts surrounding whitespace, an optional ASCII sign, digits and an optional decimal fractional part. An all-zero fractional part is integral; preserve its original text. Reject grouping separators/scientific notation, malformed/non-finite tokens, out-of-range numbers and any nonzero fractional component. Blank/null is missing, never zero. Conversion uses exact text/decimal or integer operations without an intermediate float. Preserve negative integers as candidates; source/physical-quality review remains separate.

If text is missing, invalid or has unsupported fractional precision, preserve the SourceRecord and create the corresponding QualityIssue through the supported idempotent registration workflow; do not create a rounded/null/zero numeric candidate. Fractional data in a future vintage triggers explicit review of this contract and a superseding ADR/migration if needed. This decision does not authorize discarding the raw record or labeling all EIA data integral.

## Alternatives Considered

| Alternative | Reason rejected for these two families |
|---|---|
| FloatField | Represents inspected small integer values exactly, but permits binary approximation for later fractional inputs and large integers; the exact whole-MW source contract is clearer |
| Fixed-scale DecimalField | Introduces an unsupported chosen scale and SQLite decimal-storage caveats without a fractional requirement in the inspected D/DF data |
| Decimal text plus a floating numeric cache | Duplicates normalized state and complicates numeric queries and coherence checks |
| Scaled integer fractions | Requires choosing an unsupported scale and unit conversion; source evidence supports whole MW |
| Round/truncate every value to integer | Silently changes future fractional source values and can merge distinct candidates |

## Rationale

The inspected source precision supports exact, simple relational storage with no arbitrary fractional scale. Signed integers preserve meaningful negatives and deterministic equality/conflict checks. Original text remains available for traceability; unsupported future precision fails visibly instead of being silently approximated.

## Consequences

Current inspected D/DF values fit comfortably; a later fractional observation cannot enter numeric analysis until an explicit decision changes the contract. Such a record still survives in raw provenance and issue evidence. Storage-level integrality does not certify physical correctness, source availability, coverage or archived forecast issue time.

Signed-64-bit boundaries are checked explicitly before writes; do not rely on Python's unbounded integers or implicit database conversion. Direct writes can bypass source/value/model validation, and must not be described as safe supported ingestion. Future statistical calculations will need their own declared numeric behavior; this decision does not constrain every result to integer MW.

## Verification

Planned tests cover source-text retention, exact value agreement, signed bounds, genuine zero, negative values, integral fractional spelling, whitespace/leading zeros, missing/null, malformed/non-finite/grouped/exponent inputs, unsupported nonzero fractions and no rounding/zero substitution. Duplicate and conflicting candidates use exact integer equality. Generated migration SQL is inspected for integer storage, and all relevant existing tests run alongside new tests.

From prototype/: `python manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection --verbosity 2`. These new test modules have not been implemented or run. The read-only precision/hash probe above is the only executed numeric evidence check in this drafting task.

[Concrete Task C plan](../../PHASE1_OBSERVATION_SELECTION_PLAN.md) · [Selection proposal](0024-revision-selection-ledger.md) · [AI activity log](../../../../AI_LOG.md)
