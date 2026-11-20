# ADR-0051: Import full-study demand and archived forecasts

**Status:** Approved

**Date:** 2026-11-20

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-20. The developer replied “ADR approved” to the request for approval of this decision and its implementation plan.

## Context

[ADR-0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md) froze the 2025 EIA source package for SWPP, MISO, and ERCO. [ADR-0005](../pr-phase0-design/0005-relational-record-families.md) defines an independent authority-hour spine. [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md) defines atomic load, durable failure evidence, and exact replay for one development extract. The annual import combines two BALANCE extracts with three workbook supplements and needs a single completion boundary across those inputs.

A read-only probe confirmed that the frozen study and development BALANCE packages share the same July–December parent and saved acquisition. All 168 development rows have identical field values in the study extract. Loading the same rows as separate study candidates into the development database would add candidate IDs to those hours. The existing review ledger would then correctly mark the earlier decisions stale because their evidence sets changed.

## Decision

1. Add `import_eia_study_demand` to import the frozen BALANCE and workbook inputs into the existing Django schema. Verify the study package before database writes. Expose the study database through explicit `--settings=config.study_settings` commands for migration and import. This settings module uses `prototype/db.study.sqlite3` and inherits the existing local runtime settings. The importer rejects a database that contains a bounded D/DF slice run before recording new evidence. Test the importer in a disposable database.
2. Create the independent UTC spine from December 1, 2024 through January 1, 2026, with the end exclusive. Use Central clock rules for SWPP and ERCO and fixed UTC−05 for MISO under [ADR-0007](../pr-phase0-design/0007-time-conventions.md). Reuse compatible authority, hour, and series keys. Count 26,280 target and 2,232 warm-up hours separately. An absent source row leaves its expected hour on the spine.
3. Read BALANCE `Demand (MW)` and `Demand Forecast (MW)` and workbook `Demand` and `Demand forecast`. Use the declared source timestamps and original workbook epoch. Retain all raw field labels and string/null values, including adjusted and imputed fields. Retain the BALANCE extract record number and original parent ordinal and line span. For workbooks retain the original workbook, worksheet, row, and field-to-cell mapping, including the original UTC serial and workbook column order via the retained layout. Create separate D and DF candidates from the reported fields with the existing exact whole-MW policy. Preserve valid signed values, duplicates, conflicting candidates, and source-linked numeric diagnostics. Leave review decisions to the later selection workflow.
4. Retain one logical `ImportRun` per consumed extract under [ADR-0022](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) and [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md). Anchor each run to the stored extract bytes and use the parser version and configuration for scope, source fields and layout, original parent hash, and CSV locator table hash. Register parent, extract and locator artifacts where applicable and preserve the saved acquisition as retrieval evidence. Record all new runs as pending together. In one transaction, persist the spine, raw evidence, candidates, issues and succeeded statuses for the five runs. On a handled load failure, roll back the new load data and retain failed run diagnostics. Refuse automatic retries and stop on an incomplete mix of existing and missing run identities.
5. Use batched SQLite writes and reads for the annual load and replay. Validate raw payloads, locators, authority-hour and series relationships, exact MW and issue derivation before persistence and enforce existing database keys. Successful replay compares stored provenance, spine, raw records, candidates, import-generated issues, and original summaries to the verified inputs. Preserve original identities, timestamps and later review history. Report raw row, represented-hour, candidate, numeric-issue, conflicting-key and absent-hour counts by authority and period. A candidate count measures parsed values before review and eligibility gates.

## Alternatives Considered

- Run the development importer once per authority and input window. Its package and replay contracts are fixed to one SWPP week. Annual inputs would require changing those contracts and would leave completion spread across independent calls.
- Use one import run anchored to the study manifest. A manifest includes acquisition evidence. Extract-level identities preserve the distinction between data and transformation identity and the date of acquisition, while one transaction still makes completion atomic.
- Import alongside the development data and reuse matching evidence across different runs. Cross-run reuse would need a new way to link the study run to preexisting raw records or candidates. A separate study database preserves both workflows using the current schema and review ledger.

## Rationale

An explicit study database protects the existing development workflow and gives the annual import a reproducible starting point. The setup uses the same Django application, models, migrations, and requirements. Original record locators support source audit and the atomic boundary makes the five-input load verifiable as a unit.

## Consequences

Developers use the study settings for this preparation task and the existing settings for the SWPP development slice. Pending or failed study imports require inspection. The annual import leaves demand and forecast candidates available for future review. Full-year generation, interchange, NOAA, annual quality gates, and dashboard preparation follow separately.

## Verification

- Test package failure before writes, exact field and locator mapping, UTC boundaries and clocks, missing and invalid values, duplicates and conflicts, transaction rollback and persisted failure state, replay corruption detection, stable IDs and zero automatic selections, and a database with a prior development D/DF import. Keep the existing source, bounded D/DF import, and authority-spine tests passing.
- Run the command twice on a migrated disposable SQLite file with the frozen artifacts. Reconcile 28,512 raw BALANCE/workbook records, 26,280 target hours and 2,232 warm-up hours. The independent source probe found 26,209 target D candidates, 26,208 target DF candidates, 2,232 warm-up candidates per family, and 71 target D blanks and 72 target DF blanks. Check the first January workbook row and the July SWPP CSV locator and confirm unchanged evidence IDs, timestamps and summaries on replay.
- Run Django checks, the migration drift check, and `git diff --check`. Record timings and counts from the actual load and replay. Inspect the existing development database through read-only checks if needed.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_study.py` | Reuse the verified package parsing pass to expose BALANCE and workbook rows with original locators. Preserve the verifier CLI output and the frozen package contract. |
| `prototype/gridforecast/ingestion/eia_study_demand.py`, `prototype/gridforecast/management/commands/import_eia_study_demand.py` | Import and verify reuse of the annual D/DF candidate evidence under the proposed transaction and provenance contract. |
| `prototype/config/study_settings.py` | Inherit the local settings and point SQLite at the study-specific file when explicitly selected. |
| `prototype/gridforecast/tests/test_eia_study_demand.py` | Test annual spine, lineage, import integrity, replay, and development-slice coexistence guard. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document study setup, import/replay, and the annual path from source row to SQLite. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, scope approval, and verification. |
