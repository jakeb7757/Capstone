# ADR-0039: Import bounded aggregate generation under its own run identity

**Status:** Approved
**Date:** 2026-11-18
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-18. The developer said “All approved” in response to the decision and implementation scope below.

## Context

[ADR-0038](../pr-phase2-aggregate-generation/0038-aggregate-generation-storage.md) approves storage of reported aggregate net generation (`NG`). The committed SWPP development package already contains the reported `Net Generation (MW)` field. The Phase 1 importer processes demand and archived forecasts only. Its `ImportRun` configuration, raw records, candidate counts, and summary describe that transformation. Each typed candidate inherits its run identity through its `SourceRecord`.

A read-only pass through the package verifier and row parser confirmed 168 distinct UTC hours, 168 valid whole-MW values, and 43,941 MW at 2025-07-07 00:00 UTC at EIA parent record 216567.

## Decision

Add an explicit `import_eia_generation_slice` command for the existing SWPP UTC slice from 2025-07-07 00:00 to 2025-07-14 00:00, end exclusive. Read the same hash-verified compressed extract, record map, and retrieval sidecar as `import_eia_slice`. Require the reported `Net Generation (MW)` field in the verified package header. Preserve the complete raw payload and locator under the existing CSV and UTC conventions. Accept the same source, manifest, and retrieval path overrides as the existing command.

Use a separate `ImportRun` under parser name `eia930-balance-ng-slice`, version `1`. Its configuration includes the existing scope, manifest and parent hashes, CSV/locator/time contracts, and the `NG` product, exact source field, and ADR-0038 numeric contract. Share content-addressed parent/extract artifacts, acquisition evidence, and the expected hour spine. Store a `SourceRecord` for each package row under the `NG` run with the same deterministic source locator and original-source evidence. Phase 1 run identities and manifests continue to represent their original transformation.

Reuse [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md)'s verified-input, pending-run, atomic-load, failure-recording, and verified-reuse lifecycle. Create only the `NG` series, its candidates, and related quality evidence, along with shared provenance or hours where absent. Process exact signed whole MW under ADR-0038. Retain blank, malformed, fractional, and out-of-range values in raw evidence with the applicable quality issue. Preserve conflicting revisions and record their conflicts. The expected hour count, represented hours, absent hours, raw row count, `aggregate_generation_candidates`, numeric issues, and conflicting keys are separate summary fields.

An identical rerun verifies the retained configuration, raw membership and locators, `NG` candidates and rejected-value evidence, and the saved summary. It returns the same run and preserves original record identities and timestamps. Corrupt or incomplete runs stop under the existing lifecycle. The import creates candidates for later review. This decision covers the one authoritative CSV field and the bounded sample. Workbook ingestion, full-study packaging, and the `NG` selection policy follow in separate tasks.

## Alternatives Considered

- Add `NG` observations to the existing demand/forecast run. Those observations would inherit a run whose recorded transformation and summary cover different outputs.
- Replace the Phase 1 importer with a new combined transformation. This would introduce new demand/forecast candidate identities when loading the same package and could make reviewed Phase 1 evidence stale.
- Add a new provenance relation for multiple transformations per raw row. That would require a schema and lifecycle change for a task that existing run-scoped source records can cover.

## Rationale

The separate run makes provenance and failure handling match the transformation that produced each candidate. Reusing the source package, hour spine, and executor conventions keeps the change small and lets the existing demand/forecast workflow continue to use its original saved identities.

## Consequences

When both imports run, the package has two sets of run-scoped raw rows that reference the same source evidence. They represent separate transformations over the same inputs. The expected spine still has 168 hours. Candidate counts and missingness remain family-specific. A failed `NG` load leaves its run status and shared artifact evidence available for inspection.

## Verification

- In an isolated database, import the committed package and independently trace the 43,941 MW anchor to original record 216567. Verify the 168-hour spine, 168 raw rows, and 168 candidates for this run. Repeat the command and check identical identities, timestamps, and counts.
- Exercise a missing reported header, malformed and out-of-range numbers, fraction and blank handling, exact zero and negative values, a conflicting revision, absent intervals, load rollback, refusal of incomplete state, and refusal of corrupt successful-state reuse.
- Run the two commands against the same isolated database. Verify shared artifact and hour identities, preservation of the original D/DF run, and zero new decisions. Confirm the existing D/DF import continues to reuse its own run.
- Run the focused importer and electricity tests, the authentic Phase 1 HTTP regression, Django system checks, and the migration-drift check.

## Implementation scope

- `prototype/gridforecast/ingestion/eia_import.py` for the bounded `NG` import and reuse of the existing executor.
- `prototype/gridforecast/ingestion/electricity.py` for registration of reported `NG` candidates and quality evidence.
- `prototype/gridforecast/management/commands/import_eia_generation_slice.py` for the thin management command.
- `prototype/gridforecast/tests/test_eia_import.py` and `prototype/gridforecast/tests/test_electricity.py` for the import and registration contracts.
- `prototype/README.md` and `prototype/docs/DJANGO_GUIDE.md` for usage and the path from raw source rows to candidates.
- This ADR, `prototype/docs/decisions/README.md`, and `AI_LOG.md` for approval, indexing, and verification.

The main regression risk is a change to the Phase 1 import configuration, summary, or command behavior during executor reuse. Capture and compare those outputs before and after the `NG` task.
