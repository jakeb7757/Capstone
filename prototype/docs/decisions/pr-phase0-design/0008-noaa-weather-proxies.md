# ADR-0008: Retain fixed primary-station temperature proxies

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The approved scope adds NOAA weather, but airport observations do not measure balancing-authority-wide exposure or historical weather forecasts.

## Decision

Retain audited GHCNh v1.1 station-year sources: SWPP KOKC/KICT/KOMA, MISO KMSP/KDTW/KMSY, ERCO KDFW/KIAH/KSAT/KMAF. Backups KAMA/KIND/KAUS remain separate sensitivity cases. Use equal fixed primary weights, renormalized only with at least 2 of 3 or 3 of 4 usable primaries. Preserve versioned mapping and contributor lineage. Accept FM15/FM16, QC blank/1/5, −90..60°C, excluding measurement codes 1/5/6/7/8/E. Select the latest accepted point inside its UTC hour; tie-break FM16, lexical source code, then row; fail conflicting raw identities.

## Alternatives Considered

Silent backup substitution changes geographic meaning. A single airport, untested load weighting, interpolation, or rounding future observations backward would change the audited policy.

## Rationale

This records the existing design's reference to the audited policy explicitly, including source/report identity and the distinction between point selection and hourly averages.

## Consequences

Blank QC is unflagged, not fully validated. Airports underrepresent distributed load and urban heat. Station failures remain failures even where composite coverage passes. Raw Celsius must not be scaled a second time.

## Verification

Future: python manage.py test gridforecast.tests.test_weather. Test report identity, QC/unit decoding, hourly selection, minimum counts, weight renormalization, actual timestamps, missingness, and backup separation.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
