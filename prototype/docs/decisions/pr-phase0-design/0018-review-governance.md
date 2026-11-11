# ADR-0018: Record technical approval and human comprehension separately

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

AGENTS.md requires explicit ADR approval, per-session logging, small reviewed changes, and evidence the student can explain and modify retained code.

## Decision

Before implementation, obtain explicit developer approval for each governing Proposed ADR and the concrete multi-file task plan. Keep ADR approval separate from instructor project greenlight and documentation drafting approval. Add contemporaneous root AI_LOG.md entries for every AI use/session, including tools/models, task, files, ADR links, kept/rejected/modified output, and actual checks. Link entries and governing ADRs in draft PRs. Maintain prototype/docs/DJANGO_GUIDE.md alongside real code changes and conduct/log post-phase questions plus a practical student modification without pre-supplying answers.

## Alternatives Considered

Passing checks, generated explanations, silence, or the instructor greenlight do not establish developer approval or understanding. Retrospective logs and unreviewed bulk code generation obscure ownership.

## Rationale

This implements the repository's mandatory process while preserving the consultation's small commits and PR review boundary.

## Consequences

All current ADRs stay Proposed. No commit, push, merge, ready marking, or application implementation is authorized by this session. Later commits require explicit authorization, tested changes, shown diffs/status, and student inspection of the staged diff.

## Verification

Future: inspect a task/ADR/log/PR trail; have the student rerun checks, trace a record/request/query, and attempt a practical change. Record actual responses and outcomes without claiming understanding from unanswered questions.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
