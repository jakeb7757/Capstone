# ADR-0015: Provide one management command for reviewer startup

**Status:** Superseded
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Superseded by:** [ADR-0021](0021-persistent-reviewer-startup.md)
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The final-project announcement requires one command from the README to carry real data through the system; a reviewer should not assemble a loose script sequence.

## Decision

Propose python manage.py review_demo from prototype/ after documented Python 3.12 environment creation and dependency installation. The management command will migrate the dedicated local review database, verify the bounded official snapshot/manifest, idempotently import electricity/weather, validate, compute/persist reliability results, print counts and the localhost URL, and start the Django server. Reuse normal ingestion/analytics services. No implicit data deletion, remote publication, dependency installation, or hidden network access.

## Alternatives Considered

A README-only sequence of manual imports/analysis/server commands fails the one-command workflow. A platform-specific shell wrapper reduces portability. Installing packages on every launch makes startup nondeterministic.

## Rationale

This adds orchestration to the existing management-command architecture without redesigning the application.

## Consequences

The command is proposed, does not exist, and has not been tested. Prerequisites are explicit; clean-clone startup must not depend on the external audit path, credentials, or a prebuilt local database. Missing/mismatched evidence must stop with an actionable error, never synthetic fallback.

## Verification

Future: from a fresh clone with installed prerequisites, run python manage.py review_demo; visit the printed URL, trace a source value and metric, stop the server, rerun to verify idempotency. Test startup service failures and unchanged record counts on rerun.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
