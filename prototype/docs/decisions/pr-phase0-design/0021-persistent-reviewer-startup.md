# ADR-0021: Prepare full study once and reuse reviewer results

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.
**Supersedes:** ADR-0015

## Context

The developer marked ADR-0015 Approved, then requested in ADR-0017 that the final application/presentation/review use the full available dataset with persistent SQLite and analytical results. ADR-0015's bounded snapshot and automatic startup import/analysis cannot govern that final behavior unchanged. Preserve the approved record; this new proposal describes its prospective replacement. Approved ADR-0016 remains the early development slice, not the final data scope.

## Decision

Retain the proposed reviewer command, from prototype/ after documented Python 3.12 environment/dependency setup:

```console
python manage.py review_demo
```

Implement one shared orchestration path with two explicit states, **after** this ADR and revised ADR-0017 are approved:

| State | Behavior |
|---|---|
| No completed local preparation | Verify the committed full-study snapshot and manifest, migrate SQLite, import all required 2025 authority/family/station records plus separate warm-up history, validate, persist quality/reliability results, fit/evaluate the approved fixed baseline/OLS experiment, save the complete preparation fingerprint, then serve the Django application. |
| Matching completed preparation exists | Verify snapshot/configuration/preparation identity and read persisted SQLite observations, run metadata, metrics and predictions; serve directly. **Do not reimport, recompute analysis or retrain models.** |
| Incomplete, corrupt or stale preparation | Stop with an actionable diagnostic. Do not serve an apparently complete empty/stale application, silently swap to a sample, download a new vintage, or erase/rebuild existing data. An explicit separately documented preparation/rebuild action is required. |

The fingerprint binds source-manifest/artifact hashes, parser/transformation versions, schema version, feature/evaluation configuration and analytical run IDs. A success marker is written only after required stages succeed. An interrupted preparation is recorded as incomplete. A source-schema/key error is distinct from a known coverage failure: retain/report declared failed coverage gates and exclusions without claiming they passed, while allowing correctly prepared qualified analyses to be inspected.

Store the database/results locally outside version control. Preserve prior source/selection/analysis lineage when an explicitly requested later preparation creates a new run. No destructive reset is part of ordinary startup. The default final command has no sample/full switch that silently changes the demonstrated dataset.

Use the same full-study snapshot ID, configuration and browser workflow for presentation and professor review. Small authentic fixtures and the one-week slice are explicit development/test tools only. Original-source retrieval/extraction tools are optional reproduction/refresh operations, not warm-launch prerequisites. Do not require private credentials, an absolute external audit path, network services or a prebuilt database.

## Alternatives Considered

Reimporting and training on every launch wastes preparation and risks changing review results. A bounded-only final demo fails the developer's full-data requirement. Requiring a manually assembled script sequence fails the one-command startup goal. Shipping only SQLite hides the source-to-screen transformation and is not the proposed evidence package.

## Rationale

The reviewer still runs one command, while first-time preparation and ordinary application use have predictable, inspectable behavior. This changes orchestration and final data scope without redesigning the Django service boundaries or analytical safeguards.

## Consequences

Cold preparation may take substantially longer than a warm launch; measure and document both rather than promising a runtime now. Exact-match fingerprints invalidate stale results explicitly. Full-study preparation depends on approved revised source/distribution/evaluation decisions (ADRs 0003, 0005, 0011 and 0017). Their outstanding review conditions cannot be bypassed by approval of this command alone. The historical 48h/24h availability assumptions and archival-vintage limits remain unchanged.

## Verification

Future: after approval, use a fresh clone in a separate environment, install documented requirements, run `python manage.py review_demo`, and verify every authority/record family, expected hour spine, stored model/reliability outputs and the source-to-screen trace. Stop/relaunch and assert identical ImportRun/AnalysisRun/ModelRun identities and predictions with no import/fit calls. Test missing/mismatched source evidence, incomplete preparation, configuration/schema changes and explicit rebuild behavior. Record cold/warm durations, exact environment and actual results; no startup or application checks ran during drafting.

Related decisions: [full-data packaging, ADR-0017](0017-data-evidence-packaging.md), [preserved approved startup, ADR-0015](0015-reviewer-startup.md), [early development slice, ADR-0016](0016-first-vertical-slice.md), and [chronological protocol, ADR-0011](0011-chronological-evaluation.md).

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md).
