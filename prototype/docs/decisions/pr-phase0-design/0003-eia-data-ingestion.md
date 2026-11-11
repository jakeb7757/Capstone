# ADR-0003: Use official bulk EIA files with bounded workbook supplements

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

The developer's review status is preserved. This revision answers the Response below and awaits any further explicit approval; drafting an answer does not satisfy the condition automatically. No application implementation is authorized by this edit.

## Context

The developer reports authenticated EIA API verification and feasibility. This supersedes treating lack of API feasibility as a reason to choose CSV. The supplied capstonePrelim location contains the October 27 bulk audit, whose saved run did not authenticate EIA, and an unrelated traffic/AFDC prototype. This session found no newer authenticated EIA run evidence there and made no authenticated requests. Developer-reported feasibility and independently inspected run evidence are distinct.

The decision concerns the source used to construct a frozen 2025 study snapshot. Under revised ADR-0017, clean-clone startup reads committed full-study extracts; neither API nor bulk retrieval is a startup prerequisite.

## Decision

Retain official EIA-930 BALANCE/INTERCHANGE six-month CSVs plus official BA workbook supplementation as the proposed snapshot-construction path. Preserve original reported fields and candidate records, including missing values, signed flows, fuel categories, reporter perspective, row locators, and raw provenance. Use workbooks for December 2024 warm-up and UTC-boundary records; preserve conflicts instead of overwriting CSV candidates.

Treat the verified API as a viable alternative, particularly for selective retrieval or later refresh. Do not implement a second ingestion adapter now or repeat the historical audit's unverified-API finding as a claim about current API feasibility. This conditional decision still requires the developer's review of the rationale below.

## Alternatives Considered

| Source approach | Clean-clone/rebuild benefit | Cost |
|---|---|---|
| Existing bulk parsing plus a committed full-study snapshot | Reviewer needs no API credential; source files are hashable and the cached audit already provides keys, lineage, and boundary examples | Rebuilding from original national files downloads substantial irrelevant data and parses workbooks |
| Authenticated API plus a committed full-study snapshot | Equally simple offline reviewer startup; server-side authority/date/series filtering can reduce rebuild transfer | Rebuilder needs a local key and a tested route/facet/query/ordering/pagination contract; fresh responses can revise history |
| API retrieval at every reviewer startup | Small repository and fresh source values | Credentials/network/source availability become startup dependencies and revisited values can differ from the presentation |
| Entire raw bulk files committed directly | Offline original bytes | Excess size; SWPP.xlsx exceeds regular GitHub's individual-file limit (see ADR-0017) |

EIA's [official API documentation](https://www.eia.gov/opendata/documentation.php) requires an API key and limits JSON returns to 5,000 rows, using offset/length pagination. These are setup and retrieval obligations, not evidence the API is infeasible.

## Rationale

CSV does **not inherently beat a verified API**. With the same frozen committed cache, either gives the same clean-clone experience. The narrower reason to retain bulk here is continuity with the existing tested parsing/lineage rules, workbook boundary supplements, and saved coverage evidence; adding another source adapter would need response-semantic and count comparisons. The proposed committed full-study extracts remove bulk transfer from the reviewer's ordinary startup.

If the developer prefers API construction after reviewing its existing verification evidence, amend this conditional ADR before implementation. Do not claim bulk is faster or that the API loses records without measured evidence. API availability alone does not resolve historical issue/vintage limitations.

## Consequences

No key is needed for the proposed default application path. Optional API rebuild credentials remain local, never in logs or manifests. Parent source and extracted-artifact hashes bind a specific retrieved vintage; new CSVs and new API responses can both change. A later source refresh must create a new recorded vintage, not silently replace the graded snapshot.

## Verification

Future: compare source identities, series coverage, original timestamp semantics, selected UTC intervals, units, duplicate/revision behavior, and boundary supplements for any adopted API adapter. Verify total-responsive counts and complete, deterministically ordered pagination against its own recorded query contract. For the retained bulk adapter run `python manage.py test gridforecast.tests.test_eia_import`. Verify the 43,926 MW anchor and idempotency. No authenticated API call or numerical source comparison was executed in this session.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md).

## Response

Authenticated API is verified and feasible for the project. Explain why CSV beats API for a clean-clone project.
