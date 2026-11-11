# ADR-0020: Organize ADRs by their originating pull request

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

The developer's review status is preserved. This revision answers the Response below and awaits any further explicit approval; drafting an answer does not satisfy the condition automatically. No application implementation is authorized by this edit.

## Context

The developer approved prototype/docs/decisions/ as the ADR base and now requests a folder for each pull request. No PR number for this design work was verified in this session. Existing approved decisions must remain identifiable when later PRs depend on them; copied ADRs would diverge.

## Decision

Propose **prototype/docs/decisions/pr-phase0-design/** for ADRs originating in the Phase 0 design PR, including the current 0001–0021 set. Use **pr-<short-task-slug>/** for each later originating PR (for example, pr-data-import/). Choose a stable unique slug when planning the PR and add its actual PR number/URL to that folder's README when created. Do not fabricate a PR number or rename the folder solely when a number becomes available.

Keep ADR IDs **globally sequential** across PR folders. Keep one authoritative copy of each ADR in its originating folder; later PRs link that record, rather than moving or duplicating approved decisions. A superseding decision receives a new global ID in the new PR's folder, with explicit Supersedes and links back to the preserved original. Add prototype/docs/decisions/README.md as a cross-PR decision index, with status and originating folder/PR links.

Retain the implementation plan and Phase 0 in prototype/docs/ and AI_LOG.md at root. A separately approved relocation task will move files, repair relative links and the Phase 0 index/log, and clarify the folder convention in AGENTS.md. **No PR-folder moves are performed by this revision.** Current paths remain valid until that approved move.

## Alternatives Considered

Flat storage is simple but does not meet the requested PR grouping. Numeric pr-0007/ folders are recognizable after a PR exists, but no current number is verified and early draft decisions need a stable path. Phase-only folders can mix distinct PRs; duplicate per-PR copies lose a single source of truth. Moving a reused accepted ADR into each later PR would rewrite its location/history without benefit.

## Rationale

A stable originating-PR folder offers the requested organization while global IDs preserve unambiguous references. Task slugs avoid placeholder-number renames and can be linked to the actual PR in a small index.

## Consequences

Nested folders add one level to relative links and need a checked index. This is a proposal for the developer to approve or amend, not implicit approval to move existing reviewed records. Accepted/Approved contents stay intact; a future relocation changes paths/links only under the approved file plan. Existing source-document approval/path wording is reconciled in the present Phase 0/implementation plan where authorized; AGENTS.md changes beyond the earlier approved location edits need their own scoped plan.

## Verification

Future relocation check: exactly one file per global ADR ID, no duplicate copies at flat/previous paths, stable PR-folder metadata with actual links when known, accurate statuses and relative links from each record/index/plan/log, and `git diff --check`. Verify later PRs reference, rather than copy, governing approved decisions. This revision only validates the current flat paths and proposes the organization.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md).

## Response

I like the prototype/docs/decisions path, but I think I want there to be a folder for each Pull Request for organization.
