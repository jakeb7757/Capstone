# ADR-0016: Complete a meaningful data-to-page slice before expansion

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The previous first slice imported demand and displayed a summary. The new reviewer requirement needs early evidence of useful analysis across the full system path.

## Decision

Propose SWPP UTC interval starts [2025-07-07T00:00Z, 2025-07-14T00:00Z): 168 expected target intervals. Include authentic demand and archived DF plus GHCNh observations from SWPP's three fixed primaries using ADR-0008 minimum/QC rules. Validate/import to SQLite; compute persisted forecast-error summary and temperature context on explicitly eligible rows; show actuals, archived DF, error metrics, counts, missingness, provenance, and proxy/vintage caveats in Django. Stage this as small reviewed tasks ending in ADR-0015 startup, before full-year/family expansion or regression.

## Alternatives Considered

A demand-only browser count is a useful plumbing check but a thin demonstration of approved analyst value. Building all families/models before the first page delays discovery of integration failures.

## Rationale

This is the specific justified change to the early milestone; the architecture, full schema, sources, and forecasting safeguards stay intact.

## Consequences

One week and one authority demonstrate mechanics, not annual or cross-authority findings. The slice does not replace full-year three-authority scope or regression. Exclude incomplete local edge days from daily metrics.

## Verification

Future: python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_weather gridforecast.tests.test_slice. Trace the audit anchor 43,926 MW at 2025-07-07T00:00Z through source row 216567, ORM, paired forecast/error calculation, and HTTP output; independently inspect the paired DF and NOAA contributors rather than inventing values.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
