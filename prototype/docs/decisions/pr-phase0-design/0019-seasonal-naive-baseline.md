# ADR-0019: Use an elapsed-168-hour seasonal-naive baseline

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The design needs a transparent benchmark and the instructor explicitly requires reporting a regression that does not improve on it.

## Decision

Retain seasonal-naive demand(t)=demand(t−168h) as the initial baseline, on the same eligible target rows and complete days as the regression comparators. Apply the same source-lineage and assumed-availability checks. Keep published DF as a separately qualified archived comparator, never as an input.

## Alternatives Considered

A moving average is permitted but would require another window choice; defer it rather than adding an unreviewed comparator. Same-local-hour week lags differ at DST and would change the stated elapsed-hour baseline.

## Rationale

This preserves the existing design's chosen baseline and gives an auditable method independent of learned coefficients.

## Consequences

The method can outperform regression; that is an acceptable result. Missing lagged demand excludes that comparator row, with losses reported. The baseline is also retrospective under availability assumptions.

## Verification

Future: python manage.py test gridforecast.tests.test_modeling. Hand-check t−168h lookup, DST behavior, missing lags, common masks, cutoff equality, and regression underperformance reporting.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
