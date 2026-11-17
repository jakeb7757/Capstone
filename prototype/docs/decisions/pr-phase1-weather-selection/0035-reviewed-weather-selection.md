# ADR-0035: Review weather evidence before hourly selection

**Status:** Approved
**Date:** 2026-11-17
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-17 — Developer stated "All docs are approved, get started on increment A." This approves ADRs 0035/0036, the concrete plan and increment A, including its discovery-only test update. Historical proposal wording below remains decision history. Actual ordinary report selection, increment B execution after A review, and Git publication remain separate boundaries.

## Context

W2 retains NOAA temperature candidates, including rejected reports and possible revisions. Import success is not review approval. The electricity selection ledger has D/DF-specific keys and pointers; extending it would change an approved contract. Approved [ADR-0029](../pr-phase1-weather-schema/0029-weather-report-schema.md) requires a weather-specific review workflow before hourly derivation. [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md) already fixes quality and ranking policy.

The saved audit's `normalize.py` sorts ascending by hour, observation time, FM16 preference, source code and original row, then keeps the last row. Thus ties prefer the greater lexical source code and greater numeric parent-row ordinal. This was inspected locally; the audit is evidence, not a runtime dependency or code to copy into the prototype.

## Decision

Propose an append-only `WeatherSelectionDecision` keyed by station, UTC interval start and positive sequence, with selected/excluded/unresolved outcome, optional protected WeatherObservation pointer, complete reviewed evidence, evidence digest, review-report digest, reviewer, reason and decision time. Selected requires a candidate; other outcomes require NULL. Preserve existing electricity tables and services.

Record deterministic candidate-level quality diagnostics inside each immutable reviewed-evidence snapshot instead of adding a second mutable quality table. Include all station-hour candidates, source payload/locator identities, import identities/statuses, numeric diagnostics, quality rejection reasons, logical-identity conflicts and the ranking result. Multiple rejection reasons may apply. Missing reports are explicit excluded slots, not zero temperatures.

Use a read-only export followed by explicit digest-bound apply, initially bounded to SWPP's three primaries and 168 UTC hours. Export proposes choices but grants no approval. Apply requires the exact reviewed report bytes, current complete evidence, reviewer and reason; it appends the complete 504-slot batch atomically. Exact replay verifies the existing events and adds nothing. Changed evidence, partial replay or mismatched history stops without repair.

First group candidates by ADR-0029's logical report identity. Different raw temperature, measurement-code or QC-code text within one identity is a conflict, even when converted numbers coincide. A conflicting identity blocks batch application; do not hide it by filtering rejected reports or choosing the newest import. Equal duplicate evidence is retained and must be reviewed, but may have a deterministic representative. W3 supplies no arbitrary conflict override; a real conflict returns for a separately scoped resolution decision.

For conflict-free evidence, apply ADR-0008 exactly, then rank usable reports by greatest observation instant, FM16 preference, lexical source code and numeric parent-record ordinal. For otherwise tied cross-parent evidence, use parent hash, import configuration digest and source locator, then candidate ID only for evidence-equivalent copies. These final keys stabilize attribution; they do not establish revision recency. Keep every alternative in the review snapshot.

Only the latest decision with unchanged complete evidence and succeeded relevant imports is current. New equal-valued candidates also stale prior review. Unresolved, stale or missing review cannot supply a derived station hour. A reviewed exclusion can supply an explicit missing station hour. Automatic QC cannot turn a newly imported record into an approved revision.

## Alternatives Considered

- Reuse electricity QualityIssue/SelectionDecision: changes typed D/DF relationships and obscures station/report keys.
- Automatically select from every successful import: removes developer review and can silently replace revisions.
- Add a separate persisted issue table before review: duplicates rederived QC evidence and creates another lifecycle. The immutable decision snapshot preserves the required quality evidence directly.
- Discard equal duplicates or resolve conflicts through sort order: loses evidence or misrepresents ranking as revision approval.
- Build a general conflict-resolution UI now: exceeds the bounded milestone; actual conflicts must remain visible and stop this workflow.

## Rationale

This follows the existing inspect/apply pattern while keeping weather identities and quality separate. A station-hour review event is sufficient for the first slice, including missingness and alternatives, without a generic workflow framework.

## Consequences

The local workflow requires actual developer inspection of a report and its digest. ADR approval does not approve any future report. Review files refer to local database identities and are not portable approvals. Immutable validation uses explicit `full_clean()` and protected relationships; arbitrary SQL can bypass application checks. Local serialized execution is sufficient; no multi-user claim is made.

Annual/monthly quality gates remain governed by ADR-0009. A one-week diagnostic does not pass those gates. Temperature remains observed retrospective context, and blank QC means unflagged rather than fully validated.

## Verification

Implement and test increment A in the [concrete W3 plan](../../PHASE1_WEATHER_SELECTION_PLAN.md): raw/quality conflicts, missingness, all ranking keys, exact-hour boundaries, complete/stale evidence, import status, atomic application, replay and unchanged electricity history. Inspect actual exported evidence before any ordinary selection writes. Record actual commands and participation in [AI_LOG.md](../../../../AI_LOG.md).
