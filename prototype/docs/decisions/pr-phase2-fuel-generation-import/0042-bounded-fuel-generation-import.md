# ADR-0042: Import reported fuel generation for the SWPP development week

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved, you're good to start impolementation,” approving the decision and its implementation scope.

## Context

[ADR-0041](../pr-phase2-fuel-generation/0041-fuel-generation-storage.md) defines the 16 reported fuel products, their exact source fields, and signed whole-MW candidate storage. [ADR-0026](../pr-phase1-eia-import/0026-eia-balance-csv-contract.md) defines the verified development package and record locators. Demand and archived forecasts use the bounded execution contract in [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md). [ADR-0039](../pr-phase2-aggregate-generation-import/0039-bounded-aggregate-generation-import.md) gives aggregate generation its own import identity. Neither transformation currently imports the fuel columns retained in the same CSV.

A read-only check of the committed SWPP package verified its hashes and parsed 168 rows across 168 UTC hours. Eight products have 168 reported numbers each and eight have 168 blanks each. The 1,344 reported numbers include 204 exact zeros. At UTC interval start `2025-07-07T00:00Z`, EIA parent record 216567 reports 17,636 MW of natural gas and 5,766 MW of wind without integrated battery storage. The reported wind-with-battery field is blank.

## Decision

Add `import_eia_fuel_generation_slice` for SWPP from July 7, 2025 at 00:00 UTC through July 14 at 00:00 UTC, end exclusive. Use the existing development package and the same `--source`, `--manifest`, and `--retrieval` overrides as the other bounded EIA commands. Require all 16 exact reported BALANCE headers from ADR-0041 before database writes. Preserve every original row, its complete raw payload, and its EIA parent locator.

Use parser `eia930-balance-fuel-slice`, version `1`, with the existing scope, artifact and manifest hashes, CSV/locator/time contracts, the exact product-to-reported-column mapping, and the ADR-0041 whole-MW numeric contract in its configuration. Share artifacts, acquisition evidence, and the 168-hour spine with the other bounded imports. Keep the fuel source records under the fuel import run. Reuse the existing pending-run, atomic-load, failure-recording, and verified-reuse behavior. Preserve the existing D/DF and aggregate generation command names, run identities, and saved summary formats.

Register candidates and quality evidence per fuel series and hour. Keep exact zeros and negatives, retain distinct source revisions, and record conflicting values for a fuel key. Preserve blank, malformed, fractional, and out-of-range fields in the payload with the existing field-specific quality issue codes. The `missing` issue records a blank field in a represented row. Fuel coverage eligibility and whether a blank is structural remain subject to a later decision under [ADR-0009](../pr-phase0-design/0009-quality-gates.md). An absent source hour appears once in the gap list and remains spine-only.

Record raw row count, represented and absent hours, total and per-product fuel candidate counts, per-product blank counts, numeric issue counts by code, and conflicting fuel-key count. Include zero counts for every declared product in the per-product counts. Verified replay checks the stored configuration, raw row membership, locators and payloads, candidate membership across all 16 products, matching numeric-rejection evidence, and the saved summary. Unexpected candidates from a different family under the fuel run cause reuse to stop. Preserve existing decisions and selection history under [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md). This command ends at candidate storage and diagnostics.

## Alternatives Considered

- Extend the existing aggregate generation run to produce fuel candidates. Its recorded transformation and summary describe only aggregate NG. A revised run would duplicate or change existing candidate evidence.
- Run a separate import per fuel. The source's wide rows would be copied into 16 runs, with extra work to verify which runs cover the same input and succeeded.
- Keep blanks in the raw payload and count them only in the summary. Field-specific issues reuse the existing diagnostic pattern and make each blank traceable through the same series and hour as numeric rejections. The added evidence increases the issue count even for categories that are blank all week.

## Rationale

One fuel run matches the wide CSV transformation and lets candidates for several fuels share one raw row. Reusing the approved bounded executor keeps the operating-hour, provenance, failure and replay rules consistent. Separate row, hour and product counts give the reviewer the denominators needed to interpret the import.

## Consequences

The authentic week is expected to add 168 run-scoped source rows, 1,344 numeric fuel candidates, and 1,344 blank-field diagnostics. The 168-hour spine remains shared. Multiple fuel specs target the same model, so reuse must compare the full candidate set across products and detect missing, extra, or misassigned evidence. Full-study CSV/workbook ingestion, coverage eligibility, reviewed selection, and generation-share calculation need later scoped work.

## Verification

- In a disposable database, import the authentic package through the command. Reconcile hours, raw rows, per-product counts, 1,344 candidates, 1,344 blanks, and 204 reported zeros. Trace the two reported values and the blank at parent record 216567 to one shared source record and hour. Replay and compare run, candidate and issue identities and saved timestamps.
- Use bounded test packages for a missing reported header, blank and invalid values, signed zero and negatives, fractional and out-of-range rejection, absent hours, and equal and conflicting revisions. Verify field-to-product validation during registration, including rejected numeric tokens.
- Exercise rollback and durable failure status, refusal of pending/failed runs, and reuse rejection after missing or altered raw evidence, candidates, or numeric rejection evidence, or the addition of unexpected candidates. Verify that a change to one fuel cannot be hidden by unchanged totals.
- Run all three EIA imports in a disposable database. Verify shared artifacts and hours, independent run-scoped source and candidate identities, unchanged D/DF and aggregate import configuration and summaries, and preservation of existing selection events and the prepared reliability HTTP result.
- Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_slice --verbosity 1` with the project Python 3.12 environment. Run `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_import.py` | Add the fuel import configuration and per-product diagnostics to the shared load and verification path. Verify candidate membership by model across its products. |
| `prototype/gridforecast/ingestion/electricity.py` | Register fuel candidates and quality issues with the reported field validated for the product before parsing. |
| `prototype/gridforecast/management/commands/import_eia_fuel_generation_slice.py` | Expose the bounded importer and JSON summary. |
| `prototype/gridforecast/tests/test_eia_import.py`, `prototype/gridforecast/tests/test_electricity.py` | Verify import, validation, rollback, replay, and compatibility. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document running the command and tracing an imported fuel value. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record approval, index the decision, and log verification. |
