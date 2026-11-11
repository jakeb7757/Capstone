# ADR-0012: Center the interface on retrospective forecast reliability

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The November 9 approval accepts analyst value from identifying where and under what conditions archived forecasts missed.

## Decision

Retain a database-backed reliability interface for all three authorities, with authority/date/hour/season and observed-temperature filters, actual/archived-forecast charts, MAE, signed bias (forecast minus actual), WAPE, counts, exclusions, provenance, and quality caveats. Separate each authority's available sample from explicitly matched cross-authority samples. Display regression as a separate qualified benchmark.

## Alternatives Considered

Prospective alerts, an unexplained second forecast, or an attractive dashboard detached from validated data do not provide the approved evidence.

## Rationale

This preserves the approved analyst question and existing UI design without adding a frontend service.

## Consequences

Historical high-error conditions support retrospective review and hypothesis formation. Archived DF lacks verified issue/vintage evidence; temperature regimes use observations.

## Verification

Future: python manage.py test gridforecast.tests.test_reliability gridforecast.tests.test_slice. Hand-check signed bias/MAE/WAPE, filter behavior, common samples, empty results, and source/quality links through HTTP.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
