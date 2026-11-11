# ADR-0014: Keep the prototype local with controlled inputs

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The prototype is a local course demonstration; full CN operations are projected one-year work.

## Decision

Retain localhost-only development serving, validated query/filter inputs, Django template escaping, environment-based secret configuration, and .env.example. Keep credentials, generated databases, private scans, large downloads, and caches out of version control. Do not introduce deployment, authentication services, or production DEBUG=True.

## Alternatives Considered

Publishing the development server or adding multi-user/network services expands scope and review burden. Committing secrets or a machine-specific working database impairs safe reproduction.

## Rationale

This preserves the existing local security boundary and explains where CN would add operational capability later.

## Consequences

Local development does not establish production security. Existing portfolio artifacts/history require human review for private data; this task neither certifies them clean nor rewrites history.

## Verification

Future: python manage.py check; python manage.py test gridforecast.tests.test_slice. Review settings and staged diffs, test invalid filters and escaped values, and conduct a separately authorized repository/history privacy review.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
