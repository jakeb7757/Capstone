# ADR-0002: Retain SQLite for the local prototype

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The existing design uses a relational local database, and instructor feedback explicitly approved SQLite.

## Decision

Use SQLite through Django ORM models and migrations for source lineage, separate observations, and analytical runs. Keep the generated working database local and reproducible from source evidence.

## Alternatives Considered

PostgreSQL adds installation and administration for a local course prototype. CSV-only storage cannot supply the required relational integrity and ORM trace.

## Rationale

SQLite preserves the approved stack and supports a clean-clone local demonstration without a database service.

## Consequences

Concurrent writers and multi-user operation are outside this prototype. A working database is a derived artifact, not the sole reproducibility evidence.

## Verification

Future: python manage.py migrate; python manage.py test gridforecast.tests.test_record_families. Inspect natural-key constraints and rebuild a fresh database from the bounded official snapshot.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
