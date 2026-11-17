# ADR-0033: Import each declared NOAA station slice atomically

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-17 - Developer explicitly stated "All are approved, get started on implementation" after the revised ADRs and B1 plan were presented. This approves ADRs 0031-0033 and starts B1; B2 follows its documented post-B1 review boundary. Earlier proposal wording below is retained as history; this header governs.

Revised 2026-11-17 to reference the existing lifecycle and isolate NOAA-specific decisions. Documentation revision is authorized; technical acceptance and implementation remain pending.

## Context

[ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md) defines logical transformation identity. [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md) defines the EIA import lifecycle, including durable status, atomic loading, failure evidence, verified reuse and refusal of incomplete runs. It does not already authorize a NOAA executor.

The NOAA package has three station extracts and mapping evidence. Its remaining decisions are the run boundary, station-specific configuration, partial-package behavior and weather-only candidate outputs.

## Decision

1. **One run per station extract.** Use extract SourceArtifact + parser `noaa-ghcnh-station-slice` version `1` + ADR-0023's configuration digest. Include that station's records-manifest hash, scope/identifiers, parent and mapping identities, and source/locator/time/numeric contract versions. Exclude paths, acquisition URLs/times, invocation times and the global package-index hash. Unrelated station or acquisition changes must not duplicate unchanged candidates.
2. **Explicitly adopt ADR-0027's lifecycle for each NOAA station.** Prevalidate the entire package before writes; retain durable provenance/pending status, atomically load and mark success, and record catchable failures after rollback. Reuse succeeded runs only after exact evidence/membership/summary comparison; refuse pending/failed identities and corruption without repair or implicit retry. Preserve original summaries, IDs/timestamps and later review history. This reference adopts behavior, not EIA-specific candidate/issue models or a generic executor refactor. Refuse an outer enclosing transaction that could erase durable failure evidence.
3. **Allow visible partial package completion.** Process KOKC, KICT, KOMA serially. If KOKC succeeds and KICT fails, keep KOKC, retain KICT failure/pending evidence, and do not load KOMA. Exit nonzero and report incomplete. The package completes only when all three runs succeed or verify successful reuse. Recovery remains a separate reviewed workflow.
4. **Retain weather candidates only.** Validate/reuse WeatherStation, retain each original SourceRecord and register one WeatherObservation per row through explicit validation using ADR-0032. Preserve duplicates, conflicts and NULL numeric candidates. Freeze run-local numeric diagnostics, gaps and duplicate/conflict counts. Create no electricity rows/issues/decisions, station-hour selections, mappings or proxies. Later weather review owns cross-run conflict resolution.
5. **Separate real retrieval from derivation.** Register actual parent PSV/HOMR response acquisitions under ADR-0022; derived gzip files are artifacts without fabricated official retrieval events. Use actual completion UTC for retrieved_at and preserve request/start evidence. A genuine new acquisition of identical bytes may add retrieval evidence without a new logical import.

## Alternatives Considered

- One aggregate package run: supports whole-package atomicity but couples unchanged stations to unrelated inputs and needs aggregate-artifact identity.
- Three runs inside one outer load transaction: complicates durable failure and reuse boundaries.
- Automatic retry/repair or status-only reuse: bypasses the adopted evidence-preservation lifecycle.
- A generic EIA/NOAA executor: unnecessary refactoring of the accepted electricity path for this bounded task.

## Rationale

Station-local identity fits the current provenance model and isolates unchanged inputs. Reusing ADR-0027's established lifecycle avoids another independent transaction/recovery design while keeping NOAA-specific outputs explicit.

## Consequences

A successful station is not a complete package or usable authority-weather proxy. A transient failure may block that identity until recovery is separately reviewed; process loss can leave pending. Execution is serialized/local, with no concurrency or universal crash-recovery claim. Source registration does not establish QC eligibility or historical availability.

## Verification

Verify three-station import/reuse; acquisition-only and station-local changes; complete evidence/summary comparisons; failed/pending refusal; station rollback and durable failure evidence; outer-transaction rejection; and explicit first-station-success/second-station-failure behavior. Authentic acceptance requires 769 source-linked candidates across three succeeded runs, no automatic selections and unchanged electricity history.

The [NOAA implementation plan](../../PHASE1_NOAA_IMPORT_PLAN.md#station-import-implementation-contract) specifies execution details and [B2 files/commands](../../PHASE1_NOAA_IMPORT_PLAN.md#increment-b2--build-and-import-the-authentic-development-package). No executor code or application tests were created by this revision.

[Source proposal](0031-noaa-psv-source-contract.md) | [Numeric proposal](0032-temperature-storage.md) | [Task index](README.md)
