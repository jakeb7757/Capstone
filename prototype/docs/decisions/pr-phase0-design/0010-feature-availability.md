# ADR-0010: Enforce a constituent-level assumed-availability ledger

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The consultation promises input checks against the prediction origin, while original publication timestamps and historical vintages are unavailable.

## Decision

Set origin to noon on the preceding local operating day using ADR-0007 clocks. Calendar features are known ahead; grid features are assumed available at interval end +48h and weather at actual observation time +24h. Check every constituent of rolling windows and weather proxies; exclude rows with any required assumed available_at later than origin, or unresolved required inputs. Persist source timestamps, delays, origins, and rejection reasons before fitting. Label all regression tests retrospective under availability assumptions.

## Alternatives Considered

Observation/target timestamps alone do not prove publication. Using t−24h grid inputs, target-hour observations, or current published DF as a predictor bypasses the intended cutoff. New snapshots cannot recreate 2025 vintages.

## Rationale

This preserves the existing safeguards and makes the assumptions auditable rather than presenting them as historical release evidence.

## Consequences

Even a passing ledger cannot establish as-issued backtesting because archived values may be revised. The 48h/24h delays are design assumptions, not guarantees.

## Verification

Future: python manage.py test gridforecast.tests.test_availability. Test equality at cutoff, rejection after cutoff, each rolling/proxy constituent, DST/year edges, and mandatory labeling; distinguish calendar availability from observed source release evidence.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
