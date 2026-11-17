# ADR-0032: Store source temperatures as exact integer tenths Celsius

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-17 - Developer explicitly stated "All are approved, get started on implementation" after the revised ADRs and B1 plan were presented. This approves ADRs 0031-0033 and starts B1; B2 follows its documented post-B1 review boundary. Earlier proposal wording below is retained as history; this header governs.

Revised 2026-11-17 for concise decision review. Documentation revision is authorized; numeric storage and implementation remain unapproved.

## Context

[ADR-0029](../pr-phase1-weather-schema/0029-weather-report-schema.md) preserves raw temperature/QC strings and deliberately defers numeric storage. [ADR-0030's source preflight](0030-fresh-noaa-source-acquisition.md#w2a-acquisition-and-inspection-results--november-16-2026) found 39,429 nonblank one-decimal Celsius values and 26 blanks across the parents; the target week has 769 nonblank values. This supports a representation choice, not a QC or coverage finding.

## Decision

Propose one nullable `BigIntegerField`, `WeatherObservation.temperature_tenths_c`, with `null=True`, `blank=True` and default None. Encode Celsius exactly: `27.8 -> 278`, `-4.0 -> -40`, `0.0 -> 0`. Preserve original text and flags on SourceRecord.

Accept optional ASCII signs/digits and decimal fractions after surrounding ASCII whitespace. Values must be exactly representable in tenths and within signed 64-bit bounds. Integer spellings and excess fractional zeros are allowed (`21.70 -> 217`); nonzero excess precision (`21.71`) is retained raw with NULL numeric storage. Never round, truncate, pass through float or invent zero. Reject malformed/non-finite/grouped/exponent/Unicode-digit forms. Evaluate syntax, exact precision, then storage bounds deterministically.

Return one of `valid`, `missing`, `invalid_numeric`, `unsupported_precision`, `out_of_range` with the exact integer or None. Retain every structurally interpretable report candidate, including invalid/missing/flagged temperatures. Diagnostic counts and locators belong in the frozen ImportRun summary; a second status column or electricity-only QualityIssue row is unnecessary. Raw PSV fields must still be present strings: helper-level None handling does not permit JSON null or omitted source columns.

Require `full_clean()` to rederive raw/numeric agreement, including NULL, and enforce persisted numeric immutability. Supported registration validates explicitly; successful reuse compares both raw and numeric evidence without repair. Direct ORM/SQL can bypass model validation, as in W1.

Add only a nullable column, with no backfill or seed. Before ordinary migration, inspect existing weather rows; any legacy rows require reviewed handling. Later consumers must explicitly decode tenths into Celsius. Composite precision and heating/cooling calculations remain later decisions.

Numeric validity is separate from ADR-0008 QC, revision approval and hourly eligibility. A representable temperature outside the physical range remains a numeric candidate until the later QC workflow evaluates it.

## Alternatives Considered

- FloatField: convenient, but introduces binary approximation before exact source/reuse comparisons.
- DecimalField: expresses decimal intent; integer tenths offers a straightforward SQLite representation for the inspected precision. Either requires explicit parsing.
- Raw strings only: retains W1 behavior but leaves each numeric consumer to repeat conversion.
- Reject every spelling with extra decimals: unnecessarily rejects exact values such as `21.70`.
- Persist another parse-status table/column: duplicates rederivable evidence before weather review is designed.

## Rationale

Integer tenths matches measured source precision, preserves exact comparisons and keeps missingness distinct from zero. Keeping raw evidence makes rejected values explainable without equating storage validity with scientific usability.

## Consequences

Finer nonzero precision remains raw-only until a reviewed representation change. Callers must respect the encoded units. Signed 64-bit bounds are storage limits, not physical-temperature gates. This decision adds source-candidate storage only.

## Verification

Test independently specified positive/negative/zero values, exact extra-zero spellings, blanks, malformed tokens, unsupported precision, signed bounds, huge inputs and leading zeros. Verify raw/normalized agreement, NULL versus zero, immutable lineage and retained out-of-QC-range candidates. Inspect the AddField migration and verify no backfill/seed, no drift and unchanged prior data.

The [NOAA implementation plan](../../PHASE1_NOAA_IMPORT_PLAN.md#numeric-implementation-contract) contains helper details; [B1](../../PHASE1_NOAA_IMPORT_PLAN.md#increment-b1--align-source-candidates-and-exact-temperature-storage) contains files and future commands. No migration or application test was run for this documentation revision.

[Source proposal](0031-noaa-psv-source-contract.md) | [Execution proposal](0033-noaa-import-execution.md) | [Task index](README.md)
