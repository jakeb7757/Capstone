# Phase 1 W2 - NOAA source preflight and import planning

**Current status (2026-11-17):** ADRs 0030-0034 are Approved. After the documentation revision, the developer stated "All are approved, get started on implementation." B1 source/numeric candidate alignment is implemented and verified; the developer practical and full-diff review are recorded. [ADR-0034](0034-windows-source-recovery.md) records the developer-approved Windows recovery. All six source responses are acquired/verified, and the fifteen-file B2 package plus station import commands are implemented. All 225 tests and ordinary import/reuse passed; B2 practical modification/passing rerun and full-diff inspection are recorded; staged inspection and explicit commit/push authorization are confirmed; the branch is published in [Draft PR #15](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/15), awaiting developer merge.

**Branch:** `docs/phase1-noaa-import-plan`, originating from W1 merge `578f5aa` ([PR #14](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/14)). Prior drafting, source inspection, staged review and checkpoint publication authority are recorded in [AI_LOG.md](../../../../AI_LOG.md); they are historical, scoped evidence.

## Governing decisions

| Record | Substantive choice | Status |
|---|---|---|
| [ADR-0030 - new source snapshot](0030-fresh-noaa-source-acquisition.md) | Acquire a new NOAA vintage when the original parents are unavailable. | Approved; preflight complete |
| [ADR-0031 - source acceptance and lineage](0031-noaa-psv-source-contract.md) | Fixed source/header profile, parent-record locators and station-scoped package evidence. | Approved |
| [ADR-0032 - temperature storage](0032-temperature-storage.md) | Nullable exact integer tenths Celsius, precision/missingness policy and raw/numeric agreement. | Approved |
| [ADR-0033 - station import boundary](0033-noaa-import-execution.md) | Independent station runs, explicit partial-package failure and adoption of ADR-0027's lifecycle for NOAA. | Approved |
| [ADR-0034 - Windows source recovery](0034-windows-source-recovery.md) | New six-response acquisition with unchanged approved PSV hashes and actual new HOMR/retrieval evidence. | Approved |

The `Station_ID` to `STATION` mapping correction is routine under the updated AGENTS.md. It is grouped into B1 and must be documented transparently against ADR-0029's contrary spelling; no separate ADR is justified solely for that correction. B1 corrects the validator/tests and adds a dated erratum to ADR-0029, preserving its approved body/status.

## Implementation planning

The [NOAA implementation plan](../../PHASE1_NOAA_IMPORT_PLAN.md) now owns the detailed source/package and numeric contracts, future files/commands, acceptance checks, risks and alternatives. It separates:

- **B1:** Correct source-column validation and implement explicitly approved numeric storage; synthetic candidate tests and a schema-only migration.
- **B2:** Construct/audit the authentic offline package and import/reimport station candidates, after B1 review under the approved plan's execution boundary.
- **W3 and later:** Reviewed weather revisions, mappings, station-hour choices and authority proxies; persisted analysis and Django output.

Technical and B1 implementation approval are now explicit. Actual commands/results, the completed B1 practical/full-diff review and the B2 source-evidence handoff belong in AI_LOG.md; ADRs retain their approved decision bodies and approval metadata.

## Source evidence and limits

[ADR-0030's measured W2A results](0030-fresh-noaa-source-acquisition.md#w2a-acquisition-and-inspection-results--november-16-2026) retain the official mappings, actual acquisitions, hashes, cache handoff, probe commands and independent byte-span audit. The verified parents total 35,031,767 bytes and the target week contains 261/243/265 raw reports for KOKC/USW00013967, KICT/USW00003928 and KOMA/USW00014942. They share a 329-column header using `STATION`.

These 769 reports represent 504 raw station-hour slots before QC, alongside 168 expected authority hours. They are not usable-weather certification, annual coverage, historical release/vintage proof or a recreation of the missing October archive. B1 adds the nullable integer-tenths numeric field and exact source agreement. B2 now provides the authentic source package and station candidate importer. No QC/ranking/proxy, analytical result or Django page is implemented by these tasks.

Governing approved policies: [0008 weather](../pr-phase0-design/0008-noaa-weather-proxies.md), [0017 packaging](../pr-phase0-design/0017-data-evidence-packaging.md), [0022 acquisition identity](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md), [0023 transformations](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), [0029 weather candidates](../pr-phase1-weather-schema/0029-weather-report-schema.md). [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md) supplies the lifecycle that ADR-0033 proposes adopting, without changing the accepted EIA code.

[Decision index](../README.md) | [Roadmap](../../IMPLEMENTATION_PLAN.md) | [AI activity log](../../../../AI_LOG.md)
