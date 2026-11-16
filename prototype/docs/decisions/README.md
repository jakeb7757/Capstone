# Architecture decision index

All 21 Phase 0 decisions were explicitly approved by the developer on November 11, 2026. ADR-0015 is superseded by ADR-0021; the other 20 records are current Approved decisions.

| Originating PR folder | Records | Review boundary |
|---|---|---|
| [pr-phase0-design](pr-phase0-design/README.md) | ADR-0001–ADR-0021 | [Draft PR #7](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/7) |
| [pr-phase1-task-b-provenance](pr-phase1-task-b-provenance/README.md) | ADR-0022–ADR-0023 (**Approved**) | [Draft PR #10](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/10); decisions/plan, full/staged diff review, commit/push and draft publication explicitly authorized |
| [pr-phase1-task-c-observation-selection](pr-phase1-task-c-observation-selection/README.md) | ADR-0024–ADR-0025 (**Approved**) | [Draft PR #11](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/11), verified open/draft at 267498f; 92 agent tests/student restored pass and full/staged review recorded |
| [pr-phase1-eia-import](pr-phase1-eia-import/README.md) | ADR-0026–ADR-0027 (**Approved**) | [Draft PR #12](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/12); 124 agent/student tests, authentic import/reuse and full generated diff review recorded; attributes/documentation follow-up staged inspection and commit/push authorization confirmed |
| [pr-phase1-initial-selection](pr-phase1-initial-selection/README.md) | ADR-0028 (**Approved**) | 153 agent/student tests, scoped review/practical and full generated-diff review recorded; exact report explicitly approved/applied as Jake Burleson, 336 decisions/168 pairs, verified replay; staged inspection and commit/push authorization confirmed; actual Git outcomes reported separately |
| [pr-phase1-weather-schema](pr-phase1-weather-schema/README.md) | ADR-0029 (**Approved**) | W1 plan/discovery-only exception approved November 16; 177 agent tests on macOS and migration/check/no-drift passed; scoped student answers/practical and restored 177-test pass in 16.311s recorded; full generated-diff review, commit/push authorization and staged inspection confirmed; no PR publication authorization |

New Approved records: [ADR-0022 — artifact/retrieval identity](pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) and [ADR-0023 — import/transformation identity](pr-phase1-task-b-provenance/0023-import-transformation-identity.md). Their separate explicit approval and actual implementation/checks are recorded in the [Task B concrete plan](../PHASE1_PROVENANCE_PLAN.md) and root log. No new decision was inferred from the prior 21 approvals.

IDs remain globally sequential across originating-PR folders. Keep one authoritative copy per ID. Later PRs link the governing records here; a new substantive decision gets a new ID and explicit approval before implementation. Preserve approved bodies and record changes through superseding decisions.

Task C's [ADR-0024 — revision selection ledger](pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md), [ADR-0025 — whole-MW storage](pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md) and [concrete implementation plan](../PHASE1_OBSERVATION_SELECTION_PLAN.md) were explicitly approved November 13. This authorizes their scoped implementation, not generated-code acceptance or Git publication.

[Phase 0 design](../PHASE0_DESIGN.md) · [Implementation plan](../IMPLEMENTATION_PLAN.md) · [AI activity log](../../../AI_LOG.md)

Historical EIA task: [EIA import plan](../PHASE1_EIA_IMPORT_PLAN.md), [ADR-0026 source/locator contract](pr-phase1-eia-import/0026-eia-balance-csv-contract.md) and [ADR-0027 import lifecycle](pr-phase1-eia-import/0027-eia-import-execution.md). Both records and the exact implementation plan were explicitly approved; actual task review/publication history is in their records. Local main includes PR #12 at 04843ac and initial-selection PR #13 at b750157. Earlier rows preserve their draft-publication readback history; no remote refresh is implied.

Current bounded task: [Approved ADR-0029 / weather W1 plan](pr-phase1-weather-schema/0029-weather-report-schema.md). Full generated-diff review, commit/push authorization and required staged inspection are confirmed; actual Git execution outcomes are reported separately. W2 source/import and W3 reviewed hourly proxies need separate plans/newly required ADRs; numeric storage, source vintage, NOAA import lifecycle and weather review/mapping are not silently approved by W1.
