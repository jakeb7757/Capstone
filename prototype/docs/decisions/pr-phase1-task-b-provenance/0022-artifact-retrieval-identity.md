# ADR-0022: Separate source bytes from retrieval evidence

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "ADRs and plan approved." This includes SourceRetrieval and the concrete Task B implementation scope. The pre-approval text below remains as decision history; this header governs current status.

Documentation drafting is authorized. This decision and its implementation are not approved.

## Context

Approved ADRs [0005](../pr-phase0-design/0005-relational-record-families.md), [0006](../pr-phase0-design/0006-revisions-idempotency.md) and [0017](../pr-phase0-design/0017-data-evidence-packaging.md) require source lineage, immutable evidence and idempotent processing of identical bytes. The [Task A plan](../../PHASE1_ELECTRICITY_SCHEMA_PLAN.md) explicitly leaves physical artifact/retrieval identity open for Task B.

A single row keyed by URL loses changed vintages at that URL. A single row keyed by a file hash cannot also store every URL and retrieval time in scalar fields. Re-downloading identical bytes must retain retrieval evidence without creating new observation candidates merely because the download happened again.

## Decision

Propose two related models in the existing Django app:

- **SourceArtifact** represents exact file content, uniquely identified by lowercase SHA-256 of the stored file bytes. Record byte size and an optional repository-relative storage path. URL and retrieval time are not content identity.
- **SourceRetrieval** records evidence that those bytes were retrieved from a source URL at an aware timestamp. Link to SourceArtifact with PROTECT; preserve product, original timestamp convention and a JSON evidence object. Enforce uniqueness of artifact + source URL + retrieval timestamp. A new actual retrieval has its own timestamp; importing the same saved retrieval evidence again reuses its identity.

This explicitly adds **SourceRetrieval** to the three provenance models named in the broad Phase 0 design. It refines their physical representation without changing the approved record families or revision policy. Approval must include this fourth Task B model.

Hash the literal file/container bytes, including compression when present. A compressed extract and its upstream parent are different artifacts. Do not call a workbook extract original workbook bytes. Preserve parent hashes/URLs, extraction version/configuration and locator-manifest references in evidence for derived artifacts when packaging is implemented under ADR-0017. Task B supplies storage for that evidence; it does not define or certify the final extraction manifest.

SourceArtifact may describe a parent whose bytes are not distributed locally: an empty storage path means no local payload is declared. A nonempty path is portable and repository-relative, with no absolute path, backslash or `..` component. The path is a location hint, not part of identity or permission to open it. Later file readers must separately resolve paths within their approved data root, verify size/hash and handle symlinks safely before reading. Task B performs no file reads through these paths.

Evidence and content identity are append-only through the supported workflow. Model validation rejects edits to persisted artifact hash/size and retrieval evidence; a storage-path relocation may retain the same content identity. Existing evidence must be compared on reuse: contradictory size or metadata is an error, never an update or silent merge. Later import/packaging services must enforce this comparison before writing.

Use ordinary Django validation, explicit database uniqueness and PROTECT relationships. Do not add triggers, a custom ORM manager or save overrides. **Application validation is not a database immutability guarantee:** direct save/update/bulk/SQL paths can bypass it. Task B tests and documentation must show that boundary; future ingestion must validate and compare existing evidence explicitly.

## Alternatives Considered

| Alternative | Reason rejected |
|---|---|
| One SourceArtifact per retrieval, with duplicate bytes | Preserves URLs but makes content idempotency depend on following or comparing duplicate artifact rows everywhere |
| One artifact per hash with one URL/time | Loses other retrieval evidence or overwrites the original attribution |
| Retrieval history only inside artifact JSON | Avoids a fourth table but requires editing shared evidence and gives retrievals no independently protected relational identity |
| SourceArtifact plus SourceRetrieval | Recommended: one content identity, independently preserved retrieval events, ordinary foreign keys |

## Rationale

This makes the two different questions explicit: which bytes were processed, and how were they obtained? The extra table is small and can be explained with a repeated download. It prevents download timing from changing the import identity proposed in [ADR-0023](0023-import-transformation-identity.md).

## Consequences

Identical bytes from two URLs share an artifact and retain two retrievals. Changed bytes at an unchanged URL create another artifact. A source URL plus retrieval time is evidence about acquisition, not the publication time of a forecast or observation.

Hash collisions are not resolved automatically; inconsistent metadata must stop processing. Hashes establish byte identity, not authenticity, source accuracy or historical availability. Re-encoding/recompressing a file can change its identity even when its decoded records look the same. Full-study package and upstream-parent verification remain separate work.

## Verification

Under the separately approved [Task B plan](../../PHASE1_PROVENANCE_PLAN.md), use synthetic fixtures to verify one artifact/two retrievals, repeated-manifest uniqueness, changed-byte identity, retained metadata, aware timestamps, safe lexical paths, negative-size rejection, protected relationships and validation-level immutability. Show what direct writes can bypass.

Planned from prototype/: `python manage.py test gridforecast.tests.test_provenance --verbosity 2`. No models, migrations, tests or real-source verification have been implemented or run for this proposal.

[Task B review boundary](README.md) · [AI activity log](../../../../AI_LOG.md)
