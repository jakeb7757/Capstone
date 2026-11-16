# Phase 1 — Bounded EIA electricity import

**Status:** Approved for implementation on November 13, 2026. The developer explicitly stated **"All approved, go ahead and get started"**, accepting ADRs 0026/0027 and this exact 20-path plan, including construction of the authentic development package and ordinary-database import/reimport after preflight. Generated-code acceptance, student comprehension, staging/commit/push and PR publication remain separate. Earlier drafting approval and proposal wording below are retained as history; this header governs.

**Scope exception approved November 14:** The developer explicitly stated **"I approve the .gitattributes addition"**. Add exactly one dataset-local .gitattributes to disable Git text conversion for balance.csv.gz, records.json and retrieval.json. This expands the implementation file list from 20 to 21 and enforces ADR-0026's existing byte/hash contract; it changes no data format, parser, schema or scientific policy. Prior pending-scope/departure wording below remains history. Review quiz/generated-code inspection still precede any PR.

**Branch/base:** `feat/phase1-eia-import`, created from merged `origin/main` at `d28da7c` (Task C PR #11). The prior status-review AI-log entry was carried forward without deleting or committing it. Local main and the completed Task C branch are not modified. No EIA-import PR exists or is authorized by drafting approval.

## Objective and acceptance boundary

Make authentic SWPP demand and archived published-forecast records reproducibly importable into the existing models for UTC interval starts **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**. Create the independent 168-hour expected spine and retain source-linked candidates, numeric issues, conflicts and import results. A fresh clone must be able to run this explicitly named development import from a small committed source extract after dependency/configuration/migration setup, without the external audit directory or a network/API credential.

This task ends with real electricity candidates in SQLite and an honest import summary. It **does not select revisions automatically**, add weather/AnalysisRun, compute analytical metrics or render a page. Explicit initial selection remains a later bounded workflow using approved ADR-0024; the complete first slice remains unfinished. The committed week is a named development input, never the final full-study dataset or an implicit fallback for review_demo.

## Governing decisions and uncovered decisions

The [decision folder](decisions/pr-phase1-eia-import/README.md) links the approved framework/SQLite, official-source, record-family, time, revision, quality, packaging, security and review contracts, including ADRs 0022–0025. Preserve those decisions and existing models/migrations unchanged.

The developer explicitly approved both source-specific decisions with this plan:

1. [ADR-0026](decisions/pr-phase1-eia-import/0026-eia-balance-csv-contract.md): raw-byte development extract, separate record/acquisition sidecars, exact logical CSV record identity, and source-label conversion.
2. [ADR-0027](decisions/pr-phase1-eia-import/0027-eia-import-execution.md): durable logical-run status, atomic candidate loading, verified successful reuse and explicit refusal of incomplete/failed-state retries.

The explicit approval covers both ADRs and this exact file/behavior/test plan; neither drafting approval nor the source probe was used as a substitute. New substantive choices and file-scope expansions still return for review.

## Read-only source evidence — November 13

Inspected the saved official `EIA930_BALANCE_2025_Jul_Dec.csv` and acquisition metadata under the external audit location documented in Phase 0. This directory is construction evidence only, not a reviewer runtime dependency. No source was downloaded, copied, imported or changed.

| Item | Observed value |
|---|---|
| Official URL recorded in saved metadata | https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2025_Jul_Dec.csv |
| Saved retrieval UTC | 2026-10-27T12:57:09+00:00 |
| Parent SHA-256 | `1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1` |
| Parent bytes / columns / data records | 48,256,021 / 65 / 267,218 |
| Selected SWPP records / distinct target hours | 168 / 168; no duplicate target keys in this saved week |
| Blank D / DF cells in selected rows | 0 / 0; this is not a physical-quality certification |
| First canonical start | 2025-07-07T00:00Z; original UTC ending `07/07/2025 1:00:00 AM` |
| First parent logical record | 216567, counting the header as record 1; also physical line 216567 in this file |
| First raw D / DF | `43926` / `46798` MW |
| Last canonical start | 2025-07-13T23:00Z; original UTC ending `07/14/2025 12:00:00 AM` |
| Last parent logical record | 216734 |
| Exact header + selected row bytes, in memory | 39,621 uncompressed bytes; 7,962 gzip bytes in this environment |

The probe found no multiline records in this parent, but the proposed parser tests must exercise them. Logical record numbers and physical line numbers are different concepts; equality here does not make a Pandas index or naive line count a universal locator. Compression sizing did not write a package and excludes sidecars/README. No importer, source-quality audit, authenticated API check or analytical result was executed.

## Proposed input package and construction command

Under `prototype/data/development/eia-swpp-2025-07-07_2025-07-14/`, propose exactly:

- `balance.csv.gz`: original CSV header bytes plus every SWPP source record whose normalized start is inside the week, preserving selected raw row bytes and all 65 fields. Do not filter on numeric validity or drop duplicates. No normalized CSV rewrite.
- `records.json`: versioned transformation/locator sidecar. Contains parent hash/size, compressed and uncompressed extract hashes/sizes, decoded header, fixed scope, CSV/locator/extraction contract versions and ordered extract-to-parent logical record/physical-line mappings. It contains no acquisition URL/time, local path or generation wall-clock timestamp.
- `retrieval.json`: separately versioned acquisition evidence: official parent URL, original retrieval UTC, parent hash/size, product/time convention, saved metadata-file hash, HTTP status and whitelisted public response headers. No credentials, private/local source paths or invented current retrieval time.
- `README.md`: explicit development scope, EIA attribution/approved terms, source hashes/retrieval, locator/header conventions, builder/import commands and limitations. Preserve the official disclaimer and source-vintage limits under ADR-0017.

`build_eia_slice` accepts **--parent-csv**, **--retrieval-metadata**, **--expected-parent-sha256** and **--output-dir**. The documented expected hash is the frozen value above. It reads the existing local parent and saved acquisition metadata, verifies their agreement and the explicitly supplied expected hash, selects the fixed SWPP week, and writes only the three named package files. It does not download a replacement, treat file access as a fresh retrieval, or modify the parent. Changed parent bytes fail exact reconstruction. Passing a different expected hash is an explicit different-vintage construction input, not permission to overwrite the committed snapshot.

Read/hash the same parent stream whose record bytes are extracted; finish validation before publishing outputs. Retain raw record spans using strict standard-library CSV parsing over UTF-8 LF/CRLF physical lines, allowing an initial UTF-8 BOM. Header is logical record 1; every following CSV record increments the ordinal once, including a quoted multiline record. Reject malformed/blank records, duplicate/empty column names, width mismatches, invalid encoding and absent required columns. Do not silently skip structurally invalid SWPP timestamps that cannot be assigned to the target scope.

Use gzip level 6, mtime=0 and an empty stored filename. Serialize sidecars with sorted keys, ASCII escaping, indentation and one terminal newline, without changing source row bytes. Deterministic headers remove timestamps/filenames; bit-identical compression across different zlib implementations is **not** assumed. Record/verify actual stored and uncompressed hashes. Refuse conflicting existing named outputs, never delete/overwrite them; identical outputs are a no-op, and matching partial outputs may be completed. A construction failure is not success, and the importer requires all inputs and matching hashes. Final package size/hashes/row mapping must be inspected before data staging.

No network downloader is included in this small task. The final full-study official retrieval/reconstruction tools remain required under ADRs 0003/0017; README links the original URL and explains that current upstream bytes may not reproduce this saved vintage.

## Source parsing and identity

The importer consumes existing `--source`, `--manifest` and `--retrieval` files, defaulting to the explicit committed development directory above. Paths are resolved from the Django BASE_DIR for defaults, so changing the shell's working directory does not change the dataset. Caller-supplied inputs must pass the same schema/hash/scope checks. This command supports only the declared SWPP D/DF week, not workbooks, the authenticated API, other families or a full-year adapter.

Required named columns are `Balancing Authority`, `UTC Time at End of Hour`, `Demand (MW)` and `Demand Forecast (MW)`; preserve all remaining original columns. Labels use the source's English AM/PM 12-hour format, decoded explicitly rather than through ambient locale. Require a valid whole-hour timestamp; interpret the label as UTC **ending**, then subtract exactly one hour. Test midnight/year boundaries and repeated Central hours. Original local/date/hour labels remain raw evidence; they are not keys or issue timestamps.

Each retained row becomes one SourceRecord with all parsed original fields as string values. Its locator is `eia930-balance-csv-v1:parent-record:<ordinal>`. original_locator contains string-valued namespace, parent hash, parent logical record, parent physical start/end lines and extract logical record. Validate sorted unique parent ordinals, continuous extract ordinals, header agreement and scope. Do not deduplicate authority/hour candidates; each source identity remains independently inspectable.

Provenance is explicit:

- Parent SourceArtifact: saved national-file hash/size; optional storage path left empty rather than storing an external absolute path. Its SourceRetrieval records the real saved official acquisition event.
- Extract SourceArtifact: hash/size of exact stored gzip bytes; safe repository-relative path when applicable. It is a local derivation, so do **not** invent a SourceRetrieval claiming the official parent URL returned those gzip bytes.
- ImportRun: artifact=extract; parser_name=`eia930-balance-slice`, parser_version=`1`; configuration records fixed scope, record-manifest SHA-256, parent hash and the declared CSV/time/locator/numeric contract identifiers. Use the existing configuration_identity helper.
- The `records.json` hash covers the consumed transformation/locator sidecar. Acquisition-only `retrieval.json` is consumed for provenance, not transformation; its hash is retained in SourceRetrieval evidence and excluded from the logical parser/configuration key, as ADR-0023 requires for URLs/retrieval times. Another genuine acquisition of identical bytes must not manufacture another logical import.

The manifest binds this reviewed frozen extract to its declared parent/construction history. Offline import verifies package bytes, sidecars and internal consistency; it cannot independently reprove the parent-to-extract relation without the parent. The builder verifies that relation when constructing the bundle. Do not call manifest consistency source authentication or recovered historical vintage evidence.

## Import execution, failure and successful reuse

Implement the lifecycle in ADR-0027 using existing tables only:

1. Validate package/sidecar schemas, acquisition evidence, hashes and supported scope before database writes. Identity/payload disagreement stops; never repair or overwrite retained evidence.
2. In a short transaction, register/reuse the two artifacts and actual parent retrieval, compare retained identity evidence, and create the logical ImportRun as pending with its full configuration/digest. Another actual acquisition can add retrieval evidence without changing import identity. Existing pending/failed runs stop with a clear message; no automatic retry, recovery, status reset or deletion.
3. For a new pending run, use a separate atomic load transaction to validate/reuse SWPP's authority identity/clock, create/reuse its D/DF SeriesDefinitions, ensure 168 expected AuthorityHours, parse/retain rows and call existing register_candidate twice per SourceRecord. Do not modify existing authority metadata or immutable series descriptions; incompatible existing definitions fail visibly. Required series descriptions are fixed in code/documentation and compared on reuse.
4. Blank, malformed, unsupported-precision or out-of-range D/DF values remain in SourceRecord and produce the existing numeric QualityIssues without numeric rows. Meaningful integer negatives and zeros survive. Different values from another source/run retain conflict evidence; equal values retain distinct candidates. Entirely absent source hours remain spine-only and are listed explicitly in the run's gap summary; no fabricated SourceRecord, candidate or zero.
5. On complete load, store the summary and mark succeeded **inside that same load transaction**. An import completing with missing/invalid/conflicting data means processing completed, not that coverage/physical-quality gates passed. No SelectionDecision is created or changed.
6. On a catchable processing error, roll back all rows/series/hours/issues created by this load, then mark its durable pending run failed with an aware finish time and sanitized error code/record locator in a separate transaction. Preserve already registered artifacts/retrieval/run. Do not store private paths/credentials or fabricate a key-scoped issue for a row with no valid key. Process interruption or database unavailability can leave pending; that state also blocks implicit reuse.
7. A succeeded logical import is reusable only after verifying its stored configuration, SourceRecords/raw payloads/locators and expected typed candidate/numeric-issue evidence against the package. Reject missing/contradictory/extra imported records or candidates rather than repairing them. Legitimate later quality/selection history is not overwritten or treated as an original-run count. Successful reuse creates no new rows/candidates/issues/decisions and leaves selected evidence fresh; an additional genuine retrieval event is allowed separately. Run original summary/timestamps remain unchanged.

Summary fields include logical run/status/reused flag, artifact IDs/hashes, expected hours, source record count, unique represented hours, absent UTC-hour list, demand/DF candidate counts, numeric issue counts by code and conflicting-key count. Keep row/candidate/hour denominators distinct. Print a compact JSON summary; mark the dataset as a development slice and selected revisions as unreviewed.

No executor abstraction, new attempts table, generic manifest framework, retry engine, admin interface or automatic human-review attribution is added. Writes are serialized local prototype operations. Existing full_clean/transaction/SQL-bypass limits remain explicit.

## Exact proposed implementation files

All paths below are under `prototype/` except root AI_LOG.md. The original 20-path list and November 14's one-file exception are explicitly approved (21 paths total). Any further path requires a reported scope exception before editing.

| File | Intended behavior/change |
|---|---|
| gridforecast/ingestion/eia_csv.py | Strict raw CSV/UTC parsing, record mapping, package schemas/hashes and bounded extract construction |
| gridforecast/ingestion/eia_import.py | Existing-model provenance/identity registration, pending/load/succeeded/failed lifecycle and verified reuse |
| gridforecast/management/__init__.py | Standard Django package |
| gridforecast/management/commands/__init__.py | Standard command package |
| gridforecast/management/commands/build_eia_slice.py | Thin explicit offline construction command |
| gridforecast/management/commands/import_eia_slice.py | Thin explicit development import command and summary/error output |
| gridforecast/tests/test_eia_import.py | Synthetic parser/transaction/idempotency tests plus isolated authentic-bundle acceptance test |
| data/development/eia-swpp-2025-07-07_2025-07-14/balance.csv.gz | Small authentic raw-byte development extract after source verification/approval |
| data/development/eia-swpp-2025-07-07_2025-07-14/records.json | Scientific transformation/locator/hash sidecar |
| data/development/eia-swpp-2025-07-07_2025-07-14/retrieval.json | Separate saved parent acquisition evidence |
| data/development/eia-swpp-2025-07-07_2025-07-14/README.md | Attribution, source/build/import instructions and explicit development limits |
| data/development/eia-swpp-2025-07-07_2025-07-14/.gitattributes | Approved November 14 exception: disable text conversion for only the three hashed input files |
| README.md | Actual bounded commands/results, dataset distinction and AI-use contribution |
| docs/DJANGO_GUIDE.md | Explain real commands/services, provenance/time conversion, transaction/status and ORM trace |
| docs/IMPLEMENTATION_PLAN.md | Record merged foundation, bounded import progress and remaining first-slice work |
| docs/PHASE1_EIA_IMPORT_PLAN.md | Actual approvals/execution/tests/review outcomes |
| docs/decisions/pr-phase1-eia-import/0026-eia-balance-csv-contract.md | Record approval only if explicitly granted; preserve decision history |
| docs/decisions/pr-phase1-eia-import/0027-eia-import-execution.md | Record approval only if explicitly granted; preserve decision history |
| docs/decisions/pr-phase1-eia-import/README.md | Originating-task status/governing links; actual PR URL only once one exists |
| docs/decisions/README.md | Cross-PR index/status |
| Root AI_LOG.md | Contemporaneous AI work, actual checks and human-review evidence |

No model/migration, existing registration/selection helper, prior tests, dependency, settings, URL, proposal, instructor file or unrelated dataset is changed. The 48 MB parent remains outside ordinary Git. No new full-study data, weather or dashboard scaffolding is added. Stop/report unexpected scope before editing.

## Acceptance criteria and planned verification

1. Package builder verifies exact parent/metadata hash agreement and produces the original header/selected byte spans with correct record/physical-line mappings, fixed scope and valid gzip/sidecar hashes. Test quotes, CRLF/LF, initial BOM, multiline fields, midnight, year boundary, repeated local labels, malformed timestamps/headers/widths and duplicate source keys. Wrong input hash or conflicting output fails without overwriting source/package data. Matching rerun is a no-op.
2. Package importer rejects corrupt gzip, changed record manifests, wrong sizes/hashes, missing/contradictory acquisition fields, inconsistent mappings and out-of-scope rows. Tests distinguish manifest consistency from authenticating an unavailable parent. Acquisition URL/time changes alone retain the same logical transformation while preserving a new real retrieval event.
3. Authentic bundle test, in Django's isolated database: exactly 168 expected hours, 168 SourceRecords, 168 demand and 168 DF candidates, zero SelectionDecisions, source anchor record 216567 at 2025-07-07T00:00Z with D=43926/DF=46798. These counts are checked against the saved input, not assumed from the spine. No measured forecast-error result is claimed here.
4. Synthetic missing rows/cells, invalid numeric/precision values, zeros/negatives and conflicting candidates preserve genuine gaps/raw evidence with correct issue/count categories. Missing or duplicate observations must not multiply/complete the expected hour spine. No imputed/adjusted series is substituted for reported D/DF.
5. Identical successful import reuses identities/timestamps and adds no data or decisions; a later explicit valid selection stays current on identical reuse. A changed parser/record-map configuration creates a distinct logical transformation and new candidate evidence that makes an earlier selected review stale. No automatic selection or approval attribution.
6. Forced mid-load failure leaves only durable acquisition/artifact/run evidence and failed status, with no partially loaded new authority/hour/series/record/candidate/issue rows. Prior unrelated data/history survives. Existing pending/failed logical runs are refused without repair or retry. Test both failed-state recording and the explicitly documented possible pending state on interruption.
7. Successful-run corruption is detected on reuse without deletion/repair; legitimate later quality/selection history survives. Existing 92 tests and the new import module pass; no migration drift. Commands work with explicit paths and defaults without a source cache/network dependency.
8. After synthetic checks and read-only inspection of the ordinary database, run the real builder/import/reimport, with explicit approval of this execution in the implementation plan. If the database is still empty as last verified, check the initial counts above; otherwise preserve existing data and report scoped changes without claiming an empty starting state. Record exact counts/hashes/status and unchanged repeat counts; do not remove real data to manufacture a clean test. No production DB reset/rollback. Inspect the final compressed data size/content/terms and staged package before committing.

Proposed commands from `prototype/`, after the existing README's Python 3.12/venv/process-only secret setup:

```powershell
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py build_eia_slice --parent-csv <saved-official-parent.csv> --retrieval-metadata <saved-parent.metadata.json> --expected-parent-sha256 1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1 --output-dir data/development/eia-swpp-2025-07-07_2025-07-14
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
.venv/Scripts/python.exe manage.py migrate --noinput
.venv/Scripts/python.exe manage.py import_eia_slice
.venv/Scripts/python.exe manage.py import_eia_slice
git diff --check
```

Replace angle-bracket placeholders with quoted actual paths; they are not literal PowerShell redirection syntax. POSIX uses `.venv/bin/python`. Actual implementation results/counts will be recorded only after execution. No source artifacts, importer code/commands/new tests or ordinary-database import exist from this drafting step.

## Risks, alternatives and review handoff

The main risks are losing raw/parent locator fidelity, confusing an extract with an official retrieval, changing import identity when acquisition metadata changes, or treating a succeeded run as selected/quality-certified data. Two sidecars and explicit load/reuse boundaries address these without modifying the accepted models. Manifest consistency does not independently establish source truth. A failed/pending run intentionally stops; operational recovery is not implemented by inventing a timestamp/parser version or deleting it.

Rejected alternatives are recorded in the approved ADRs: commit the national parent; normalize/rewrite the CSV or use Pandas indexes as raw locators; key by naive local hour; add a second API/workbook adapter now; put acquisition URL/time in scientific identity; use last-write-wins/automatic singleton selection; commit rows incrementally; erase failure evidence or silently retry/repair. Full-year scope and reviewer startup remain required later, not replaced by this week.

After approved implementation and passing checks, provide exact file/status/diff/test evidence, dataset size/provenance review and scoped student questions plus a practical import/debugging exercise. Do not provide answers before an attempt. Supply the staged diff for student inspection before a separately authorized commit, provisionally `Import the bounded EIA electricity slice`. Push/draft PR/merge are not authorized by documentation drafting. No understanding, code acceptance, source/vintage authentication or completed SS → DM → BA → SS path is inferred from passing import tests.

[Roadmap](IMPLEMENTATION_PLAN.md) · [Task C](PHASE1_OBSERVATION_SELECTION_PLAN.md) · [AI activity log](../../AI_LOG.md)

## Drafting verification — November 13, 2026

Exact six-file documentation scope, 56 relative file links, unique sequential ADR IDs 0001–0027, both new Proposed headers/required ADR sections, the 20-path future implementation table, text whitespace/terminal newlines, git diff --check and an empty index passed. No application code/data was changed and no application test was run. Source-probe results above are read-only evidence, not a completed package/import. Both decisions and this implementation plan await developer review.

## Implementation and execution — November 13, 2026

The developer's explicit approval is recorded in both ADR headers before code changes. Implemented the two source/import modules, two management packages/commands, new test module, authentic development inputs/README and declared documentation. Existing models/migrations/helpers/prior tests/dependencies/settings/URLs remain unchanged. The only uncovered file-scope issue is recorded below; no extra file is silently added.

| Actual command/check | Result |
|---|---|
| Existing environment and pip check | Python 3.12.14, SQLite 3.53.1; no broken requirements |
| Ordinary preflight ORM counts | All eleven models empty, both before development and immediately before real import |
| manage.py check | No issues |
| manage.py makemigrations --check --dry-run | No changes detected; no new schema migration |
| manage.py build_eia_slice with saved official parent/metadata/expected hash | Built 168 raw records; gzip 7,962 bytes, records.json 27,866 bytes, retrieval.json 805 bytes; parent untouched |
| Combined six-module test command above, --verbosity 2 | **124 passed in 13.341s**, OK; 32 new plus prior 92; isolated in-memory database built 0001–0003 and was destroyed by Django |
| manage.py migrate --noinput | No migrations to apply |
| First manage.py import_eia_slice | Succeeded run_id=1; 168 expected/represented hours, 168 raw records and 168 candidates per family; no gaps/numeric issues/conflicts/decisions in this saved input |
| Identical manage.py import_eia_slice | Same run_id=1, reused=true; all model counts, run timestamps and original stored summary unchanged |
| Independent parent audit | Rehashed parent; compared exact original header/physical spans for every mapped row with decompressed package; verified saved metadata hash, 168 records and the source anchor |

Final ordinary counts after real import/reuse: Authority=1, AuthorityHour=168, SourceArtifact=2, SourceRetrieval=1, ImportRun=1, SourceRecord=168, SeriesDefinition=2, DemandObservation=168, PublishedForecastObservation=168, QualityIssue=0, SelectionDecision=0. No synthetic fixture leaked into that database. No failed application tests; expected synthetic rollback/corruption/interruption exceptions are tested behavior.

The gzip SHA-256 is `f830eabd09abf5a4ba2b8ac2d86bd03b06d827203e428b507b299b2327b26345`; records.json is `c6dbd3e39ac727ba8901da80ff33bbdc708df23315f0315c76e7d61ae56249dc`; retrieval.json is `b3d9c70e6077d5be14c8347842f3ca6ef5aa6f2c1ad0f4781c847fc140cb3779`. All three input files total 36,633 bytes before README. Full hashes/terms/commands are in the dataset README. Gzip is a locally derived source artifact; only its parent has a real official retrieval event.

The command's default paths are based on Django BASE_DIR; the authentic-bundle test imports from another current directory and reuses via explicit paths. The executor explicitly refuses an enclosing transaction to preserve its independent run/load boundaries. Failed/pending identities are not repaired or retried. The current explicit descriptions for D and DF series are in eia_import.SERIES and are compared without rewriting immutable definitions.

**Historical scope issue at November 13 implementation handoff:** The repository has core.autocrlf=true and no .gitattributes. Checkout can therefore alter JSON sidecar bytes and their recorded identities. Proposed one additional data-folder `.gitattributes` to disable text conversion for the three hashed inputs, enforcing ADR-0026's existing byte/hash contract. Requested explicit approval to expand 20 paths to 21 before creating it; no new scientific/architectural policy is proposed. Existing implementation/docs work continues independently while that scope question is pending.

No fresh source CSV/API download, weather, AnalysisRun, analytical error/forecast-performance result, HTTP/browser path, full-study preparation or native macOS/Linux import execution was performed. Official EIA reuse and quality pages were read for attributed data documentation; the gridmonitor about page returned its shell rather than a data-methodology statement, so no new source-semantics claim is based on it. Historical issue/vintage availability and whole-MW/proxy/coverage limits remain unchanged. Student generated-code/diff/rerun/debugging review remains pending. No staging/commit/push or PR was performed.

## Departure handoff and Git authorization — November 13

The student explicitly directed: **"I have to leave, I need you to commit and push and we'll do the review quiz before we open the PR. Commit and push approved."** Follow this latest instruction by committing/pushing the tested 20-path package now and deferring the quiz/generated-code review until before PR creation. Do not claim full/staged student inspection, generated-code acceptance or comprehension that did not occur. No PR, ready action, approval or merge is authorized by this handoff.

At the November 13 departure, the separate one-file .gitattributes scope question had not received an explicit answer. It was held out of that commit and the known checkout/byte-identity limitation was preserved for review. No 21st path or repository setting is changed. This publishes work in progress on the feature branch, not a claim of portable final-byte identity or completed vertical-slice acceptance.

Proposed commit: `Import the bounded EIA electricity slice`, referencing ADRs 0026/0027. Agent pre-staging/staged checks cover exact scope, data/blob hashes, links, whitespace, ignored runtime files and unchanged application code since the 124-test pass. Commit/push results and actual final hashes are supplied through Git/completion output, without a trailing uncommitted activity record. The next student work is the pending file-scope decision, importer review quiz/practical rerun and generated diff inspection before opening a PR.

## Approved byte-preservation follow-up — November 14

The student's explicit .gitattributes approval resolved the one-file scope question before editing. Added only the three dataset-local -text rules for the hashed inputs, plus their comment; no parser/schema/scientific decision changed and no new ADR was required. Updated the existing documentation/log to distinguish the historical pending state from the current approved implementation. The initial 20-file importer remains published at a20fc5f; this follow-up is local/uncommitted pending review.

Read-only `git cat-file --filters --path=... HEAD:...` checks reproduced the prior issue: core.autocrlf=true changed records.json/retrieval.json hashes while gzip remained stable. After the rules, `git check-attr text` reports unset for each input, and checkout filtering with autocrlf=true, autocrlf=false, and autocrlf=false/eol=crlf produced byte-identical outputs for all three. All nine comparisons and working-file hash checks passed against the original stored digests above. Git configuration and all input bytes stayed unchanged; no source/retrieval/ImportRun identity needs replacement.

No application code changed, so the full 124-test suite was not rerun for this attribute/documentation-only fix. The earlier pass is historical evidence, not a new student execution. No new native OS, API/source download, model, analytics, HTTP or full-study verification is claimed. Student quiz/practical rerun and generated diff inspection remain pending; no PR/merge/ready action is performed.

## Student importer review progress — November 16

For the first question about a halfway row failure, the student identified authority/series/hour/record/candidate/issue rollback and retention of failed status, finish time and sanitized error/locator. This correctly describes new writes within the load transaction and catchable failure recording. Feedback clarifies that existing data is preserved and the already committed parent/extract SourceArtifacts, actual SourceRetrieval and logical ImportRun remain. Failure-status persistence depends on a successful separate write; interruption or unavailable status recording can leave pending.

This is one scoped answer, not a complete quiz or generated-code acceptance. No student practical modification, importer-suite rerun or full/staged diff inspection has been supplied. Continue with acquisition-versus-logical-transformation identity, then the practical exercise and code/diff review before any PR. No application changes or new test execution result from recording this answer.

For the second question, the student answered that identical bytes should not be duplicated and therefore a new retrieval time/official URL should not create another ImportRun. Record the correct outcome for an unchanged transformation. Feedback clarifies the separate identities: content reuses its SourceArtifact, an actual new acquisition can add SourceRetrieval, and ImportRun reuse also requires the same parser name/version/configuration. A real transformation change creates a distinct logical run even with the same source bytes. The student has not independently supplied that qualification; do not infer it from the brief answer.

Next is the isolated practical task: in test_hash_failure_is_before_any_database_write, temporarily replace the corrupt byte argument with a read of the same temporary source file so its bytes remain valid. Ask for a prediction before execution, the single-test output/explanation, restoration of the original line and the combined suite result. No fixture edit or exercise execution is performed by the agent. Student modification/rerun, full diff inspection and any further quiz responses remain pending before PR creation.

The student then supplied the changed-fixture test output: one test in **0.250s**, failing at assertRaises with **EIAInputError not raised**. They explained that the test expects corrupted input and removing the corruption makes it fail. This correctly explains the deliberate exercise: the same valid bytes were written back, so the expected hash error did not occur and the final zero-write assertion was not reached. No separate prediction before execution was supplied or inferred.

Read-only inspection confirms the test still contains the temporary read_bytes/write_bytes edit; the agent leaves that student-owned change intact. Ask the student to restore `package["source"].write_bytes(b"corrupt")` and rerun the full six-module suite. No restored passing result, completed exercise restoration, generated diff inspection or code acceptance is claimed yet. This expected exercise failure is not an importer defect or a new failed agent verification.

The student subsequently supplied `Ran 124 tests in 11.152s` / `OK` in response to that restored six-module command. Record a student-reported restored **124-test pass in 11.152s**, separately from the agent's prior 13.341s pass. Read-only Git inspection confirms the exercise test is restored and has no application/test diff from published a20fc5f. The agent did not edit or rerun the exercise. This completes the requested changed-fixture/explanation/restored-run exercise; it does not supply the unreported pre-run prediction or establish blanket comprehension.

Reconcile the current review-status documents and prepare the complete 21-file diff against the task's d28da7c base, including the already published importer and the approved uncommitted attributes/documentation follow-up. Student full generated diff inspection and any staged/commit review remain pending before PR creation. No new application test run, source-data change, staging, commit, push or PR action is performed for this review handoff.

## Full review and draft publication — November 16

The student explicitly stated: "Review complete, commit and push all files and open draft PR." Before acknowledgment edits, the complete 21-file review patch matched SHA-256 `10bc5982d757f29aa00f0ee94ede87abc7c8388f701f1cc6b95afc1814b0c395`. This confirms full generated diff review and commit/push/draft authority. Staged follow-up inspection remains separate under AGENTS.md.

[Draft PR #12](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/12) is open from `feat/phase1-eia-import` to `main`, initially at published implementation `a20fc5f` with 20 files. API readback verified open/draft state, head/base, title, exact body and file scope. The body explicitly discloses the remaining approved attributes/documentation follow-up.

The final nine paths contain the dataset-local `.gitattributes`, documentation review records and this actual PR link; application code, approved ADR bodies and data blobs are unchanged. Proposed commit: `Preserve EIA snapshot bytes on checkout`. After required staged inspection, commit/push this same package and refresh the draft description/head/file checks to the final 21-file scope. No ready action, approval or merge is authorized. Git history and completion output will supply the actual follow-up commit hash and push result without another trailing publication-record commit.

The student subsequently confirmed "Staged diff inspected" for the exact nine-file staged patch SHA-256 `c0e9732b9cf53e04a7cb52e1c5785e053be9cfc3fd16b883a895c9eb0fddcc41`. The staged-inspection prerequisite is satisfied. Record that acknowledgment in the same follow-up, commit and push under the existing authorization, and report actual Git/API results in completion output.
