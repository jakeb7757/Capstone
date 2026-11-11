# ADR-0006: Preserve immutable candidates with explicit selection

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

Repeat imports and later corrected downloads must not silently change analytical inputs.

## Decision

Retain immutable observation candidates and source lineage, with at most one explicitly selected revision per logical key. Identical artifact bytes with the same transformation are idempotent. Preserve conflicting candidates and selection history; exclude unresolved conflicts from analysis. Freeze selected input revision identifiers in analysis runs.

## Alternatives Considered

Last-write-wins overwrites evidence. Dropping duplicates by local time can lose valid repeated DST hours. Keeping every candidate in analytical joins duplicates results.

## Rationale

This preserves the existing revision policy and supports source-to-screen explanations after subsequent imports.

## Consequences

Resolving conflicting candidates requires explicit recorded review; a new download is not automatically preferred. Physical uniqueness must distinguish candidate revisions from selected logical observations.

## Verification

Future: python manage.py test gridforecast.tests.test_eia_import. Import identical bytes twice, introduce conflicting candidates, resolve selection explicitly, and show a prior analysis run retains its original selected revisions.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
