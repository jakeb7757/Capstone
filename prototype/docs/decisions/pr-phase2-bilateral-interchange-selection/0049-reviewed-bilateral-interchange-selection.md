# ADR-0049: Review and select reported bilateral interchange for the SWPP development week

**Status:** Approved
**Date:** 2026-11-19
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request to approve the decision and file plan.

## Context

[ADR-0047](../pr-phase2-bilateral-interchange/0047-bilateral-interchange-storage.md) stores signed bilateral observations by reporting authority, counterparty, UTC interval start, and source record. [ADR-0048](../pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md) imports the fixed SWPP week from the committed EIA INTERCHANGE package. It contains 1,848 numeric candidates across 11 declared counterparties and 168 hours. The ledger in [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) uses series and hour for each decision. The existing report workflow identifies series by product. Bilateral series share product `BI` and each counterparty has a distinct series.

## Decision

Add a nullable, protected `bilateral_interchange_candidate` foreign key to `SelectionDecision`. Register the bilateral observation model with the existing ledger. Extend the database constraint to require exactly one of the six typed pointers for a selected event and zero for an excluded or unresolved event. Validate that the pointer belongs to the decision's series and hour, including the counterparty encoded in the series. The current selection continues to depend on the latest event, current reviewed evidence, and a succeeded import. A later candidate or quality issue makes the affected key stale, including an equal-valued candidate.

Add `review_eia_bilateral_interchange_selection` with `--export PATH` and `--apply PATH` and schema `gridforecast-initial-bilateral-interchange-review-v1`. Reuse the export, snapshot, transactional apply, and replay workflow used by [ADR-0046](../pr-phase2-total-interchange-selection/0046-reviewed-total-interchange-selection.md). Use the declared [ADR-0048](../pr-phase2-bilateral-interchange-import/0048-bounded-bilateral-interchange-import.md) roster and UTC starts from July 7, 2025 at 00:00 through July 14 at 00:00, end exclusive. Inventory all 1,848 keys in UTC hour and counterparty order. Identify each entry by reporter, counterparty, and UTC start, with the product and matching series ID where present. Include original signed values, raw fields and locators, source and import identity, quality issues, and latest decision and history count. Show missing series and their expected keys, missing hours, absent candidates, and blocked keys. Summarize represented keys, candidate counts, and blocked keys overall and by counterparty. Export reads the database, creates a new file without overwriting, and prints its SHA-256. Preserve the existing review report schemas and serialized output on equivalent evidence.

Initial batch eligibility requires an existing series and hour, exactly one numeric candidate, no quality issues, and no prior decision. Require a succeeded ADR-0048 import with the matching parser name and version, fixed scope and roster, CSV, locator, time and numeric contracts, product, and source field. The retained `Interchange (MW)` value, reporter, counterparty, and UTC hour-ending label must match the candidate and its key. Retain the INTERCHANGE original locator and its parent hash. A reported negative or zero is eligible under the same conditions as a positive value. A missing key, blank, additional candidate, quality issue, or ineligible import blocks initial application of the entire batch.

Apply compares the exact reviewed report, its SHA-256, and live evidence, with an explicit reviewer and reason. Append all 1,848 decisions in one transaction and verify the new history against the report before committing. Exact replay with the original report, reviewer, and reason preserves the IDs and timestamps. Changed evidence, mixed history, or intervening decisions stop application. A separate review of the actual report, digest, reviewer, and reason is required before applying the batch to the ordinary database.

## Alternatives Considered

- Use `BI` as the sole report key. The 11 counterparty series would collide at each hour.
- Review only counterparties and hours that have candidates. Entirely missing series and absent hours would disappear from the review.
- Apply only eligible rows in a partial batch. The authentic development import supports a complete batch. Partial annual coverage will require a separate, reviewed policy under [ADR-0009](../pr-phase0-design/0009-quality-gates.md).

## Rationale

The declared roster exposes gaps, and the series-and-hour ledger keeps each decision attached to the original reporting perspective. Reusing the transactional review service preserves the developer's ability to inspect a single report and trace a selected value back to EIA. Reported total interchange continues to come from its own reported BALANCE field.

## Consequences

SQLite may rebuild the selection table to replace its check constraint. Verify that the migration preserves previous decision IDs, evidence, review output and the prepared reliability response. The 1,848-key development batch is larger than the previous review batches. Measure elapsed time on a disposable database. Annual rosters, workbook supplements, coverage exceptions, reciprocity diagnostics, and reduction of neighbor series for analytical joins remain full-study work.

## Verification

- Test pointer shape and protection, mismatched counterparty and hour, stale equal-valued evidence and issues, and isolation between two counterparties in the same hour. Verify that a failed or pending import cannot supply a current selection.
- Test deterministic, read-only export with all 1,848 expected keys, including a missing series and a blank source cell. Test wrong import contracts and mismatched raw source fields, exact digest and schema checks, changed evidence, rollback after an injected failure, and rejection of mixed or intervening history.
- In disposable SQLite, run the authentic importer, export and apply the report with a test reviewer, and reconcile 1,848 decisions, 583 negative values and 200 reported zeros. Trace SWPP's `-157` MW report with MISO at `2025-07-07T00:00Z` to parent record `1085892` and the original UTC hour-ending label. Confirm replay preserves decision IDs and timestamps and import reuse still succeeds.
- Migrate a disposable copy of prepared SQLite. Compare existing rows and IDs, prior review report bytes and replay outcomes, and the prepared reliability HTTP response. Run SQLite integrity and foreign-key checks and verify the ordinary database SHA-256 remains unchanged.
- From `prototype/`, run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_selection gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_bilateral_import gridforecast.tests.test_eia_import gridforecast.tests.test_slice --verbosity 1`. Run `git diff --check` from the repository root.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/revisions.py`, `prototype/gridforecast/migrations/0016_bilateral_interchange_selection.py` | Register the observation family, add the protected pointer, and update the database check. |
| `prototype/gridforecast/initial_selection.py`, `prototype/gridforecast/management/commands/review_eia_bilateral_interchange_selection.py` | Add the bilateral report schema, counterparty keys and bounded eligibility. Reuse export, apply, and replay. |
| `prototype/gridforecast/tests/test_selection.py`, `prototype/gridforecast/tests/test_initial_selection.py` | Verify ledger semantics, report and replay behavior, and authentic source-to-decision trace. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document the command and trace one selected flow to its original report. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision and approval, index the ADR, and document verification. |
