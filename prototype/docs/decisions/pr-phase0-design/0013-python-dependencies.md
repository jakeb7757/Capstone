# ADR-0013: Retain the Python 3.12 dependency contract

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

This is a draft for explicit developer review. Instructor project approval and approval to draft documentation do not accept this technical decision. Verification below is planned, not executed.

## Context

The existing contract names Python 3.12, Django, SQLite, Pandas, NumPy, Requests, scikit-learn, Matplotlib, and pytest; bulk workbook/time handling may need supporting packages.

## Decision

Retain that stack and pin compatible versions in prototype/requirements.txt after a clean environment check. Propose openpyxl for official XLSX supplements and tzdata for Windows timezone support. Record resolved versions for review before setup implementation; do not copy audit pins as if tested for Django.

## Alternatives Considered

Unpinned latest dependencies weaken reproducibility. Adding an unrelated framework or copying every audit dependency increases maintenance and learning burden.

## Rationale

This preserves the agreed tools while explicitly exposing additional dependency decisions.

## Consequences

Exact pins and compatibility remain unverified in this documentation session. Approval of this draft without reviewed pins cannot authorize an unspecified dependency install.

## Verification

Future: create a clean Python 3.12 environment, install reviewed requirements, run python -m pip check and python manage.py check, and record exact OS/interpreter/package versions. None of those checks has been run here.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Any additional implementation decision requires a reviewed ADR before code changes.
