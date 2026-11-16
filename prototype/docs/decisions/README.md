# Architecture decision index

All 21 Phase 0 decisions were explicitly approved by the developer on November 11, 2026. ADR-0015 is superseded by ADR-0021; the other 20 records are current Approved decisions.

| Originating PR folder | Records | Review boundary |
|---|---|---|
| [pr-phase0-design](pr-phase0-design/README.md) | ADR-0001–ADR-0021 | [Draft PR #7](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/7) |
| [pr-phase1-task-b-provenance](pr-phase1-task-b-provenance/README.md) | ADR-0022–ADR-0023 (**Approved**) | [Draft PR #10](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/10); decisions/plan, full/staged diff review, commit/push and draft publication explicitly authorized |
| [pr-phase1-task-c-observation-selection](pr-phase1-task-c-observation-selection/README.md) | ADR-0024–ADR-0025 (**Approved**) | [Draft PR #11](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/11), verified open/draft at 267498f; 92 agent tests/student restored pass and full/staged review recorded |
| [pr-phase1-eia-import](pr-phase1-eia-import/README.md) | ADR-0026–ADR-0027 (**Approved**) | [Draft PR #12](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/12); 124 agent/student tests, authentic import/reuse and full generated diff review recorded; attributes/documentation follow-up staged inspection and commit/push authorization confirmed |
| [pr-phase1-initial-selection](pr-phase1-initial-selection/README.md) | ADR-0028 (**Approved**) | 153 agent/student tests, scoped review/practical and full generated-diff review recorded; exact report explicitly approved/applied as Jake Burleson, 336 decisions/168 pairs, verified replay; staged inspection and commit/push authorization confirmed; actual Git outcomes reported separately |

New Approved records: [ADR-0022 — artifact/retrieval identity](pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) and [ADR-0023 — import/transformation identity](pr-phase1-task-b-provenance/0023-import-transformation-identity.md). Their separate explicit approval and actual implementation/checks are recorded in the [Task B concrete plan](../PHASE1_PROVENANCE_PLAN.md) and root log. No new decision was inferred from the prior 21 approvals.

IDs remain globally sequential across originating-PR folders. Keep one authoritative copy per ID. Later PRs link the governing records here; a new substantive decision gets a new ID and explicit approval before implementation. Preserve approved bodies and record changes through superseding decisions.

Task C's [ADR-0024 — revision selection ledger](pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), [ADR-0025 — whole-MW storage](pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md) and [concrete implementation plan](../PHASE1_OBSERVATION_SELECTION_PLAN.md) were explicitly approved November 13. This authorizes their scoped implementation, not generated-code acceptance or Git publication.

[Phase 0 design](../PHASE0_DESIGN.md) · [Implementation plan](../IMPLEMENTATION_PLAN.md) · [AI activity log](../../../AI_LOG.md)

Next bounded task: [EIA import plan](../PHASE1_EIA_IMPORT_PLAN.md), [ADR-0026 source/locator contract](pr-phase1-eia-import/0026-eia-balance-csv-contract.md) and [ADR-0027 import lifecycle](pr-phase1-eia-import/0027-eia-import-execution.md). Both records and the exact implementation plan are now explicitly approved; implementation verification is recorded separately from pending student review. Task C PR #11 is now merged in origin/main at d28da7c; its earlier publication row above preserves the recorded draft readback history.
