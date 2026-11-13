# Phase 1 Task B — Provenance decision review

**Status:** Developer explicitly approved both ADRs and the concrete plan on November 13, 2026 ("ADRs and plan approved"). Implementation, agent verification and scoped student answers/changed-fixture/restored rerun evidence are recorded; full/staged diff review and explicit commit/push authorization are recorded; Git history/completion output supply publication outcomes.

**Branch:** `feat/phase1-task-b-provenance`, prepared from local main at `0ac84e2` (merged Task A PR #9). Reviewed commit `24a97c53c0ac92858c93c31473d9f443cba9b5c9` was committed/pushed under explicit student authorization.

**Draft PR:** [#10 — Phase 1 Task B: Add source provenance identities](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/10), separately authorized November 13, 2026. GitHub readback verified open/draft, base main, matching head commit/title, prepared description and exactly 17 changed files. No ready action, approval or merge is authorized.

| Record | Status | Specific decision |
|---|---|---|
| [ADR-0022](0022-artifact-retrieval-identity.md) | Approved | Separate exact file content from retrieval evidence |
| [ADR-0023](0023-import-transformation-identity.md) | Approved | Identify logical imports/records by content, transformation and locator |

These extend the approved Phase 0 decisions by link, without changing or copying them. Governing records: [0001](../pr-phase0-design/0001-django-framework.md), [0002](../pr-phase0-design/0002-sqlite-database.md), [0003](../pr-phase0-design/0003-eia-data-ingestion.md), [0005](../pr-phase0-design/0005-relational-record-families.md), [0006](../pr-phase0-design/0006-revisions-idempotency.md), [0014](../pr-phase0-design/0014-local-security.md), [0016](../pr-phase0-design/0016-first-vertical-slice.md), [0017](../pr-phase0-design/0017-data-evidence-packaging.md), [0018](../pr-phase0-design/0018-review-governance.md) and [0020](../pr-phase0-design/0020-documentation-locations.md).

The approved [exact Task B implementation plan](../../PHASE1_PROVENANCE_PLAN.md) supplies SourceArtifact, the additional SourceRetrieval, ImportRun and SourceRecord, a small identity helper, one migration and focused synthetic tests. The developer separately approved the discovery-test scope exception. The 48 combined tests pass on Windows; all six ordinary model tables remain empty. Preserve ADR bodies as pre-approval history under their current Approved headers and explicit approval evidence.

Observation storage/selection, real imports, source packaging, weather, analysis and browser output remain separate tasks. Student full/staged diff review, commit/push and separate draft-PR authorization are recorded; the student reported a restored 48-test pass in 0.211 seconds. Codex never merges, approves or marks ready. The student subsequently directed committing/pushing all publication/index and AI-log records before branch closeout. The three-file documentation follow-up uses the required staged-inspection boundary; Git history/PR readback/completion output supply its actual publication results. PR #10's description includes the relevant full activity entries. No application tests were rerun for publication, and no branch deletion/closure or PR merge is authorized.

[Global decision index](../README.md) · [Implementation roadmap](../../IMPLEMENTATION_PLAN.md) · [AI log](../../../../AI_LOG.md)
