# ADR-0001: Use one Django application

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The prototype needs an explainable input-to-browser system. Django is already approved by the instructor; Phase 0 proposed one project and one application.

## Decision

Retain one Django project (config) and one gridforecast application, with ingestion, analytics, selectors, and management-command modules. Use server-rendered Django templates and Matplotlib charts. Views validate filters and query persisted results; imports and fitting run outside requests.

## Alternatives Considered

Multiple Django apps or a separate JavaScript frontend add boundaries the student must defend. A notebook-only or disconnected dashboard does not satisfy the required system path.

## Rationale

This preserves the existing architecture and keeps the request cycle and data flow small enough to inspect and modify.

## Consequences

Module boundaries need discipline; framework scaffolding alone does not demonstrate analytical maturity. CN deployment remains a one-year extension.

## Verification

Future: python manage.py check; python manage.py test gridforecast.tests.test_slice. Trace URL → view → selector → ORM → result → template, then have the student change a filter.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
