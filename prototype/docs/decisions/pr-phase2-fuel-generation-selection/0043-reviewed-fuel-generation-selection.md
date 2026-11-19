# ADR-0043: Review and select reported fuel generation for the SWPP development week

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved, go ahead and implement,” approving this decision and the listed implementation scope.

## Context

[ADR-0041](../pr-phase2-fuel-generation/0041-fuel-generation-storage.md) defines the 16 reported fuel series. [ADR-0042](../pr-phase2-fuel-generation-import/0042-bounded-fuel-generation-import.md) imports their numeric candidates and records blank fields as source-linked diagnostics. The committed extract has 168 SWPP hours and 2,688 fuel-hour keys. It contains 1,344 numeric observations, including 204 reported zeros, and 1,344 blank fields. Eight products have a numeric value at every hour and eight are blank throughout the week. The existing aggregate review requires a clean candidate at every expected key, so applying that rule to the fuel report would block review of every reported value.

## Decision

Add a nullable, protected `fuel_generation_candidate` foreign key to the existing `SelectionDecision` model. Extend the SQLite pointer constraint so a selected event references exactly one typed candidate and excluded or unresolved events have no pointer. Use the existing selection service to verify the candidate's family, product series, authority-hour, complete evidence snapshot, and succeeded import. The latest decision governs the key under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) and [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md). Added candidates or quality issues invalidate the selection for their key, including equal-valued revisions.

Add `review_eia_fuel_generation_selection` with `--export PATH` and `--apply PATH`, a distinct `gridforecast-initial-fuel-generation-review-v1` schema, and the fixed SWPP window from July 7, 2025 at 00:00 UTC to July 14 at 00:00 UTC, end exclusive. Reuse the bounded review service from [ADR-0040](../pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md). Export every expected hour and product with the candidates, quality issues, original raw evidence and locators, import identities and statuses, and prior decisions. Include per-product and total counts for numeric candidates, proposed selections, verified blanks, and blocked keys. Export reads SQLite without writes, refuses to overwrite a report, and prints the file digest and summary. Preserve both existing report schemas, summaries, and replay behavior.

For an initial application, classify every key under the fuel report schema:

- **Propose selection** for an existing authority-hour with one numeric candidate from a succeeded bounded fuel import, zero quality issues, and no prior decision. Reported zeros and negatives follow the same rule as other reported values.
- **Record a reported blank in the report** when the hour exists, there are no numeric candidates or prior decisions, and the only issue is a `missing` diagnostic linked to a succeeded bounded fuel import. Verify that the retained reported field for that product and hour is blank, using the existing importer field mapping, timestamp conversion, and blank rule. The diagnostic and source row stay in the report. The key receives no selection event and has no selected value.
- **Block the batch** for any other key. This includes absent hours, unexplained missing candidates, invalid or conflicting evidence, multiple candidates even when values agree, evidence from an ineligible import, and prior decisions outside exact replay. Require at least one proposed selection to apply the report.

Application requires the reviewed file's exact SHA-256, reviewer, and reason. Compare the full report with live evidence and history before writing. Append all proposed selections in one transaction, then verify the full report and resulting history inside that transaction. An exact replay verifies the same selections and confirms the reported blank keys still have no decisions. A changed blank or selected key, altered source evidence, or mixed or intervening history stops the batch. Applying to the ordinary database requires the developer to review the actual report and separately authorize its digest, reviewer, and reason.

This decision covers initial selection for the development week. The observed blanks establish only what the source reported during that window. The full-study fuel coverage denominators and structural nonreporting rules require a separate reviewed task under [ADR-0009](../pr-phase0-design/0009-quality-gates.md). Generation shares, reliability inputs, and regression are outside this task.

## Alternatives Considered

- Require one clean numeric candidate at all 2,688 keys. This preserves the existing aggregate rule exactly and prevents the authentic fuel batch from applying because half the source fields are blank.
- Apply a report for each fuel product. This keeps clean series individually reviewable and requires multiple reports and transactions to reconcile the same set of source rows.
- Write exclusion events for verified blanks. This would add 1,344 decisions to restate linked source diagnostics and would encode a review outcome for keys with no numeric revision to select.

## Rationale

A fuel-specific report preserves the complete inventory while allowing the developer to approve observed numeric values in one batch. The blank rule relies on retained source evidence and keeps every other unresolved key visible as a blocker. The typed pointer allows SQLite to protect the selected revision and preserves the existing selection service as the entry point for decisions.

## Consequences

SQLite may rebuild the selection table while replacing its pointer constraint. Existing decision IDs and frozen analysis references must survive the migration. The report includes all 2,688 keys and may take longer to export and apply than the aggregate review. Measure the authentic run and replay before considering changes to the shared review service's performance. Tests must catch two compatibility risks in the current service, which assumes one product per candidate type when counting candidates and serializing decision pointers.

## Verification

- Test the protected reference, exact pointer shape, wrong product or hour, succeeded-import requirement, exact evidence membership, and stale selection after an equal revision or added issue. Check that an event at one fuel key does not invalidate another fuel at the same hour.
- Test read-only export, no-overwrite behavior, deterministic ordering, summary counts, cross-schema rejection, exact byte digest, and verified blank handling. Exercise absent hours, missing or contradictory blank evidence, invalid values, equal and conflicting candidates, and pending or failed imports. Test stale evidence on both numeric and blank keys, rollback after an injected write failure, and refusal of mixed history.
- On a disposable database, import the authentic extract and apply the reviewed report with a test reviewer. Confirm 2,688 report keys, 1,344 selected candidates, 1,344 blank keys with no decisions, and 204 selected zeros. Trace 17,636 MW of natural gas, 5,766 MW of wind without integrated battery storage, and the blank wind-with-battery field to EIA parent record 216567 at `2025-07-07T00:00Z`. Verify exact replay preserves decision identities and timestamps, and repeat import preserves candidate and issue evidence.
- Migrate a disposable copy with demand, forecast, and aggregate decisions. Verify existing IDs and evidence, SQLite integrity and foreign keys, compatibility of the original D/DF and aggregate reports and replay, and the same prepared reliability HTTP response. Check that the ordinary database bytes stay unchanged.
- From `prototype/`, run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_selection gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_slice --verbosity 1` with the project's Python 3.12 environment. Run `git diff --check` from the root.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/revisions.py`, `prototype/gridforecast/migrations/0012_fuel_generation_selection.py` | Add and validate the protected fuel pointer and migrate its SQLite constraint. |
| `prototype/gridforecast/initial_selection.py`, `prototype/gridforecast/management/commands/review_eia_fuel_generation_selection.py` | Export, apply, and verify the fuel review through the existing ledger and bounded review workflow. |
| `prototype/gridforecast/tests/test_selection.py`, `prototype/gridforecast/tests/test_initial_selection.py` | Verify ledger rules, report behavior, authentic counts and lineage, and compatibility. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document review usage and how to trace a fuel selection and a blank field. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, approval, and verification. |
