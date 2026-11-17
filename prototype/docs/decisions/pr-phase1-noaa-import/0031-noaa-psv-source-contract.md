# ADR-0031: Preserve NOAA PSV fields and station-parent row identity

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-17 - Developer explicitly stated "All are approved, get started on implementation" after the revised ADRs and B1 plan were presented. This approves ADRs 0031-0033 and starts B1; B2 follows its documented post-B1 review boundary. Earlier proposal wording below is retained as history; this header governs.

Revised 2026-11-17 to separate substantive source policies from routine corrections and implementation planning. Documentation revision is authorized; technical acceptance and application implementation remain pending.

## Context

[ADR-0030's completed preflight](0030-fresh-noaa-source-acquisition.md#w2a-acquisition-and-inspection-results--november-16-2026) verified three new GHCNh v1.1 station-year parents with the same 329-column header and 769 raw reports in the SWPP development week. [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md) already requires compressed raw extracts, source hashes and parent-row lineage. [ADRs 0022/0023](../pr-phase1-task-b-provenance/README.md) already separate retrieval events from content/transformation identity.

The remaining substantive choices are the accepted source profile, exact row identity and station-scoped package evidence. The observed `Station_ID` -> `STATION` mismatch is a source-mapping correction under AGENTS.md, not by itself a new architectural decision. Record that correction transparently during B1 without changing raw evidence or silently rewriting [approved ADR-0029](../pr-phase1-weather-schema/0029-weather-report-schema.md).

## Decision

Propose the following additions to the existing policies:

1. **Fixed source profile.** Support the inspected ordered 329-name GHCNh v1.1 PSV header for KOKC/USW00013967, KICT/USW00003928 and KOMA/USW00014942, scoped to UTC observation points `[2025-07-07T00:00Z, 2025-07-14T00:00Z)`. Changed columns/order require reviewed contract versioning. Validate every parent record structurally before extraction. Preserve the original header and all in-window row bytes, including flagged, missing, duplicate and conflicting evidence; apply no QC, numeric or hourly-selection filter.
2. **UTC and source-row identity.** Require `STATION`, original `DATE`, component date/time fields and temperature attributes. Require DATE and components to agree as UTC points with zero seconds; reject unsupported timestamps rather than truncate them. Count the header as logical record 1, retain multiline physical spans, and use locator `ghcnh-psv-v1:<GHCNH-ID>:2025:parent-record:<ordinal>`. Original parsed fields remain strings. Observation points receive no EIA hour-ending shift.
3. **Station-scoped evidence.** Package each station's raw compressed extract, scientific/locator manifest, acquisition sidecar and complete original HOMR mapping response. Keep the package membership/hash index separate. Exactly one HOMR station record must explicitly establish each ICAO/GHCNh pair. Scientific manifests contain material hashes/mapping/scope; acquisition sidecars retain actual public URLs/times/status/headers separately. The detailed fifteen-file layout is in the implementation plan.
4. **Verified offline construction.** Build from saved official originals against explicitly reviewed expected hashes. A changed/unavailable original stops exact reconstruction. Validate versioned schemas, membership, sizes and compressed/decoded hashes; refuse conflicting output overwrites. Ordinary import uses the committed development package without a cache, network or key. Parent-to-extract byte fidelity is audited at construction; manifests alone do not authenticate unavailable parents.

The routine `STATION` correction remains in the B1 plan. This proposal no longer claims to supersede ADR-0029 solely for correcting a source-column name. No approved ADR or application validator changes in this documentation task.

## Alternatives Considered

- Accept any header containing required fields: more flexible, but admits unreviewed variants before the first authentic import.
- One normalized/hourly CSV: simpler to consume, but loses raw report multiplicity and original evidence.
- Full station-year parents in Git or an external-cache runtime dependency: unnecessary for the bounded offline development slice.
- One scientific manifest shared by every station run: couples unchanged station transformations to unrelated station/acquisition changes.

## Rationale

A fixed initial profile and station-parent locators make the authentic source-to-candidate path inspectable. Station-scoped evidence supports independent import identity while retaining the already approved frozen-snapshot approach.

## Consequences

Strict header acceptance requires review when the source profile changes. Package validation and byte-preserving checkout rules add bounded work. This week does not establish annual coverage, usable weather, historical publication times or exact reproduction of the missing October archive. Numeric storage and station transactions remain separate proposals in ADRs 0032/0033.

## Verification

Verify original header/row bytes and parent locators, BOM/LF/CRLF and multiline parsing, timestamp agreement, structural rejection, complete evidence retention, unambiguous mapping, package integrity and no-overwrite behavior. The authentic package must retain 261/243/265 rows and trace KOKC parent record 7026 at 00:52Z with raw `27.8`; this is not an hourly selection.

Exact contracts, file lists, acceptance checks and future commands are in the [NOAA implementation plan](../../PHASE1_NOAA_IMPORT_PLAN.md). No package, application code or new test is produced by this revision.

[Numeric proposal](0032-temperature-storage.md) | [Execution proposal](0033-noaa-import-execution.md) | [Task index](README.md)
