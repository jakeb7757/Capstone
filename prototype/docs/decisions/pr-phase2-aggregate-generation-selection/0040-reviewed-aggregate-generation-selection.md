# ADR-0040: Review and select aggregate generation for the SWPP development week

**Status:** Approved
**Date:** 2026-11-18
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-18. The developer replied “Approved” to the request to approve this ADR and its implementation scope.

## Context

[ADR-0038](../pr-phase2-aggregate-generation/0038-aggregate-generation-storage.md) stores reported aggregate net generation (`NG`). [ADR-0039](../pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md) imports candidates from the authentic SWPP development package under a dedicated run. [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) implements typed decisions for demand and published forecasts. [ADR-0028](../pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md) authorizes initial batch review for those two products. NG needs its own typed reference and review scope before later analytical work can use selected generation under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md).

## Decision

Add a nullable, protected `aggregate_generation_candidate` foreign key to `SelectionDecision`. A selected event must have exactly one candidate pointer across the three families. An excluded or unresolved event must have none. The selection service checks the candidate family, series, hour, complete evidence snapshot, and succeeded import. The latest event is the only current authority for its key and becomes stale when any candidate or quality issue is added, including an equal-valued revision. This extends the existing ledger and keeps its existing sequence and eligibility rules.

Add `review_eia_generation_selection` with `--export PATH` and `--apply PATH`. Use an NG-only schema identifier and the fixed SWPP UTC window from July 7, 2025 at 00:00 to July 14 at 00:00, end exclusive. Reuse the existing batch review service with an explicit NG configuration while preserving the D/DF command and its v1 report shape. Export all 168 expected NG keys with the stored values, original source locators and payloads, import identity and status, quality evidence, and prior decision state. Print the file's SHA-256 and the count of blocked keys. Export must be read-only for SQLite and refuse to overwrite a report.

Apply requires the exact reviewed bytes' SHA-256, reviewer, and reason. For each key, initial application requires one candidate from a succeeded import, zero quality issues, and zero prior decisions. Compare the full report with current evidence and write all decisions in one transaction. An exact replay verifies and preserves the original 168 events. Mixed history, changed evidence, or intervening decisions stop the batch. The developer must inspect the actual report and separately authorize its digest, reviewer, and reason before application to the ordinary database.

## Alternatives Considered

- Add NG to the existing D/DF review report. This would bind NG to the 336-key D/DF scope and require compatibility handling for existing reports and decisions.
- Add an explicit NG option to `review_eia_selection`. This could preserve the default behavior, but puts two distinct report scopes behind the same command. A dedicated command makes the reviewed family apparent and follows the bounded importer entry point.
- Require 168 individual review writes. The existing ledger could support them after the model change, but this would forgo a single inspectable report, atomic application, and verified batch replay.

## Rationale

A protected typed pointer keeps the selected value traceable to its source record and allows the database to enforce the decision's pointer shape. Reusing the approved workflow gives NG an explicit human review step while keeping the existing D/DF review and prepared reliability path independent of generation review.

## Consequences

The forward SQLite migration may rebuild the decision table to replace its check constraint. Verify that it preserves existing decision IDs, evidence, and frozen reliability inputs. The initial batch blocks on gaps, additional revisions, and quality issues. Full-study batch review and analytical eligibility for generation shares remain later decisions. The report and digest identify the reviewed bytes. Human inspection and authorization are separate acts.

## Verification

- Test database pointer shapes, protected references, wrong family or hour, pending and failed imports, and stale selection after equal-valued candidates or quality issues. Verify that unresolved or excluded events prevent fallback to older decisions.
- Test that the NG export shows all 168 expected keys, is read-only, refuses overwrite, and rejects cross-workflow reports. Verify blocked or stale evidence, changed digest, mixed history, and injected mid-batch failure leave the ledger without partial changes.
- In an isolated database, use the committed package to import and review NG with a test reviewer. Verify 168 selected keys, trace 43,941 MW at `2025-07-07T00:00Z` to EIA parent record 216567, and check replay preserves decision IDs and timestamps. Check that repeating the import preserves those selections.
- Migrate a disposable copy of the prepared Phase 1 database and verify existing records and foreign keys, original D/DF report compatibility, and the same HTTP 200 response body before migration and after NG selection. Check that the ordinary database file is unchanged.
- Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_selection gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_slice --verbosity 1` from `prototype/` using the configured Python 3.12 environment. Run `git diff --check` from the repository root.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/revisions.py`, `prototype/gridforecast/migrations/0010_aggregate_generation_selection.py` | Add the protected NG reference and extend the pointer constraint and validation. |
| `prototype/gridforecast/selection.py`, `prototype/gridforecast/initial_selection.py` | Extend typed selection and reuse bounded report generation, validation, application, and replay for the NG scope. |
| `prototype/gridforecast/management/commands/review_eia_generation_selection.py` | Expose the NG export and application operations. |
| `prototype/gridforecast/tests/test_selection.py`, `prototype/gridforecast/tests/test_initial_selection.py` | Cover ledger and command behavior, including the authentic NG trace and compatibility with D/DF v1. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document command usage, the source-to-ledger trace, and the review boundary. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, its approval status, and actual verification. |
