# Phase 1 NOAA import implementation plan

**Status:** ADRs 0031-0033 and B1 implementation approved 2026-11-17. B1 is implemented/verified; the developer practical and full-diff review are recorded. Approved ADR-0034 recovery acquired and verified all six source responses on Windows. B2 package/import implementation is complete; 225-test verification and ordinary import/reuse are complete; B2 practical modification/passing rerun and full-diff inspection are recorded; staged inspection and explicit commit/push authorization are confirmed; the branch is published in [Draft PR #15](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/15), awaiting developer merge.

This document holds the detailed contracts, file scope, acceptance criteria and future commands moved out of ADRs 0031-0033. Decisions stay in the ADRs; actual verification, developer participation and publication history belong in [AI_LOG.md](../../AI_LOG.md). The developer first approved the eight-file documentation revision, then stated "All are approved, get started on implementation," approving the revised decisions and starting B1. The post-B1 review boundary still governs B2 execution.

## Governing decisions and boundaries

- Approved: [ADR-0008 weather policy](decisions/pr-phase0-design/0008-noaa-weather-proxies.md), [ADR-0017 frozen evidence packaging](decisions/pr-phase0-design/0017-data-evidence-packaging.md), [ADRs 0022/0023 provenance](decisions/pr-phase1-task-b-provenance/README.md), [ADR-0029 weather candidates](decisions/pr-phase1-weather-schema/0029-weather-report-schema.md), and [ADR-0030 acquisition/preflight](decisions/pr-phase1-noaa-import/0030-fresh-noaa-source-acquisition.md).
- Approved November 17: [ADR-0031 source acceptance/lineage](decisions/pr-phase1-noaa-import/0031-noaa-psv-source-contract.md), [ADR-0032 numeric storage](decisions/pr-phase1-noaa-import/0032-temperature-storage.md), and [ADR-0033 station-local execution](decisions/pr-phase1-noaa-import/0033-noaa-import-execution.md). ADR-0033 adopts [ADR-0027's lifecycle](decisions/pr-phase1-eia-import/0027-eia-import-execution.md) explicitly for NOAA.
- The `Station_ID` -> `STATION` correction is routine source mapping, with a transparent ADR-0029 erratum during B1. It is grouped with B1 for implementation review, not a separate substantive decision.
- [Approved ADR-0034](decisions/pr-phase1-noaa-import/0034-windows-source-recovery.md) records the developer-selected bounded Windows acquisition exception. Six original responses and actual new sidecars are verified, with all PSV hashes unchanged and explicit same-station HOMR mappings. Current execution is B2 package/import verification after the completed B1 review. The Mac evidence is preserved as history; new HOMR bytes/times are not called a reconstruction of it. W3 quality/revision review, hourly proxies, analysis and Django display remain separate work.

The approved W2A report records KOKC/USW00013967, KICT/USW00003928 and KOMA/USW00014942; 261/243/265 raw reports; and a shared 329-column header. These are historical preflight findings, not checks rerun in this revision or usable-weather counts. The week has 168 expected authority-hour slots and 504 expected station-hour slots.

## Source and package implementation contract

The following approved ADR-0031 details retain the prior draft's requirements. Package construction and authentic import belong to B2; B1 implements only candidate alignment.

Propose a fixed **GHCNh v1.1 PSV development-source contract** for UTC observation points [2025-07-07T00:00Z, 2025-07-14T00:00Z), covering exactly the three verified primaries above. Keep original raw names, all columns and all in-window rows. No source or metadata rewriting, QC filtering, numeric filtering, deduplication, hourly ranking, backup substitution or invented complete observations occurs during source extraction.

### Routine station-column correction

In B1, correct the validator and synthetic fixtures from `Station_ID` to original `STATION`, without an alias or raw-field rewrite. Record the authentic-source mismatch and the correction in tests, the AI log and a dated erratum on ADR-0029 when B1 is authorized. Preserve that ADR's approved body/status and every unrelated requirement. This is a routine source-mapping correction under AGENTS.md, not grounds by itself for a superseding ADR. No correction is implemented by this plan.

### Strict PSV, time and parent locators

Use the standard-library csv reader with pipe delimiter, strict parsing, UTF-8, optional initial BOM and preserved LF/CRLF physical spans. Reject malformed/blank records, encoding errors, empty/duplicate header names, wrong widths, undeclared station/year or invalid/disagreeing timestamp fields. Inspect every parent record before constructing the scope crop, including records outside the target week that must be structurally classified rather than silently skipped.

Version 1 supports the exact inspected ordered 329-name header. Its canonical fingerprint is SHA-256 of `b"gridforecast-ghcnh-header-v1\n"` plus compact ASCII JSON of the ordered parsed-name array: `39333e797266413db505f2b61f5ef025da90fe7600e05bfb8f24ce5ebccd7910`. The original LF header bytes have SHA-256 `cd0bbef2416699a678bb83e282869d167be9101e91271a1a0c0b9bb6862270b9`. Preserve actual header bytes separately; the canonical name fingerprint permits BOM/line-ending tests without pretending changed raw bytes have the same artifact identity. Changed columns/order require a reviewed contract/version, not automatic acceptance based on column count alone.

Require the exact original STATION, DATE, Year/Month/Day/Hour/Minute and six temperature-related fields. Parse ASCII date components as UTC and require DATE to agree. For this inspected profile, DATE is the timezone-less `YYYY-MM-DDTHH:MM:SS` representation explicitly documented as UTC, with zero seconds matching the minute components. Reject unsupported forms/nonzero seconds rather than truncate them. Preserve both representations verbatim. Do not subtract EIA's hour-ending offset or deduplicate on local time.

Header is parent logical record 1; count subsequent CSV records once, including a quoted multiline record. Record original physical start/end line numbers and preserve each raw record span. Use SourceRecord locator `ghcnh-psv-v1:<GHCNH-ID>:2025:parent-record:<ordinal>` and string-valued original_locator evidence for parent hash, logical record, physical start/end and extract ordinal. SourceRecord.raw_payload is the original parsed named fields as strings, without numeric coercion or a fabricated Station_ID key. Equal/conflicting report keys remain separate candidates; source-row identity is not station-hour identity.

### Portable, explicitly named development package

Propose exactly fifteen files in `prototype/data/development/noaa-swpp-2025-07-07_2025-07-14/`:

| Files | Content |
|---|---|
| `KOKC.psv.gz`, `KICT.psv.gz`, `KOMA.psv.gz` | Each original PSV header plus every in-window parent record's original bytes. All FM12/FM15/FM16, missing/flagged/unsupported numeric values and duplicate/conflicting records remain. |
| `KOKC.records.json`, `KICT.records.json`, `KOMA.records.json` | Station-scoped scientific/locator manifests: versions, fixed scope/station mapping, header identities, full parent hash/size, extract compressed/uncompressed hashes/sizes, raw-row count and ordered record/physical-span mapping. Include this station's original/compressed HOMR evidence hashes and exact selected ICAO/GHCNH identifiers; no acquisition URL/time, local path or wall-clock build time. |
| `KOKC.retrieval.json`, `KICT.retrieval.json`, `KOMA.retrieval.json` | Separately versioned actual parent and HOMR acquisition evidence: public requested/final URLs, actual aware request/completion timestamps, HTTP status, exact original response hashes/sizes and whitelisted public headers. Retain missing headers as absent/null. No credentials/cookies/private paths; no invented retrieval event for a derived gzip. |
| `KOKC.homr.json.gz`, `KICT.homr.json.gz`, `KOMA.homr.json.gz` | Gzip of each complete original official HOMR response byte stream, including the additional KICT radar record. Verify that exactly one station record explicitly supplies the required ICAO/GHCNH pair; do not choose by coordinates or infer IDs from WBAN. |
| `package.json` | Versioned fixed three-station scope/index, exact allowed basenames and per-file hashes/sizes. Validate acquisition-sidecar integrity here, while excluding this global index from station ImportRun identity under Approved ADR-0033. No undeclared/missing/duplicate/path-traversal file reference. |
| `.gitattributes` | Dataset-local `-text` rules for the twelve byte-identified station inputs and package.json. No repository-wide line-ending/configuration change. |
| `README.md` | Development label, source/new-vintage citation/disclaimers, actual hashes/retrieval dates, row/clock conventions, mapping evidence, builder/import/reimport commands, source-quality limits and absence of historical release/vintage proof. |

Sidecar schemas are `gridforecast-noaa-records-v1`, `gridforecast-noaa-retrieval-v1` and `gridforecast-noaa-package-v1`. Exact keys/types and schema/version rejection must be implemented/tested explicitly; do not accept arbitrary JSON as provenance. Reject duplicate JSON keys and non-finite numbers; hashes/sizes/field types/membership/mapping must agree across inputs. Use gzip level 6, mtime=0 and empty stored filename, and stable sorted-key sidecars with one final newline. Record actual stored and decoded hashes; do not promise bit-identical deflate streams across runtimes.

The offline builder accepts saved originals/acquisition evidence plus an explicit reviewed expected-source-hashes JSON input for all six official station/HOMR responses. Compare those expected hashes against the same parent streams used for extraction and actual saved acquisition evidence; do not merely trust a source file's self-reported digest. Expected PSV hashes remain those recorded in ADR-0030. Under ADR-0034, expected HOMR hashes and actual new acquisition times are the verified November 17 identities recorded in AI_LOG.md and the external frozen expected-sources.json; synthetic tests use labeled fixture hash inputs. An unavailable/changed original stops exact reconstruction without silently downloading/replacing a vintage.

Validate every source/mapping input and prepare all expected outputs before publishing files. Refuse overwrite of conflicting named outputs; identical reuse is a no-op, and only byte-matching partial output can be completed. An interrupted/failed construction is not a complete package; the importer requires every declared file/hash/schema. Keep full parent originals outside Git and local cache paths out of portable manifests. Add no downloader or third-party service in this bounded implementation; final official-source rebuilding tools remain required in later full-study work.

The importer defaults to the committed explicit development directory resolved from Django BASE_DIR and accepts an explicit package directory under the same validation rules. Ordinary import needs no external cache/network/API key. Provenance distinguishes original PSV/HOMR responses from their locally derived gzip artifacts; parent/extract hashes and full row mappings expose lineage without claiming that a manifest can independently authenticate unavailable full parent bytes. Actual parent-to-extract fidelity is checked during construction/independent audit before data staging.


## Numeric implementation contract

Add a small pure helper in `gridforecast/ingestion/temperature.py` returning an exact integer or None together with one of five diagnostic categories: `valid`, `missing`, `invalid_numeric`, `unsupported_precision`, `out_of_range`. Do not persist a duplicate parse-status column or reuse the electricity-only QualityIssue model. The immutable raw token and ImportRun numeric-contract version permit the diagnostic to be rederived; the import summary retains counts and source locators for non-valid categories.

The explicit numeric contract is:

1. A missing/null value or an empty token after stripping surrounding ASCII whitespace is `missing`. The PSV/model source contract still requires present string-valued columns: an omitted column or JSON null in a purported raw PSV row is a structural error, not a fabricated blank cell. Null handling in the pure helper does not weaken that boundary.
2. Accept an optional ASCII sign, one or more ASCII integer digits, and an optional dot followed by one or more ASCII fraction digits. Preserve original spelling/whitespace in raw evidence. Reject grouped numbers, exponents, underscores, non-finite tokens, Unicode digit substitutions and malformed strings as `invalid_numeric`. Do not pass through float.
3. A token must be exactly representable in tenths. Integer tokens and additional all-zero digits after the first fractional digit are allowed: `21`, `21.7`, `21.70` and `21.700` encode exactly as 210, 217, 217 and 217. `21.71` is `unsupported_precision`; do not round or truncate it. An exact zero remains zero, including a source-spelled signed zero; the original sign/text remains on SourceRecord.
4. Require the encoded integer to lie within signed 64-bit bounds. Out-of-range values produce None and `out_of_range`, not an overflow, float approximation or arbitrary Python integer. Check significant-digit/limit bounds without converting an unbounded integer token first; excessive leading zeros must not cause spurious overflow. Keep unsupported precision and storage overflow distinct and deterministic, with syntax checked first, exact-tenths precision second, representable bounds third.
5. A syntactically valid, representable temperature outside ADR-0008's physical/QC range is still a numeric candidate. This helper does not run QC, select FM15/FM16, approve an observation or produce a proxy. W3 must apply the approved QC/temperature policy to reviewed evidence separately.

Every structurally interpretable temperature report still gets a WeatherObservation candidate. Non-valid numeric categories store NULL in temperature_tenths_c and retain the exact SourceRecord. The importer does not skip flagged or malformed-value reports, create invented zeros, or fabricate hourly observations. Missingness and parsing diagnostics are not a scientific quality certification.

WeatherObservation.full_clean must rederive the expected numeric value from the retained raw `temperature` token and require agreement with temperature_tenths_c, including NULL when the helper returns no value. Add the numeric field to existing persisted-evidence-change validation. Supported registration calls the pure helper, constructs the candidate, then full_clean/save. Supported reuse compares both raw evidence and the exact field; it never repairs a previous value silently.

The migration adds only the nullable column, with no backfill, source acquisition or value inference. The bounded ordinary execution plan requires inspecting any pre-existing weather candidates before forward migration; if such rows exist, stop for review of their source/legacy contract rather than assert they were normalized. The last verified local weather tables are empty, but that is historical evidence to recheck. Existing W1 synthetic fixtures will be explicitly updated under the proposed file plan; old Accepted ADR bodies remain unchanged.

Later analytics must decode tenths into Celsius explicitly before temperature-based calculations or display. Do not label an average of encoded integers as degrees Celsius or apply the 18°C heating/cooling base to the integer 180 without a declared unit conversion. Derived-composite precision/metric storage and feature computation remain later decisions; this record chooses only source-candidate storage.


## Station import implementation contract

Apply Approved ADR-0033's station identity and completion boundary. The shared lifecycle is specified in ADR-0027; its EIA-specific registration functions and QualityIssue/SelectionDecision models do not become NOAA models.

| Step | NOAA-specific implementation requirement |
|---|---|
| Prevalidate | Validate all three station inputs, package schemas/hashes/scope and mapping evidence before any database writes. Reject an outer enclosing transaction. |
| Durable registration | Compare/register parent/extract and HOMR-original/compressed artifacts. Only official original responses get real SourceRetrieval events; preserve request/start and completion, using actual completion UTC for retrieved_at. Compare immutable evidence rather than overwrite it. Persist pending ImportRun with exact station-local configuration/digest. |
| Atomic load | Validate/reuse the exact GHCNh WeatherStation; retain SourceRecords in source order; explicitly full_clean/save one candidate per row with exact numeric value or NULL. Freeze deterministic run-local diagnostics and mark succeeded in the same transaction. |
| Failure | Roll back only new station-load writes, then record failed status, finish time and sanitized error/locator separately. Existing artifacts/retrievals/rows survive. Process loss or unavailable status storage may leave pending. Stop subsequent stations; keep earlier successes and report incomplete/nonzero. |
| Verified reuse | Rederive exact records, original locators, candidate identity/time/source/numeric fields, full membership and deterministic original summary. Missing/extra/contradictory evidence stops without repair. Preserve IDs/times/status/summary and later review history. Saved acquisitions add nothing; genuine new acquisitions of identical bytes may add retrieval events only. |

Persist run-local logical-key multiplicities, temperature conflicts, numeric categories and non-valid locators. Cross-run conflicts belong to later W3 review; any live cross-run diagnostic must be separate from the frozen summary. Apply no report-type ranking, QC/physical-temperature gate, backup substitution or composite. Create no authority/hour/series/electricity/selection/mapping/proxy rows. Missing whole hours are summary gaps, never fabricated observations.

The thin command prints each station's run/status/reused flag, raw/logical-key counts, numeric counts/locators, represented/missing raw station-hour counts and duplicate/conflict counts. Print package completion and expected 168/504 denominators separately. Success is processing completion, not QC or historical-availability proof.

Future tests must cover complete/reused loads; actual acquisition-only differences; station-local changed source/map/config identities; equal/conflicting duplicates and NULL categories; gaps; payload/locator/membership/summary corruption; failed/pending refusal; outer-transaction rejection; catchable failure versus possible pending interruption; earlier-station success followed by failure and no later load; and unchanged electricity history. No weather selection is automatic.

## Concrete W2 implementation increments for approval

Developer approval on November 17 authorizes the revised decisions and B1's concrete implementation scope. **B1** fixes candidate/source/numeric validation; **B2** constructs and imports the authentic three-station package. B2 starts only after B1 review/verification under the documented execution boundary. Approval does not imply acceptance of generated code or completed verification.

### Increment B1 — Align source candidates and exact temperature storage

**Objective:** Implement the routine station-key correction and the explicitly approved ADR-0032 numeric representation, with no source package/import or weather selection.

Full PSV/header/DATE-versus-component validation belongs to B2's reader. B1's candidate model validates the retained station/date components, actual aware instant and numeric agreement; it does not authenticate a full 329-column source container. Its synthetic fixture updates are not presented as authentic NOAA import tests, which require B2's committed package.

| Exact path under prototype/ unless root stated | Intended B1 change |
|---|---|
| `gridforecast/models/weather.py` | Require original STATION, add nullable temperature_tenths_c, rederive numeric agreement, retain keys/protected relationships and immutable evidence. |
| `gridforecast/ingestion/temperature.py` | Pure exact conversion/diagnostic helper under ADR-0032, no database/network/QC. |
| `gridforecast/migrations/0005_weather_temperature.py` | Generated/reviewed AddField only; no backfill/seed/source transform. |
| `gridforecast/tests/test_weather.py` | Explicitly update only weather source-key fixtures/required-key expectations and candidate construction for the new numeric field; preserve existing behavioral coverage and add STATION-only/old-key rejection, exact numeric/raw/NULL/immutability assertions. No prior authority/electricity test edit. |
| `gridforecast/tests/test_temperature.py` | New independently specified exact numeric/diagnostic/bounds tests. |
| `README.md` | Explain actual source key, stored units, verification and still-missing import/proxies. |
| `docs/DJANGO_GUIDE.md` | Explain real model validation, nullable numeric field, migration and source trace. |
| `docs/IMPLEMENTATION_PLAN.md` | Record actual B1 progress and B2/W3 boundaries. |
| `docs/PHASE1_NOAA_IMPORT_PLAN.md` | Update this concrete scope/acceptance plan as needed; put actual execution/review history in AI_LOG.md. |
| `docs/decisions/README.md` | Record actual decision/review statuses. |
| `docs/decisions/pr-phase1-noaa-import/README.md` | Originating-task review/verification status. |
| `docs/decisions/pr-phase1-weather-schema/0029-weather-report-schema.md` | Add a dated source-column erratum when B1 is authorized; preserve the Approved body/status and unrelated decisions. |
| Root `AI_LOG.md` | Exact work/checks, human approvals and practical/diff evidence. |

**B1 scope:** The thirteen paths above plus approval metadata in ADRs 0031-0033, sixteen task paths total. The preceding documentation revision remains in the working tree. B1 changes no dependencies or other test modules.

**Acceptance:** Candidate keys/time/raw lineage remain intact; only the explicit station-key requirement changes. NULL and zero remain distinct, encoded values are exact and model-validated, rejected numeric text remains raw. Inspect generated SQL/operations; no model-count change or migration drift. Recheck ordinary counts before migration; if pre-existing weather rows exist, stop for reviewed legacy handling rather than silently backfill/change their raw fields. Otherwise forward migrate and verify all pre-existing data unchanged and no weather rows seeded. No additional app/dependency/settings/URL/data path is authorized. Full generated-diff/student practical/staged review remains separate.

From prototype/, after existing README environment/process-secret setup (use `.venv/Scripts/python.exe` on Windows):

```sh
.venv/bin/python -m pip check
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations gridforecast --name weather_temperature
.venv/bin/python manage.py sqlmigrate gridforecast 0005
.venv/bin/python manage.py migrate --plan
.venv/bin/python manage.py test gridforecast.tests.test_temperature gridforecast.tests.test_weather gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py makemigrations --check --dry-run
```

Actual B1 commands/results and the Windows ordinary-database preflight are recorded in AI_LOG.md. That database initially had only migrations 0001-0003 with existing electricity history; inspected approved migration 0004 is therefore also pending before 0005. Historical W1 results do not verify B1 code. Proposed atomic implementation subject: `Align weather candidates with NOAA sources`.

### Increment B2 — Build and import the authentic development package

**Objective:** Reproducibly construct the byte-preserving three-station development package from verified saved inputs and import/reimport source-linked candidates under the separately approved numeric/lifecycle decisions. No hourly review/proxy or analytical/UI implementation.

Exact proposed **27-file** B2 scope after B1:

| Exact path under prototype/ unless root stated | Intended B2 change |
|---|---|
| `gridforecast/ingestion/noaa_psv.py` | Strict source/package/mapping/byte-span validation and offline construction, with explicit expected-source inputs. |
| `gridforecast/ingestion/noaa_import.py` | Station-local logical-run executor, validation/registration, diagnostics, atomic station load and verified reuse under ADR-0033. Reuse existing provenance/configuration primitives; no generic EIA refactor. |
| `gridforecast/management/commands/build_noaa_slice.py` | Thin offline builder: --inputs-dir, --expected-sources, --output-dir. |
| `gridforecast/management/commands/import_noaa_slice.py` | Thin validated --package-dir/default development import and complete/incomplete summary; actionable nonzero failure. |
| `gridforecast/tests/test_noaa_import.py` | Source/package/command/transaction/reuse/conflict/corruption/mixed-station failure tests and authentic clean-clone package acceptance. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOKC.psv.gz` | Original raw header/week row spans, compressed. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KICT.psv.gz` | Original raw header/week row spans, compressed. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOMA.psv.gz` | Original raw header/week row spans, compressed. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOKC.records.json` | Scientific/locator/mapping manifest. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KICT.records.json` | Scientific/locator/mapping manifest. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOMA.records.json` | Scientific/locator/mapping manifest. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOKC.retrieval.json` | Actual parent/HOMR acquisition evidence. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KICT.retrieval.json` | Actual parent/HOMR acquisition evidence. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOMA.retrieval.json` | Actual parent/HOMR acquisition evidence. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOKC.homr.json.gz` | Complete original official mapping response bytes, compressed. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KICT.homr.json.gz` | Complete original official mapping response bytes, including radar record. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/KOMA.homr.json.gz` | Complete original official mapping response bytes, compressed. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/package.json` | Exact fixed-scope membership/hash index. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/.gitattributes` | Byte-preserving rules only for these declared dataset inputs. |
| `data/development/noaa-swpp-2025-07-07_2025-07-14/README.md` | Actual provenance/citation/terms/hash/locator/build/import instructions. |
| `README.md` | Actual bounded package/import/reuse commands and complete/incomplete behavior. |
| `docs/DJANGO_GUIDE.md` | Actual thin command → validated source → provenance/run/record/candidate path and failure boundaries. |
| `docs/IMPLEMENTATION_PLAN.md` | Actual B2 progress and unfinished W3/analysis/page scope. |
| `docs/PHASE1_NOAA_IMPORT_PLAN.md` | Update this concrete scope/acceptance plan as needed; put actual execution/review history in AI_LOG.md. |
| `docs/decisions/README.md` | Actual status/index trace. |
| `docs/decisions/pr-phase1-noaa-import/README.md` | Task verification/human-review/publication status. |
| Root `AI_LOG.md` | Contemporaneous source/code/check/review evidence. |

**Acceptance:** In an isolated authentic test, three station runs retain exactly 769 source rows/candidates and three stations with no authority/hour/electricity writes or weather selections. Verify every candidate's source/locator/time/raw numeric encoding, including flagged/raw FM12 rows and the measured first-hour examples. Successful identical reimport preserves run/candidate IDs, timestamps and original summaries. Test numeric-invalid/missing/unsupported tokens as retained candidates with NULL in synthetic fixtures; the actual week has no missing numeric values. Test first-station success followed by second-station failure explicitly, without treating that partial package as complete.

On ordinary execution, read counts/identities first, preserve existing electricity history, inspect actual source mapping/hashes/citation/package size and run all applicable tests. Build only from the saved approved hashes; do not fetch new bytes or require the temporary cache for ordinary import. Bound decompression by declared sizes and the approved acquisition-size limits; reject malformed or expanding inputs. Then import/reimport under explicit B2 execution approval and verify actual scoped additions/reuse without resetting the database. If source cache is missing, stop exact construction rather than invent/retrieve a replacement vintage, except through the explicit bounded ADR-0034 recovery with unchanged approved parent hashes and newly recorded HOMR evidence. No settings/URLs/dependencies/models/migrations/previous test changes are in B2.

Future commands from prototype/:

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py build_noaa_slice --inputs-dir "<saved-input-cache>" --expected-sources "<reviewed-six-source-hashes.json>" --output-dir data/development/noaa-swpp-2025-07-07_2025-07-14
.venv/bin/python manage.py test gridforecast.tests.test_noaa_import gridforecast.tests.test_temperature gridforecast.tests.test_weather gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py import_noaa_slice
.venv/bin/python manage.py import_noaa_slice
```

Replace placeholders with actual paths after review. Run `git diff --check` at repository root; inspect generated package hashes/row maps and dataset-only checkout-filter byte equality before staging. B2 modules/commands and the authentic fifteen-file package are implemented. Actual verification, cache handoff and import/reuse outcomes belong in AI_LOG.md; later commands are not claimed executed merely by appearing here. Proposed atomic implementation subject: `Import the bounded NOAA station slice`.

### Risks and review boundaries

The main risks are correcting a raw contract implicitly, interpreting an integer's units incorrectly, hiding partial three-station completion, treating candidate registration as QC/revision approval or losing parent/mapping byte lineage. The separate decisions and two increments expose those risks before code is accepted. B1/B2 approvals do not authorize W3 or the final data-to-page path. The student must inspect generated diffs, rerun relevant tests and attempt scoped practical review before code acceptance; staged inspection/commit/push/PR publication remain separately governed.

[Decision index](decisions/README.md) -> [W2 task index](decisions/pr-phase1-noaa-import/README.md) -> [Roadmap](IMPLEMENTATION_PLAN.md)
