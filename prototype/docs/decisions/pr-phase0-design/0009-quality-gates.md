# ADR-0009: Retain declared coverage gates and disclose exclusions

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The audit's all-series completeness gate failed. Instructor project approval does not turn failed data-quality thresholds into passes.

## Decision

Retain original audit denominators and gates: D/DF ≥99% annual and ≥95% monthly; each eligible fuel/neighbor series ≥95%; primary station ≥95% annual and ≥90% monthly; composite ≥98%; conditional analysis sample ≥90% each month; explain gaps >24h. Report aggregate NG/TI diagnostics separately. Use analysis-specific complete cases with counts/reasons, preserve meaningful negatives and accounting residuals, and never invent zeros or interpolate. Any exception requires separately documented developer approval and, if scope changes, instructor approval.

## Alternatives Considered

Lowering thresholds after seeing failures, dropping ERCO, zero-filling missing flows, or requiring every bilateral series for every reliability metric either hides failures or discards usable unrelated evidence.

## Rationale

This preserves both the approved three-authority scope and the existing design's honest data-quality accounting.

## Consequences

Samples may be selective; numeric completeness is not physical correctness. SWPP bilateral gaps, MISO–SIKE sparsity, ERCO December/UES failures, and Midland October failures remain unresolved.

## Verification

Future: python manage.py test gridforecast.tests.test_quality. Reproduce coverage/gap denominators, distinguish structural nonreporting from missing observations, test partial component sums, and display failed gates/exclusions beside affected metrics.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
