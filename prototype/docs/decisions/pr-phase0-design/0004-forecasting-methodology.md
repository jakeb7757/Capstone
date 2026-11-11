# ADR-0004: Use separate per-authority multiple linear regression

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The approved consultation identifies a separate regression benchmark and explicitly excludes published forecasts from predictors.

## Decision

Retain per-authority ordinary least squares with intercept: hour and annual sine/cosine terms; weekday indicators with Monday reference; demand at t−168h; mean demand at t−191h through t−168h inclusive; lag-168h gas/wind shares using positive aggregate net generation; signed total interchange; and heating/cooling terms max(18−T,0), max(T−18,0) at lag 168h. Exclude published forecasts and target-hour observed inputs. No extra holiday calendar, imputation, or automatic feature search.

## Alternatives Considered

Pooling authorities, complex learners, all-fuel-share inputs, or same-hour covariates add assumptions or leakage. A second operational forecasting product is outside the approved retrospective purpose.

## Rationale

The model matches the existing design and named inputs and can be explained through its coefficients and baseline comparison.

## Consequences

18°C and linear relationships are modeling assumptions; collinearity and reporting anomalies may affect estimates. No regression has been fitted in the feasibility audit. Retain disappointing results.

## Verification

Future: python manage.py test gridforecast.tests.test_modeling. Inspect feature columns, 24-term window endpoints, positive denominators, coefficients, and exclusion of target-hour observations and published forecasts. Apply ADR-0010 and ADR-0011 before fitting.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
