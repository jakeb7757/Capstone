# ADR-0026: Preserve EIA slice bytes and parent record identity

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "All approved, go ahead and get started", approving both ADRs and the concrete implementation plan. Historical proposal wording below is preserved; this metadata governs.

Documentation drafting is authorized. This decision and its implementation await explicit approval.

## Context

Approved [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) selects official bulk/workbook construction; [ADR-0016](../pr-phase0-design/0016-first-vertical-slice.md) specifies the SWPP week; [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md) permits named development inputs while requiring a complete final study snapshot. [ADRs 0022/0023](../pr-phase1-task-b-provenance/README.md) require true content/acquisition identities, raw record evidence and a parser-declared locator/configuration contract. The existing registration helper does not define a CSV parser or extract format.

A read-only probe of the saved official July–December BALANCE CSV verified SHA-256 `1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1`, 48,256,021 bytes, 65 columns and 267,218 data records. The SWPP target week has 168 distinct rows, with no blank D/DF cells or duplicate target keys in this saved selection. Header + selected raw spans total 39,621 bytes; in-memory gzip measured 7,962 bytes, excluding sidecars. No file/package/import was written or run.

The anchor is logical parent record 216567 (header=1), UTC ending `07/07/2025 1:00:00 AM`, canonical start 2025-07-07T00:00Z, D=`43926`, DF=`46798`. Logical record and physical line coincide in this parent because the probe found no multiline records. That does not justify a universal line/Pandas-index identity.

## Decision

Propose a named development package containing original selected CSV byte spans in `balance.csv.gz`, a transformation/locator sidecar `records.json`, separate acquisition evidence `retrieval.json` and an attributed README. Preserve the original header and every SWPP row in UTC starts [2025-07-07T00:00Z, 2025-07-14T00:00Z), regardless of numeric validity/duplicate key. Keep all original fields. Never use adjusted/imputed fields as substitutes for reported D/DF.

Use a strict standard-library CSV reader over UTF-8 LF/CRLF physical lines, with an optional initial BOM. Capture each logical record's original byte span. Header is logical record 1; subsequent records increment once each, including quoted multiline records. Reject blank/malformed records, duplicate/empty header names, width/encoding errors and missing required columns. Required columns are reporter, UTC hour-ending label, reported D and published DF; preserve others unmodified. A malformed SWPP timestamp is structural failure, not a silently omitted row.

Decode the observed English AM/PM 12-hour UTC ending format explicitly, independent of ambient locale. Require a valid whole hour, attach UTC and subtract exactly one hour under [ADR-0007](../pr-phase0-design/0007-time-conventions.md). Preserve source date/local/hour/ending labels as strings. Local time is never a deduplication key or forecast issue instant.

Each imported row uses locator `eia930-balance-csv-v1:parent-record:<ordinal>`. SourceRecord.raw_payload contains all original parsed named fields as strings; original_locator has string-valued namespace, parent hash, parent logical ordinal, physical start/end line numbers and extract logical ordinal. Sidecar mappings retain strictly increasing parent ordinals and continuous extract ordinals; duplicates of a target key remain separate source candidates.

`records.json` uses schema `gridforecast-eia-balance-records-v1`, fixed authority/start/end-exclusive scope, parent hash/size, compressed/uncompressed extract hashes/sizes, decoded header, CSV/time/locator/extraction contract versions and ordered mapping records. It excludes URLs/retrieval times/local paths/wall-clock generation fields. ImportRun configuration includes its exact SHA-256, scope/parent hash and material contract identifiers using the existing configuration_identity helper. Parser name is `eia930-balance-slice`, version `1`.

`retrieval.json` uses schema `gridforecast-eia-retrieval-v1`. It retains the real parent URL, saved aware retrieval time, parent hash/size, product/time convention, saved metadata-file hash, HTTP status and whitelisted public headers. These are acquisition inputs, not scientific transformation sidecars. Their hash is stored in retrieval evidence, excluded from logical import identity under ADR-0023. Another genuine acquisition of identical bytes can add a SourceRetrieval without duplicating a logical import. Compare contradictory retained evidence rather than overwriting it.

Create separate SourceArtifacts for the original parent and exact stored gzip bytes. Only the parent receives the actual official SourceRetrieval. The extract is a local derivation linked through manifest/configuration and original locators; never claim the official URL returned those gzip bytes. Parent storage_path may be empty; keep external absolute paths out of persisted provenance/configuration. Safe relative extract paths are locations, not identity.

Construction is an explicit offline command accepting a parent path, saved retrieval metadata, expected parent hash and output directory. Verify the same parent stream used for extraction before publishing output. Use gzip level 6/mtime=0/empty filename and stable sidecar serialization; retain actual compressed/uncompressed hashes. Do not assume identical deflate streams across different zlib versions. Refuse conflicting named outputs, preserve originals and permit only identical reuse/completion of matching outputs. No downloading, automatic new vintage, parent commit, overwrite or destructive cleanup.

The default import reads the committed, explicitly labeled development package, without external cache/API access. It validates package/manifest/acquisition agreement and rejects out-of-scope content. It does not independently reprove the unavailable parent's contents: that relation is verified by construction and retained review evidence. This does not implement final full-study distribution or official-source downloading/rebuild support, which remain required later.

## Alternatives Considered

| Alternative | Reason rejected |
|---|---|
| Commit the national CSV or require the external audit directory | Excess irrelevant data or a machine-specific runtime dependency |
| Rewrite only D/DF into a normalized CSV | Loses original row bytes/extra fields and weakens source-to-record traceability |
| Count physical lines/Pandas indexes as every source identity | Can misidentify quoted multiline records or skipped records |
| Put acquisition fields in the hashed transformation sidecar | Makes new URL/retrieval evidence manufacture new logical imports, contradicting ADR-0023 |
| Give the derived gzip an official retrieval event | Misrepresents which bytes the source URL actually delivered |
| Add API/workbook/full-year adapters immediately | More source contracts than this bounded task needs; retain existing strategy for later expansion |

## Rationale

A tiny authentic byte-preserving package enables an offline clean-clone development import while retaining parent-row evidence. Separating record-map semantics from acquisition metadata preserves both scientific idempotency and all actual retrieval events. Explicit ordinal/time conventions make the audit anchor testable without silently generalizing its line-number coincidence.

## Consequences

The importer is deliberately limited to the declared SWPP D/DF week. It supports neither full-year completeness nor historical issue/vintage authentication. Manifest consistency, original-source validity and numeric/physical quality are distinct. The builder needs a hash-matching parent, but ordinary slice import does not. Changing source/parser/map semantics creates distinct evidence; new acquisition metadata alone does not. A future exact rebuild can fail when upstream bytes or compression encoding change; do not silently replace the frozen package.

## Verification

Planned tests cover byte-span preservation; header/ordinal/physical-line mappings; BOM, LF/CRLF, quotes and multiline fields; UTC ending conversion at midnight/year/DST boundaries; preserved duplicates and missing cells; invalid structure/time/encoding; compressed/uncompressed hash mismatch; acquisition-versus-transform identity; contradictory provenance; output overwrite refusal; and the authentic anchor. Inspect package size, metadata/terms and raw-to-parent mappings before staging data. No new tests or source artifacts exist yet.

Future command: `python manage.py test gridforecast.tests.test_eia_import --verbosity 2` from prototype/.

[Concrete EIA import plan](../../PHASE1_EIA_IMPORT_PLAN.md) · [Execution proposal](0027-eia-import-execution.md) · [AI activity log](../../../../AI_LOG.md)
