# ADR-0007: Use UTC interval-start identity and explicit operating clocks

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

EIA labels UTC hour ending, while local-day reporting differs across authorities and DST.

## Decision

Preserve original EIA labels and normalize canonical UTC interval start = UTC ending minus one hour. Use America/Chicago for SWPP/ERCO and fixed UTC−05 for MISO operating-day grouping. Keep NOAA observation instants as UTC points. Use UTC identities, never naive local time, for deduplication and joins.

## Alternatives Considered

Treating ending labels as starts shifts data. America/New_York would impose DST on MISO's fixed EST reporting convention. Grouping on naive local labels collapses fall-back hours.

## Rationale

The audit checked the source offsets and this rule preserves the existing design's year-boundary and DST behavior.

## Consequences

Elapsed 168-hour lags need not represent the same local hour across DST. UTC-year endpoints can yield incomplete local calendar days; label or exclude those daily comparisons.

## Verification

Future: python manage.py test gridforecast.tests.test_time. Test year boundaries, March 9 and November 2, 2025; Central 23/25-hour days; MISO fixed offsets; and original-label retention.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
