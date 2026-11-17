# ADR-0030: Acquire a new NOAA snapshot when saved parents are unavailable

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-16 — The developer explicitly stated "ADR approved" after receiving ADR-0030 and its W2A plan. This authorizes only the five-path documentation scope and bounded external acquisition/preflight described below. Historical proposal wording is preserved; this header governs. W2 importer/numeric/package decisions and W3 remain separate.

The student requested W2 after merging W1 and confirmed that the saved NOAA files are not on this machine. This authorizes planning, not acceptance of this new source-vintage choice. This record proposes the first W2 task: source acquisition and inspection. No station-year data has been retrieved, source cache created or importer implemented.

## Context

W1 is merged through [PR #14](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/14), squash commit `578f5aa0efd8fd25d016f6cf5708804bc67292a4`. [ADR-0029](../pr-phase1-weather-schema/0029-weather-report-schema.md) provides source-linked report candidates and explicitly requires inspection of authentic station-year parents/acquisition evidence before finalizing W2's source, numeric and import contracts.

The earlier source cache was at a Windows path documented in [Phase 0](../../PHASE0_DESIGN.md). The student replied **"I don't have those files on this machine"** when asked for the parents, original retrieval metadata and station mapping/audit evidence. No matching frozen NOAA bundle is committed here. Current official responses cannot be labeled a recovery of that October archive.

Approved [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md) requires source hashes, actual acquisition evidence, frozen source extracts and official rebuild tools. It permits explicit source refreshes with new recorded identities; it does not permit silently treating a new vintage as the old one. [ADR-0022](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) separates content identity from retrieval events.

The first slice remains SWPP, observation UTC instants **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**, with KOKC/KICT/KOMA as fixed primaries under [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md). Source changes must not silently change those stations, QC rules, UTC semantics or final three-authority scope.

## Decision

Propose an explicitly **newly retrieved NOAA GHCNh source snapshot** for W2's bounded development package. Retrieve and preserve the three official 2025 station-year PSV parents after verifying their GHCNh identifiers against official station metadata. Record actual new acquisition evidence for every file. Do not reuse the October retrieval timestamp, claim old-parent hash agreement without the old hashes, or represent old audit counts as results for these bytes.

This refines source-vintage handling for the missing-cache case. It does not supersede ADR-0008's station/QC policy, revise the approved electricity source snapshot or authorize a new weather product/version. Keep the approved GHCNh v1.1 profile; if the currently served source/format conflicts with it, stop and propose a reviewed resolution before implementing a parser.

For the source-acquisition/preflight task only:

1. Inspect/save official GHCNh documentation and station metadata sufficient to verify the three airport aliases and their exact GHCNh IDs. Use NOAA/NCEI sources; if station-list evidence is ambiguous, permit up to three official station-history lookups. Preserve the evidence rows/pages and source/version references. Do not guess IDs from airport names, coordinates or a third-party lookup, and do not replace a station when its file is missing.
2. Retrieve only those three **2025 station-year PSV** files from the official NOAA/NCEI route established by its metadata/documentation. No national archive, period-of-record series, backups, 2024 warm-up, other authority or API/service substitution is included in this task. The full parents permit source structure and physical-row identity to be inspected; the later committed development extract will retain only its declared week.
3. Use a fresh external cache directory selected with Python's system temporary-directory mechanism and retain its actual path in the local handoff. Keep parents outside Git. Keep the acquisition script, metadata and probe output alongside them for reproducibility; do not delete this evidence automatically. Temporary storage is construction evidence, never a reviewer runtime dependency. Warn of any missing cache on a later session rather than inventing provenance.
4. Record requested URL and final public URL, aware UTC request/completion times, actual HTTP status, exact saved-byte SHA-256/size, returned product/version context and whitelisted public headers (Content-Type, Content-Length, ETag, Last-Modified). Unprovided headers remain absent/null; no invented server metadata. Hash the exact bytes saved. An HTTP header's time is neither retrieval time nor an observation/forecast publication instant. Do not log credentials, cookies, authorization headers or private paths in portable scientific manifests.
5. Use the existing pinned Requests library for an explicit acquisition/probe script, retaining the script in the external cache. Require HTTPS on NOAA/NCEI hosts, check redirects/final host and HTTP success, stream complete response bytes, and use finite connection/read timeouts. Write new files without overwriting earlier evidence. A network, status, content, encoding or interrupted-transfer failure is not a successful acquisition; preserve/report the failure separately and do not pass partial bytes into parsing. Reattempts, if needed, must be explicit and recorded rather than replace previous artifacts silently.
6. Bound the acquisition to three parents plus documentation/station metadata. Stop/report a station parent exceeding 100 MiB or combined stored inputs exceeding 256 MiB rather than expand downloads silently. These are construction limits, not reasons to crop source rows, reduce station scope or lower data-quality gates.
7. After acquisition, inspect the actual original header, encoding, delimiter, timestamp fields/convention, temperature units/precision/missing tokens, measurement/QC/report/source attributes, row endings and raw record spans. Compare full records with W1's required raw-field contract; do not silently rename source columns or alter approved models if they differ. Retain duplicate and conflicting report identities and all rejected/missing-temperature evidence in the proposed crop. Compute observed week counts only from these files, never from the 168/504 expected denominators.
8. Produce a source-evidence report and an in-memory size/count probe for a candidate raw-byte week extract. Rehash the parents after inspection. Do not build a committed package, populate SQLite, normalize numeric temperature, apply QC/hourly ranking or approve weather revisions in this task. The inspection report must distinguish structural findings and raw counts from analytical eligibility, coverage gates and scientific conclusions.

An older cached snapshot can still be proposed later if recovered, but it is a distinct source choice. Preserve both identities and the decision history; do not replace one silently. Later exact rebuilds must stop on a parent-hash mismatch and identify a changed vintage, as ADR-0017 already requires.

## Alternatives Considered

- **Wait for access to the original Windows cache:** best for directly retaining the prior vintage, but it is unavailable here and no transfer date is known. Remains a viable alternative if the student prefers it.
- **Retrieve official files now and label them as the October archive:** rejected because retrieval date, source revisions and byte identity would be unsupported.
- **Use an unofficial mirror, another weather product, a nearby airport or invented test temperatures:** rejected because it changes approved evidence or cannot supply authentic source lineage.
- **Retrieve all years/stations or rebuild the entire audit immediately:** rejected as unnecessary scope before the first three-station source contract is understood.
- **Implement a parser against synthetic examples and recover source details later:** rejected because exact headers, locators, precision, nulls and mapping are inputs to the decision, not details to guess after implementation.

## Rationale

Explicitly recording a new source vintage allows useful progress while preserving honest provenance. Authentic source inspection comes before numeric-storage and parser decisions, and the existing frozen EIA slice remains untouched. The student can evaluate the source report before approving any normalization, import or weather selection behavior.

## Consequences

The new NOAA snapshot may disagree with the earlier audit and cannot reproduce its hashes, counts or quality findings by assertion. The previously recorded full-study weather counts remain historical audit evidence. The new three-station development probe establishes neither annual quality nor three-authority findings. The final presentation/reviewer must still use the same explicitly frozen full-study snapshot later; this proposal does not make the development week the final dataset.

This task uses network access and external temporary storage. Source availability, redirects, version changes and incomplete metadata can prevent a successful preflight; report these limits instead of substituting data. A hash binds retrieved bytes, not source accuracy, historical release timing or BA-wide exposure. Retain source citation/disclaimers from official metadata under ADR-0017.

Approval of this ADR authorizes only the acquisition/preflight plan below. It does not approve an unseen source report, W2's package/parser/numeric/import ADRs, W3's revision review/mapping/proxies, ordinary-database writes, staging/commit/push, PR publication or deployment.

## Verification

Before any later W2 package/import implementation, the preflight must show:

- Official-source evidence for all three exact airport-to-GHCNh mappings, with no guesses/substitutions.
- Exactly the three declared station-year parent acquisitions, actual URLs/timestamps/status/hashes/sizes and product/format evidence; every parent rehash matches its saved metadata after inspection. Failed transfers are distinct from complete artifacts.
- An inspection report of actual source headers/UTC semantics/temperature representation and missing/QC/source codes, raw record/physical-line conventions and structurally invalid records. Explicitly state whether W1's current raw-field contract matches the bytes.
- Exact in-window raw-record counts and distinct station/time/report/source-key counts, retained duplicates/conflicts/missing-temperature counts, 504 expected station-hour slots and 168 authority-hour slots kept separate. No promised usable-weather count.
- An in-memory candidate-extract size/locator check that retains original row bytes and does not publish a dataset or import rows.
- No application/test/data/source-package changes, no SQLite writes, and only the explicitly approved documentation updates described below.

Retain the complete acquisition/probe script and its actual invocation so someone can rerun its checks on saved bytes. From prototype/, a reproducible individual parent rehash command after acquisition is:

```sh
.venv/bin/python -c "import hashlib,pathlib,sys; p=pathlib.Path(sys.argv[1]); print(hashlib.file_digest(p.open('rb'), 'sha256').hexdigest(), p.stat().st_size)" /actual/cache/parent.psv
```

Replace the example path with the quoted actual parent path. On Windows use `.venv/Scripts/python.exe`. This only verifies local bytes; a repeat network acquisition may yield another vintage. No download/probe/rehash result is claimed from this drafting step.

## Concrete W2A plan for approval

**Objective:** Acquire and inspect a newly attributed official NOAA three-station source snapshot, then present measured evidence needed to finalize the W2 implementation decisions.

**Branch/base:** `docs/phase1-noaa-import-plan`, created from clean main/origin-main `578f5aa` after independent PR #14 merge verification. No main edits, merge action or old branch deletion.

**Current drafting scope:** Only this Proposed ADR/embedded plan and root AI_LOG.md. No other repository file has changed. After explicit approval, the complete W2A repository scope would be these five documentation paths plus the external cache/artifacts described above:

| File | Intended approved W2A update |
|---|---|
| `prototype/docs/decisions/pr-phase1-noaa-import/0030-fresh-noaa-source-acquisition.md` | Record explicit approval and append actual acquisition/inspection evidence and limitations without rewriting the decision history. |
| `prototype/docs/decisions/pr-phase1-noaa-import/README.md` | New originating-task index linking 0030, governing ADRs and actual evidence status; no invented PR URL. |
| `prototype/docs/decisions/README.md` | Index ADR-0030 with its real review status and identify W1's verified merge. |
| `prototype/docs/IMPLEMENTATION_PLAN.md` | Link W2A, record actual source/preflight progress and preserve later W2/W3/analysis/page boundaries. |
| `AI_LOG.md` | Contemporaneous tools/model, explicit approval, actual commands/files/findings/failures and outstanding review. |

The exact external cache path and generated evidence filenames must be supplied in the handoff; do not commit the full station-year parents or local helper/cache files. The inline probe uses existing dependencies and creates no production module/management command. Final official-source rebuilding tools remain a later concrete implementation deliverable, not satisfied by a one-off inspection script.

**Acceptance:** The verification evidence above is complete or its unresolved conditions are clearly reported, and the original repository application/data/database remain unchanged. Run `git diff --check`, verify the approved documentation-only file scope and relative links, and show the saved acquisition script's actual output plus independently matching file digests. No application tests are required for source-inspection documentation; previously passing tests are historical rather than rerun evidence.

**Next decision after W2A:** Use measured source findings to draft separate Proposed ADRs for the PSV/raw-byte package and locator contract, exact numeric temperature representation/missing/unsupported-precision handling, and NOAA import transaction/idempotency/conflict reporting. Identify whether any weather-specific quality schema is needed in W2 or remains in W3; never force weather issues into electricity-only QualityIssue. Supply a new exact file/behavior/test plan before implementation. ADR-0027 is an EIA-specific precedent, not automatic approval of a generic NOAA executor. W3's explicit revision review and fixed-primary hourly proxies remain separate.

## Official references consulted during planning

NOAA's [GHCNh product page](https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly) links dataset access/documentation. Its [dataset metadata](https://www.ncei.noaa.gov/metadata/geoportal/rest/metadata/item/gov.noaa.ncdc:C01688/html) describes ongoing updates, station-year access, attribution and source limitations. The indexed [GHCNh documentation](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh_DOCUMENTATION.pdf) describes station/year PSV files under `hourly/access/by-year/<year>/psv/`. These references establish a research route, not the identities or contents of the three unavailable old parents.

Planning consulted official pages/indexed excerpts only. The direct documentation-PDF open failed on its served content type; a directory open was inaccessible and the legacy metadata-page open timed out, while the alternate official metadata page loaded. No full PDF/source-parent inspection or successful data acquisition is claimed. The proposed source preflight must verify the actual documentation/format before proceeding.

[W1 weather sequence](../pr-phase1-weather-schema/0029-weather-report-schema.md#phase-1-weather-sequence) · [Decision index](../README.md) · [Phase 1 roadmap](../../IMPLEMENTATION_PLAN.md) · [AI activity log](../../../../AI_LOG.md)

## Drafting verification — November 16, 2026

Documentation checks passed: exact two-file current scope, required ADR sections/Proposed status, unique sequential ADRs 0001–0030, 53 relative links across this record and the activity log, five-path future W2A documentation scope, whitespace/newlines, empty staging index and the verified merge base/branch. No source acquisition/probe, application implementation/test, database access, staging, commit or push occurred. The decision and W2A plan await explicit developer approval.

## W2A acquisition and inspection results — November 16, 2026

The approval above preceded acquisition. Completed the bounded source preflight on `docs/phase1-noaa-import-plan` without application, database or committed dataset changes. These are newly retrieved bytes, not an authenticated reconstruction of the October audit. W2A inspection is complete; W2 import implementation is still gated by new decisions, including the concrete header mismatch below.

### Verified station identities and parent acquisitions

The current station-list file did not supply an ICAO match. Used exactly three official HOMR lookups, requiring the same station record to contain both the requested ICAO and an explicit GHCNH identifier, then matched that identifier to its GHCNh station-list row. KICT also returned a radar record (`30001864`) without a GHCNH identifier; that record was not used. No nearest-airport/derived-WBAN guess or station substitution was made.

| ICAO | Explicit GHCNH ID | HOMR station ID | Parent bytes | Parent data records | Week raw records |
|---|---|---|---:|---:|---:|
| KOKC | USW00013967 | 10009317 | 11,813,454 | 13,196 | 261 |
| KICT | USW00003928 | 10004615 | 11,582,511 | 13,157 | 243 |
| KOMA | USW00014942 | 20013226 | 11,635,802 | 13,102 | 265 |
| Total | Three fixed primaries | | 35,031,767 | 39,455 | 769 |

Each parent returned HTTP 200, with no redirects or transport encoding change. Requested and final URLs were identical, under `https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/2025/psv/`, with filenames `GHCNh_<GHCNH-ID>_2025.psv`.

| Parent | Request start → completion (UTC, November 16) | SHA-256 |
|---|---|---|
| GHCNh_USW00013967_2025.psv | 21:29:26.770638 → 21:29:28.975797 | `f437ed584c11b5492f487696a48838d45335e3948ef76c64f293b8eed416ea3a` |
| GHCNh_USW00003928_2025.psv | 21:29:49.396575 → 21:29:56.023221 | `f9f96a8a8fb0416c3dd49ea5321e2a71f82d63f4aea2b5876811f80b7e1a1357` |
| GHCNh_USW00014942_2025.psv | 21:31:15.323069 → 21:31:16.453020 | `36411e0e0fbe01b503ab40133e94ad94c6520d48c2e995921a6a58203b95aef6` |

Preserved full aware timestamps, actual sizes, URLs, HTTP status, Content-Type/Content-Length/ETag/Last-Modified and exact saved hashes in per-file acquisition sidecars. Server Last-Modified dates are October 23, not retrieval times. Parent hashes/sizes were verified again after inspection.

There are eight complete official acquisitions: documentation PDF, station list, three HOMR responses and three PSV parents; source inputs total 39,093,213 bytes. A first documentation request failed on sandbox DNS before receiving source bytes; its failed-attempt sidecar is retained separately. The explicitly approved network retry succeeded. No partial response was treated as a source artifact and no source file was overwritten.

### Actual source contract and compatibility finding

The 18-page NOAA documentation identifies **Version 1.1.0, updated March 10, 2026**. Retained PDF SHA-256 is `df5694efdc2d498f006a343165bae65701d14809174b9bed660149bd4fe591b7`; the station-list hash is `ff451fafc8f251560029e9ed31ebf0f4d12a2ddd492516c0b166c3744cad182a`. Extracted text and visually inspected pages 1, 4, 6, 7, 12 and 15 using installed Swift/PDFKit because Poppler and Python PDF packages were unavailable. No package or project dependency was installed. The PDF's Celsius/UTC descriptions are source-format evidence, not QC eligibility or historical availability evidence.

All three parents have an identical **329-column** pipe-separated UTF-8 header, LF endings, no BOM and no multiline records in this snapshot. Every scanned record has the expected width and station ID. DATE agrees with its separate Year/Month/Day/Hour/Minute fields; those denote UTC observation points. No structural width/station/time disagreements were found in the three-parent scan. This does not establish universal parser behavior for later source files.

**W1 raw-field incompatibility:** the real first column is `STATION`; there is no `Station_ID` column. The current Approved ADR-0029/model/test contract requires `Station_ID`. All its other required weather fields exist. Consequently, the current validator cannot consume these original raw payloads unchanged. Neither source fields nor models/tests were renamed or aliased during this preflight. The passing W1 synthetic tests do not demonstrate authentic NOAA compatibility.

Before import, draft a new source-contract decision that explicitly addresses this mismatch while retaining the original `STATION` header/raw evidence. Preserve Approved ADR-0029 as history and identify exactly which raw-field requirement changes; do not rewrite its accepted body. Numeric storage and import lifecycle remain separate decisions. This is a concrete implementation gate under the approved preflight plan, not a reason to fabricate `Station_ID` or silently change data.

The source temperature text is already Celsius with one decimal place for every nonblank value in these three full parents. Observed blank-temperature counts are 14/7/5 for KOKC/KICT/KOMA (26 total); no other non-decimal temperature tokens occurred. The target week has no blank temperatures, and all 769 raw value strings have one decimal digit. No numeric temperature normalization/storage or second scaling was performed; these findings inform the forthcoming numeric ADR and do not predetermine handling of future unsupported tokens/precision.

### Week probe and distinct denominators

The fixed week contains 769 distinct station/time/report/source logical keys, with no duplicate-key groups, different-temperature/evidence/full-payload variants within a key, or blank temperature rows. All 504 expected station-hour slots have at least one raw report, **before QC/ranking/revision review**. The authority-hour denominator remains 168. No usable-hour/proxy count or annual/monthly quality-gate result was computed.

| Station | Raw FM12 / FM15 / FM16 rows | Raw QC-code distribution | Raw represented station-hours | Header + week bytes / in-memory gzip bytes |
|---|---|---|---:|---:|
| KOKC | 56 / 168 / 37 | `1`: 61; `5`: 200 | 168 | 259,084 / 23,128 |
| KICT | 56 / 168 / 19 | `1`: 57; `5`: 186 | 168 | 238,789 / 21,697 |
| KOMA | 56 / 168 / 41 | `1`: 56; `5`: 208; `7`: 1 | 168 | 266,454 / 24,748 |

All week temperature measurement codes are empty strings. Source codes are `223`/`343`; exact original temperature source-station IDs are preserved in the report. FM12 and the KOMA QC-7 row remain in the raw crop probe. Approved ADR-0008 governs later QC; this preflight neither filters those records nor claims a selected composite. Raw availability is not usable-weather coverage.

The three header-plus-raw-row extracts total **764,327 uncompressed bytes** and **69,573 bytes** when separately gzipped in memory at level 6 with zero timestamp/empty filename. No extract/archive/package was written. Sidecars/README/terms and portable package identity are not included in that size; compression-byte identity across zlib versions is not claimed.

An independent physical-line/ISO-DATE audit reproduced the CSV-reader probe's week counts, all parent row ordinals, each exact retained raw-byte span/hash, candidate extract hashes and raw QC distributions. Parent logical record 1 is the header; because these measured files have no multiline rows, logical record and physical line ordinals coincide **in this snapshot**. This observation is not an adopted universal locator/parser policy.

### Retained external artifacts and actual commands

Cache directory (construction evidence only):

```text
/var/folders/dj/mldpp_dn0jz5zc8vln1b17q40000gn/T/gridforecast-noaa-w2a-20261116-97hi716e
```

Retained `fetch_source.py`, `probe_sources.py`, `verify_probe.py`, `inspect_pdf.swift`; the documentation PDF/text/page images; station inventory; three `homr-K*.json` responses; `verified-station-identities.json`; the three original PSV parents and per-input `*.retrieval.json` sidecars; earlier probe version/report; and authoritative **preflight-report-v2.json**. Sources and these helper/cache artifacts remain outside Git. The original repository database and requirements file have unchanged byte hashes; no ORM/SQL access, migration or database write occurred.

Actual acquisitions used the existing `.venv/bin/python <cache>/fetch_source.py <official-url> <new-filename> <product-context>` with the concrete URLs/files recorded in the sidecars. The script streams Requests responses, checks official HTTPS redirects/status/content lengths/byte bounds, refuses overwrite, saves failed acquisition metadata separately and hashes saved bytes. Its hash is `5e52e3e7ee4a89e4a54a3d5a45808108fce0ffabeba6112a1240bddf5f1db6a4`.

Actual source probe from the repository root:

```sh
prototype/.venv/bin/python <cache>/probe_sources.py preflight-report-v2.json
prototype/.venv/bin/python <cache>/verify_probe.py
```

Replace `<cache>` with the actual quoted directory above; the first command refuses to overwrite an existing report, so supply a new report filename for a repeat. The independent verifier reads the retained v2 report. Probe script SHA-256 is `7eba18942290e942ff284a7abdc7e28fedd9c962725faf1c62c8404974e03066`; verifier is `439a7faa124c693d061263876d49ba978ba6d8929488d81866c4858513704aa8`. V2 report is 276,384 bytes, SHA-256 `762fa41905f46724d002a569790fc443ff2880368413bb4ced760b656c54b473`. These are local inspection artifacts, not an approved production parser, official byte manifest or final distribution tool.

Only the five approved repository documentation paths are part of this task. No application tests were rerun for source acquisition/documentation; W1's agent/student 177-test passes remain historical evidence. No real weather import, numeric normalization, QC selection, proxy, analysis, regression, HTTP/browser or full-study workflow is implemented. Staging, commit, push and PR publication remain unauthorized.
