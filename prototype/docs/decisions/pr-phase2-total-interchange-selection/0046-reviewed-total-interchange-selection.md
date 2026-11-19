# ADR-0046: Review and select reported total interchange for the SWPP development week

**Status:** Approved
**Date:** 2026-11-19
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request to approve this decision and its implementation scope.

## Context

[ADR-0044](../pr-phase2-total-interchange/0044-total-interchange-storage.md) stores the reporting authority's signed whole-MW total (`TI`) separately from bilateral flows. [ADR-0045](../pr-phase2-total-interchange-import/0045-bounded-total-interchange-import.md) imports the reported `Total Interchange (MW)` field for the SWPP development week. The verified package contains one reported value in each of 168 hours, including 59 negatives and no blanks. The review ledger currently supports demand, forecasts, aggregate generation, and fuel generation. Adding total interchange gives later analysis a traceable, explicitly reviewed revision under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) and [ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md).

## Decision

Add a nullable, protected `total_interchange_candidate` foreign key to `SelectionDecision`. Extend the database constraint so a selected event has exactly one of the five typed candidate pointers and an excluded or unresolved event has none. Reuse the existing service's family, series, hour, evidence, and succeeded-import checks. The latest event governs its key. A new candidate or quality issue makes its evidence stale, including an equal-valued revision.

Add `review_eia_total_interchange_selection` with `--export PATH` and `--apply PATH`, using schema `gridforecast-initial-total-interchange-review-v1`. Reuse the batch service from [ADR-0040](../pr-phase2-aggregate-generation-selection/0040-reviewed-aggregate-generation-selection.md) for the 168 expected SWPP UTC starts from July 7 at 00:00 through July 14, 2025 at 00:00, end exclusive. Export all keys with candidate values and IDs, original fields and locators, retained source records, import identities and statuses, quality issues, and decision history counts and latest events. Include `total_interchange_candidates` and the standard blocked-key summary. Export reads SQLite without writes, refuses to overwrite an existing file, and prints the report's SHA-256.

For initial batch application each key must have an existing hour, exactly one numeric candidate, no quality issues, and no prior decision. The candidate must point to the reported BALANCE field and come from a succeeded ADR-0045 run whose parser name and version, scope, product, field, and numeric contract match the approved import configuration. Report ineligible candidates with their retained evidence and block the batch. Reported negatives and zeros follow the same eligibility rule as positives. Absent hours, blank fields, additional revisions, and conflicts also block this initial batch. Full-study selection and coverage rules remain separate under [ADR-0009](../pr-phase0-design/0009-quality-gates.md).

Apply requires the exact reviewed bytes' SHA-256, reviewer, and reason. Compare the report with live evidence, append all 168 decisions in one transaction, and verify the resulting history before commit. Exact replay preserves the original decision IDs and timestamps. Changed evidence, mismatched reviewer or reason, and mixed or intervening history stop the batch. The developer reviews the actual report and authorizes its digest, reviewer, and reason separately before applying to the ordinary database.

## Alternatives Considered

- Add TI to an existing review command. This would either change an existing report contract or add multiple review scopes to a command. A dedicated command follows the TI importer and gives the report its own schema.
- Allow any succeeded run to supply a candidate. The model also accepts the approved workbook field. Future workbook and full-study reviews need their own selection scope. Checking the ADR-0045 identity keeps this command aligned with the bounded BALANCE import.
- Apply a partial batch when hours are missing. That would require a separate eligibility policy. The verified development package supports a complete 168-key review.

## Rationale

The typed pointer preserves the source-to-selection trace and lets SQLite enforce the pointer shape. The shared review workflow gives the developer one inspectable report and an atomic apply. The TI schema keeps existing demand, forecast, aggregate-generation, and fuel-generation report formats and replay behavior compatible.

## Consequences

SQLite may rebuild the selection table when replacing its check constraint. Verify that prior decision IDs, evidence, and saved reliability inputs survive the forward migration. The initial apply deliberately stops when any key is blocked. Later quality and analytical work still needs to evaluate coverage and account for missing observations.

## Verification

- Verify pointer shape and protected references, exact signed values, wrong family or hour, pending and failed imports, stale selection after added candidates or issues, and no fallback to an older event.
- Verify all 168 report keys and read-only export, refusal to overwrite or apply another schema, and blocking on missing, extra, non-succeeded, or wrong-import evidence. Exercise digest and evidence changes, mixed or intervening history, and an injected mid-batch failure. Verify that failed application leaves the ledger without partial writes.
- In an isolated database, import the committed package, apply the TI review with a test reviewer, and reconcile all 168 decisions and 59 negative values. Trace 15 MW at `2025-07-07T00:00Z` to EIA parent record `216567` and the retained `07/07/2025 1:00:00 AM` label. Verify exact decision replay and import reuse.
- Migrate a disposable prepared SQLite copy with existing electricity decisions. Verify existing IDs, evidence, SQLite integrity and foreign keys, byte-identical prior review exports on equivalent evidence, prior replay behavior, and the same prepared reliability HTTP response. Verify that the ordinary database digest stays unchanged.
- From `prototype/`, run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_selection gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_slice --verbosity 1` in the project Python 3.12 environment. Run `git diff --check` from the repository root.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/models/revisions.py`, `prototype/gridforecast/migrations/0014_total_interchange_selection.py` | Register the TI candidate type, add the protected pointer, and migrate the one-pointer constraint. |
| `prototype/gridforecast/initial_selection.py`, `prototype/gridforecast/management/commands/review_eia_total_interchange_selection.py` | Add TI schema, bounded import eligibility, and command entry point. Reuse existing report, atomic application, and replay code. |
| `prototype/gridforecast/tests/test_selection.py`, `prototype/gridforecast/tests/test_initial_selection.py` | Verify ledger rules, report behavior, compatibility, and the authentic source-to-decision trace. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document usage and trace a selected total back to its reported value. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval, index the decision, and document actual verification. |
