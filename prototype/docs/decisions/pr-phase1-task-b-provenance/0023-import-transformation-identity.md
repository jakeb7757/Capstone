# ADR-0023: Identify logical imports by content and transformation

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "ADRs and plan approved." The pre-approval text below remains as decision history; this header governs current status.

Documentation drafting is authorized. This decision and its implementation are not approved.

## Context

Approved [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) requires identical bytes with the same transformation to be idempotent. [ADR-0022](0022-artifact-retrieval-identity.md) proposes a stable content identity independent of retrieval events. Task B must define what counts as the same transformation and how retained raw records are identified before a migration is implemented.

The same file may be processed with a corrected parser, another extraction boundary, another timestamp interpretation or a different locator mapping. Those changes must not silently reuse earlier results. A run's wall-clock execution time and a machine-specific file path do not change its scientific inputs.

## Decision

Propose **ImportRun as one logical transformation**, uniquely keyed by SourceArtifact + parser name + parser version + configuration SHA-256. It is not a table of every command invocation. Reusing a successful logical import must reuse its record identities. Retrieval URL/time, local storage path and execution timestamps are excluded from the key.

Persist the complete configuration JSON beside its digest. Configuration is an explicit, versioned contract: later parsers must include every behavior-changing input, including extraction bounds, source product/time interpretation, locator convention and hashes of any sidecars or other inputs they consume. A helper cannot discover omitted inputs. When a parser's behavior changes, its version must change; recording a version does not prove that code is unchanged. Final preparation/code/environment fingerprints remain governed by ADR-0017/0021 and are not implemented here.

Use one small standard-library identity helper with a documented `gridforecast-config-v1` domain:

1. Require a top-level object with string keys. Recursively allow objects, arrays, strings, booleans, null and integers. Reject floating-point values, non-string keys and unsupported objects; represent fractional settings as documented decimal strings. Do not coerce values or normalize Unicode.
2. Serialize with Python JSON using sorted object keys, compact separators, ASCII escaping and no non-finite values. Object key order is immaterial; array order and value types remain material.
3. Hash ASCII bytes of `gridforecast-config-v1\n` followed by that canonical JSON using SHA-256. Preserve lowercase hexadecimal output. A future canonicalization change requires a new identity contract rather than reinterpreting existing hashes.

At reuse, compare the stored configuration as well as the digest and parser identifiers. A contradictory payload is an error; never treat a digest match as permission to overwrite it. ImportRun model validation verifies the supplied digest against its configuration and prevents changes to persisted identity fields.

Propose **SourceRecord** linked to ImportRun with PROTECT, unique on import run + locator. Its locator is a required, deterministic string in a parser-declared namespace, not a naive local timestamp or normalized authority-hour key. A record contains its raw payload and original-source locator evidence. Preserve original labels and values as strings/null within JSON objects/arrays; normalized MW/datetime values belong to later observation models. Reject numeric/boolean payload leaves so JSON conversion cannot silently replace original number text. Original byte fidelity still depends on the hash-verified artifact and extraction evidence, not JSON alone.

The next EIA/NOAA parser task must define and test its exact row/report/cell locator convention, including header/record counting and multiline CSV handling, before importing real records. This ADR does not claim that the saved audit's locator 216567 has already been mapped to a new parser convention. A row can later produce separate demand/forecast candidates referencing the same SourceRecord; Task B does not select revisions or prescribe observation numeric storage.

Store status, timestamps, record count and validation summary on ImportRun as execution bookkeeping outside the identity. This task implements no executor, automatic retry, incomplete-run recovery or success-reuse command. Those service behaviors require their own concrete approved ingestion plan, including how failed/partial state is handled without losing evidence. SourceRecord evidence is immutable through model validation and the supported workflow; database unique/foreign keys do not enforce arbitrary update immutability.

## Alternatives Considered

| Alternative | Reason rejected |
|---|---|
| Key imports by retrieval ID or start time | Repeated downloads/invocations manufacture new record identities for the same bytes and transformation |
| Key imports by artifact alone | Silently conflates parser/configuration changes |
| Store only a configuration hash | Prevents a reviewer from reconstructing or comparing the configuration |
| Use arbitrary JSON serialization or Python hash() | Formatting/insertion order or process-dependent hashing can change identity without a meaningful input change |
| Add a transformation registry and execution-attempt/link tables now | More schema/workflow than this bounded provenance task needs; revisit explicitly if ingestion requires attempt histories |

## Rationale

The key implements the approved idempotency requirement while keeping changed transformations visible. A narrow canonical JSON contract avoids numeric-representation ambiguity and additional dependencies. Relational run/locator uniqueness is easy to inspect independently from future selected-observation keys.

## Consequences

Different parser versions/configurations may retain separate SourceRecords for identical input bytes. They are provenance records, not additional authority-hours or automatically eligible observations. Changing a display-only setting need not create another import; it should not be included in the import configuration. Conversely, every consumed sidecar/configuration input must be included.

The developer must review parser version changes and configuration completeness. No automatic source refresh, conflict resolution, retry policy or historical release-vintage evidence follows from this identity scheme. Ordinary Django full_clean validation remains bypassable by direct writes; future import services must use the documented boundary explicitly.

## Verification

Planned synthetic checks cover a fixed canonicalization/digest vector; reordered keys; material array/type differences; rejected float/non-finite/unsupported input; same-content/same-transformation uniqueness; distinct parser/configuration identities; full configuration retention; digest mismatch; protected relationships; locator uniqueness; raw-label/value preservation; immutable-evidence validation; and deliberate direct-write bypass boundaries.

From prototype/: `python manage.py test gridforecast.tests.test_import_identity gridforecast.tests.test_provenance --verbosity 2`. Full importer rerun/conflict/selected-revision tests remain later work. No implementation or application test execution is claimed here.

[Concrete Task B plan](../../PHASE1_PROVENANCE_PLAN.md) · [AI activity log](../../../../AI_LOG.md)
