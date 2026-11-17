# ADR-0034: Recover NOAA inputs through a bounded Windows acquisition

**Status:** Approved
**Date:** 2026-11-17
**Decision Owner:** Developer
**Proposed By:** Codex
**Supersedes:** ADR-0031's unavailable-original stop condition only for the explicit recovery below; its other source/package requirements remain governing.

**Approval recorded:** Developer explicitly stated "Go ahead with option 1" after the bounded six-response Windows recovery, expected-parent-hash check and actual new retrieval evidence were proposed. No second approval of that same recovery is required.

## Context

The Mac W2A cache is unavailable in this Windows session. Local October PSV parents match the approved November 16 hashes, but the complete HOMR responses and W2A acquisition sidecars are absent. Older sidecars do not capture separate request-start/completion times. ADR-0031 and the B2 plan prohibit silently replacing missing evidence. B1 implementation, practical exercise and full-diff review are complete.

## Decision

Acquire exactly three official 2025 GHCNh PSV parents and three official HOMR responses for KOKC/USW00013967, KICT/USW00003928 and KOMA/USW00014942 on Windows. Retain every complete original response and its actual requested/final public URL, UTC request/completion times, status, whitelisted public headers, byte size and SHA-256 in a new external cache. Preserve all older evidence; never invent November 16 retrieval events or missing timestamps.

Require each acquired PSV to match ADR-0030's approved hash before using it. A different hash stops construction for developer review; acquisition alone does not approve changed observations. Require each fresh complete HOMR response to establish exactly one matching ICAO/GHCNh station record. Record its new hash and acquisition time without claiming reproduction of the missing HOMR bytes. Changed/ambiguous station mappings stop for review.

Use the existing Requests dependency, official NOAA/NCEI HTTPS hosts, bounded redirects and timeouts, serialized requests and exclusive new output files. Retain failed attempts separately. Keep the existing 100 MiB per-parent and 256 MiB combined bounds. Add no service/dependency and perform no database or application work during acquisition.

After verifying the six new inputs, freeze their expected-source identities explicitly for the offline B2 builder. All ADR-0031 parser, byte-preservation, manifest and mapping rules and ADR-0033 import boundaries remain governing. Ordinary import still uses a complete offline package with no network or external-cache dependency. Preserve ADR-0030's historical evidence and ADR-0031's approved body.

## Alternatives Considered

- Wait for the Mac cache: exact original mapping evidence, but prevents current progress.
- Retrieve only HOMR and reuse older PSV metadata: saves transfer but requires changing the policy for unknown original request/completion times.
- Copy prior written summaries into replacement responses/sidecars: would fabricate original evidence and is rejected.
- Accept any newly served parent hash: would silently change the approved snapshot and is rejected.

## Rationale

A recorded new acquisition supplies complete inspectable evidence while the parent-hash gate preserves the approved weather observations. It follows ADR-0022's separation of byte identity and retrieval events.

## Consequences

This transfers about 35 MB plus mapping metadata and depends on official-source availability. HOMR response hashes may differ from the inaccessible snapshot. The recovery establishes newly acquired mapping evidence, not as-issued availability, historical geography, QC eligibility or a full-study result.

## Verification

Verify six complete saved responses and actual sidecars, rehash after inspection, compare all three approved PSV hashes, confirm the ordered header/UTC/week counts and explicit station mappings, and record the new expected-source identities. Reject failures, hash/mapping changes and incomplete evidence before construction. Source inspection does not replace B2 package/import tests or developer review of its generated code.

[NOAA implementation plan](../../PHASE1_NOAA_IMPORT_PLAN.md) | [Decision index](../README.md) | [AI log](../../../../AI_LOG.md)
