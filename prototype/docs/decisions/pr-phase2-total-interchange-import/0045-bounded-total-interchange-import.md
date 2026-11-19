# ADR-0045: Import reported total interchange for the SWPP development week

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request for approval of this decision and its listed implementation scope.

## Context

[ADR-0044](../pr-phase2-total-interchange/0044-total-interchange-storage.md) adds the `TI` series and signed whole-MW candidate storage. [ADR-0026](../pr-phase1-eia-import/0026-eia-balance-csv-contract.md) defines the committed SWPP development package and its parent record locators. The existing imports for demand, forecasts, aggregate generation, and fuel generation retain the reported total in their raw payloads. `register_candidate()` has no path for total interchange yet.

A read-only check verified the packaged hashes and parsed 168 reported totals across 168 distinct UTC hours. There are 59 negatives, 109 positives, and no blanks or zeros. Values range from −1,087 to 1,389 MW. At UTC interval start `2025-07-07T00:00Z`, the reported total is `15` MW at EIA parent record `216567`, with original UTC hour-ending label `07/07/2025 1:00:00 AM`.

## Decision

Add `import_eia_total_interchange_slice` for SWPP UTC starts from July 7, 2025 at 00:00 through July 14 at 00:00, end exclusive. Use the existing development package and the existing `--source`, `--manifest`, and `--retrieval` overrides. Verify the exact `Total Interchange (MW)` header against both the manifest and CSV before database writes. Preserve the complete raw payload and original parent locator. Adjusted, imputed, and summed bilateral fields remain in the raw payload. The bounded command reads the reported BALANCE field, and the shared registration path accepts the two reported field names approved in ADR-0044. Check the field before parsing so a blank in an unapproved field cannot create a diagnostic for `TI`.

Use parser `eia930-balance-ti-slice`, version `1`, with the existing package, scope, CSV, locator, and time contracts and configuration entries `product=TI`, `source_value_field=Total Interchange (MW)`, and `numeric_contract=whole-mw-adr0044-v1`. Share parent and extract artifacts, acquisition evidence, and the expected authority-hour spine. Store source records and candidates under this run's identity.

Reuse [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md)'s pending-run, atomic-load, durable-failure, and verified-reuse lifecycle. Preserve signed whole-MW values, equal and conflicting revisions, and the field-specific issues for blanks and rejected numeric text. Absent hours remain on the spine and appear in the gap list. Report `total_interchange_candidates`, represented and expected hours, source rows, absent UTC hours, numeric issues by code, and conflicting key count with the existing run/provenance fields. Reuse checks the saved configuration and summary, exact raw record and TI candidate membership, locators, and required numeric-rejection evidence. Reject candidates from other observation families attached to a TI run. Pending or failed identities remain available for inspection and stop on replay. The import ends at candidate registration and diagnostics. Reviewed TI selection, bilateral ingestion, and full-study preparation follow in separate tasks.

## Alternatives Considered

- Add TI to the existing demand/forecast, aggregate, or fuel run. Each run already declares its outputs and has saved evidence under that identity. Adding a product would change the meaning of its saved configuration or require replay under another identity.
- Build a TI-only importer alongside the existing executor. It would duplicate package validation, hour-spine handling, and transaction/replay rules.
- Compute a total from bilateral reports. This would substitute a component sum for the authority's reported total and carry bilateral coverage gaps into the total series.

## Rationale

A separate execution identity follows the tested aggregate and fuel import pattern and preserves the source lineage of each candidate. Reusing the executor keeps rollback and replay behavior consistent. The reported field supplies the signed total specified in the approved regression design.

## Consequences

The authentic package should add 168 TI source records and 168 TI candidates to a prepared development database. The separate source records preserve run ownership at the cost of duplicated raw payloads. Preflight and replay must detect invalid header declarations and corrupted evidence. Existing command configurations, summaries, decisions, and prepared reliability inputs provide the compatibility baseline. The sample can establish bounded import behavior. Annual completeness and electrical consistency still require the checks in [ADR-0009](../pr-phase0-design/0009-quality-gates.md).

## Verification

- Run the new command against the committed package in a disposable database. Reconcile all 168 values, 59 negatives, zero reported zeros, and the 15 MW source trace. Confirm that command defaults and explicit paths find the same evidence. Replay and compare saved IDs, timestamps, and summary.
- Test missing reported headers and mismatches between actual and declared headers before writes. Exercise signed values and exact zeros, blank/malformed/fractional/out-of-range input, equal and conflicting revisions, and absent hours. Test that adjusted, imputed, and component-sum fields cannot produce candidates or numeric-rejection issues for TI.
- Exercise load rollback and the retained failed run, pending/failed refusal, and reuse refusal after altered raw rows, candidates, numeric-rejection evidence or saved summaries, or the addition of an unexpected candidate from another family.
- On a disposable prepared SQLite copy, compare prior demand/forecast, aggregate, and fuel run identities and saved summaries, reviewed selections, shared artifact and spine IDs, and the reliability HTTP response across the load and replay. Check SQLite integrity and foreign keys and verify the ordinary database digest.
- Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_slice --verbosity 1` in the project Python 3.12 environment. Run `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_import.py`, `prototype/gridforecast/ingestion/electricity.py` | Configure the TI run and reuse the bounded executor. Register TI candidates and quality issues with reported-field validation. |
| `prototype/gridforecast/management/commands/import_eia_total_interchange_slice.py` | Expose the bounded command and JSON summary. |
| `prototype/gridforecast/tests/test_eia_import.py`, `prototype/gridforecast/tests/test_electricity.py` | Verify the importer and shared candidate registration. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document the command and the path from the reported field to the stored candidate. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, approval, and verification. |
