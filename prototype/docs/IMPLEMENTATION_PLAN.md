# GridForecast — Codex Implementation Plan

**Status (November 13, 2026):** Phase 0, the runtime and Task A are merged in the local main history (PRs #7/#8/#9; Task A squash commit `0ac84e2`). Full instructor greenlight and all 21 Phase 0 ADR approvals remain recorded; ADR-0015 is Superseded by ADR-0021. [Task A](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) implements authority/hour models with recorded agent verification, scoped student exercise, diff review and publication history. The developer explicitly approved Task B's ADRs 0022/0023, [concrete plan](PHASE1_PROVENANCE_PLAN.md) and discovery-test exception. Its four provenance models/helper/migration and 48 combined passing Windows tests are implemented. Scoped student answers and a changed-fixture/restored 48-test pass are recorded; full/staged diff review and commit/push authorization are recorded; actual outcomes are supplied by Git history/completion output. No remote refresh was performed. The authentic data-to-page slice is not complete.

**Current deadline:** choose posted/early/late by email to the instructor by **November 15, 11:59 p.m. Central**. Default final commit **November 29, 11:59 p.m. Central**, closeout **December 1–4**. Early **November 22**, closeout **November 23 noon–November 25 noon**; late **December 6**, closeout **December 7 noon–December 9 end of day** require instructor approval. No confirmed alternative is inferred. Instructor confirmation file governs; never modify it. See [announcement](project_expectations.md) and Phase 0's complete deadline/path table.

**Task C update (November 13):** The developer explicitly approved ADRs 0024/0025 and the [concrete observation/selection plan](PHASE1_OBSERVATION_SELECTION_PLAN.md), including the discovery-only six-to-eleven model test update. Five additional models, schema migration, bounded exact-MW registration and history-derived revision selection are implemented. All **92 synthetic tests passed on Windows in 1.305s**; migration/check/no-drift passed and all eleven ordinary tables remain empty. Student scoped answers, the explained changed-fixture failure and a restored **92-test student pass in 1.256s** are recorded separately from agent checks. Full/staged diff inspection and explicit commit/push/draft PR authorization are confirmed; actual publication outcomes follow in Git/PR records. Task C inherited Task B commit 6a4c594; no remote refresh/merge verification was performed. The authentic slice is still incomplete.

**Current EIA import update (November 13):** Tasks A/B/C are merged in origin/main through d28da7c (PR #11). The developer explicitly approved [ADRs 0026/0027 and the bounded EIA plan](PHASE1_EIA_IMPORT_PLAN.md). The authentic development package, two thin commands, parser/import services and 32 new tests are implemented; all **124 tests passed on Windows in 13.341s**. The ordinary initially empty database now contains 168 expected SWPP hours, 168 raw records and 168 candidates per D/DF family, with zero SelectionDecisions. An identical import verified/reused all identities/counts/timestamps/summary without additions; an independent audit verified parent hashes and original row spans. The source-to-ORM electricity leg exists; explicit initial selection, weather, persisted analysis and Django output remain. Student scoped answers/debugging and a restored **124-test pass in 11.152s** are recorded; full generated diff review is confirmed; staged follow-up inspection is confirmed; the later departure instruction separately authorizes commit/push now, with the quiz before any PR. On November 14 the student explicitly approved the one-file .gitattributes scope exception; its three dataset-only -text rules preserve input hashes under all nine tested Git checkout-filter comparisons. Application/data bytes are unchanged. Scoped importer review and the complete generated diff review are recorded. Draft PR #12 is open; the final attributes/documentation follow-up has confirmed staged inspection and commit/push authorization.

## 1. Product goal and synthesis

**W3 increment B update (November 17):** A is committed/pushed as `9bd3791`. The developer explicitly requested B under Approved ADR-0036 and the existing concrete plan. Six mapping/derived models, migration 0007, exact rational proxy build/reuse/current-run services and tests are implemented and agent-verified. Ordinary preparation persisted 504 station slots, 168 valid authority-hour proxies and 504 contributors; all independently match saved sources and exact reuse preserves rows/IDs/timestamps. Existing A review/source code is unchanged. B's scoped practical/restored student pass are recorded; full generated B diff inspection is confirmed, with full/staged B inspection and explicit atomic commit/push authorization confirmed; actual checks belong in AI_LOG.md. Persisted forecast-error analysis/AnalysisRun and Django delivery remain subsequent Phase 1 work.

**W3 increment A update (November 17):** Local main includes W2 merge `d2fa146` (PR #15); earlier awaiting-merge text below is historical. Branch: `feat/phase1-weather-selection-proxies`. The developer explicitly approved [ADRs 0035/0036](decisions/pr-phase1-weather-selection/README.md), the [concrete W3 plan](PHASE1_WEATHER_SELECTION_PLAN.md) and increment A, including its discovery-only test update. The weather review ledger, quality/evidence/ranking services, export/apply/current-selection command path and migration 0006 are implemented and agent-verified. Migration 0006 is applied and the inspected ordinary report explicitly authorized/applied, creating 504 weather decisions; exact replay created none. Actual checks and report identity belong in AI_LOG.md. Scoped developer practical restoration/passing rerun and full diff/weather-report inspection are recorded in AI_LOG.md. The exact report/reviewer/reason authorization and application are recorded; B's A-verification/developer-review prerequisite is satisfied. Versioned hourly proxy persistence is covered by the B update above; AnalysisRun, forecast-error services and Django output remain subsequent work.

**W2 B1 update (November 17):** After the documentation revision, the developer explicitly approved [ADRs 0031-0033](decisions/pr-phase1-noaa-import/README.md) and requested implementation. B1 corrects the original STATION mapping, adds exact nullable integer-tenths Celsius candidate storage with raw/numeric agreement and immutable evidence, and generates schema migration 0005. All 195 applicable tests passed, schema migration/check/no-drift checks passed, and existing electricity rows were unchanged. Developer practical and full-diff review are now recorded; detailed commands/results belong in AI_LOG.md. The developer subsequently selected the six-response Windows recovery in Approved ADR-0034. All new acquisitions are verified with unchanged approved PSV hashes and actual fresh HOMR evidence. B2 package/import implementation is complete and all 225 tests and ordinary import/reuse passed; B2 practical modification/passing rerun and full-diff inspection are recorded; staged inspection and explicit commit/push authorization are confirmed; the branch is published in [Draft PR #15](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/15), awaiting developer merge. The [NOAA plan](PHASE1_NOAA_IMPORT_PLAN.md) owns the detailed contracts and B1/B2 scopes. B2 package construction/import follows B1 verification and developer review. W3, analysis and Django output remain separate work.

**Weather W2A update (November 16):** W1 PR #14 is independently verified merged at `578f5aa`. The developer approved [ADR-0030 and its five-document/external-cache source preflight](decisions/pr-phase1-noaa-import/0030-fresh-noaa-source-acquisition.md) after confirming that the old source cache is unavailable here. Retrieved a new official NOAA snapshot for the three verified SWPP primary stations and recorded actual acquisition metadata/hashes. The 35,031,767-byte parents contain 769 raw target-week reports, representing 504 station-hour slots before QC. An independent raw-row/locator/hash check passed; database/requirements bytes are unchanged. **Compatibility gate:** sources use `STATION`, but W1 requires `Station_ID`. No source alias or application/model/test change was made. W2 source/package/header, numeric and import-lifecycle decisions are next; W3, AnalysisRun and Django output remain unimplemented. No new application tests, quality/proxy metrics or as-issued findings are claimed.

**Weather W1 update (November 16):** The developer explicitly approved [ADR-0029 and its twelve-path W1 plan](decisions/pr-phase1-weather-schema/0029-weather-report-schema.md), including the discovery-only eleven-to-thirteen model test update. WeatherStation and source-linked WeatherObservation, schema-only migration 0004 and 24 synthetic tests are implemented on `docs/phase1-weather-plan`. On macOS/Python 3.12.16/SQLite 3.54.1, **177 tests passed in 16.323s**; pip/Django checks, migration SQL/plan inspection, forward migration and no drift passed. The local database began with only 0001/two empty tables; pending approved 0002/0003 and new 0004 applied successfully, leaving all thirteen model counts zero and no foreign-key violations. Historical Windows electricity data/selection results remain separate evidence. Scoped student answers, the explained practical and a restored 177-test student pass in 16.311s are recorded separately from the agent pass. Full generated-diff review, explicit commit/push authorization and required staged inspection are confirmed; actual Git execution outcomes follow separately. W2's NOAA source/import and W3's reviewed hourly selection/proxies, AnalysisRun and the page remain unimplemented; Phase 1 is incomplete. No source acquisition or new scientific result is claimed.

**Initial selection update (November 16):** The developer explicitly approved [ADR-0028 and its concrete ten-file plan](decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md). The separate evidence export/apply service and command are implemented on `feat/phase1-initial-selection`, based on local EIA-import follow-up `4a586d5`, preserving existing ledger/importer behavior. **153 agent tests passed in 111.544s** on Windows; check/no-drift passed. A scoped student answer/practical exercise and restored **153-test student pass in 40.635s** are separately recorded. Jake Burleson confirmed full generated-diff review and explicitly authorized the exact report/digest with supplied reviewer/reason. Ordinary application created **336 decisions and 168 selected D/DF pairs**; exact replay preserved all events and other model counts. Source anchor/report bytes verified; actual metadata and results are in the ADR/log. Staged inspection and explicit commit/push authorization are confirmed; actual Git outcomes are reported separately. Weather, AnalysisRun/paired-error services and the Django page remain unimplemented, so Phase 1 is incomplete. No new source retrieval, scientific metric, native macOS/Linux run, publication or broader student code-comprehension result is inferred.

Build a local Django application for a regional utility planning analyst to investigate **retrospective archived forecast reliability** across **SWPP/SPP, MISO and ERCO/ERCOT**, comparing seasons, hours and observed weather conditions, with quality/provenance beside results. Include a separate transparent seasonal-naive baseline and multiple linear regression experiment. No operational alert, unobserved improvement or as-issued backtest claim.

The instructor approved this revised scope. That approval does not make failed coverage gates pass or resolve data vintages, airport representativeness or every technical detail.

1. **SS acquire:** official EIA-930 electricity and NOAA GHCNh station records.
2. **DM validate/store:** immutable source evidence, family-specific keys, UTC normalization, revision/quality decisions and SQLite joins.
3. **BA analyze:** archived published-forecast error profiles, peak metrics, conditions and separately qualified lagged baseline/OLS results.
4. **SS deliver:** explainable database-backed Django views/templates support historical comparison and source inspection.

Each area must do necessary work on real records. **CN** authentication, TLS, secure operations, monitoring/recovery and multi-user deployment remain the evidence-grounded **one-year projection**, not this semester's implementation.

## 2. Verified evidence and limitations (from October 27 feasibility audit)

Audit period: `[2025-01-01 00:00Z, 2026-01-01 00:00Z)`, **8,760 expected hours per authority, 26,280 expected authority-hour rows**. Identifiers: `SWPP`, `MISO`, `ERCO`.

| Authority | Valid demand / 8,760 | Valid EIA DF / 8,760 | Valid aggregate NG / 8,760 | Valid total interchange / 8,760 | Valid regional weather hours |
|---|---:|---:|---:|---:|---:|
| SWPP | 8,760 | 8,736 | 8,760 | 8,760 | 8,746 |
| MISO | 8,737 | 8,760 | 8,737 | 8,760 | 8,744 |
| ERCO | 8,712 | 8,712 | 8,712 | 8,712 | 8,743 |

Additional valid series observations: **217,641 generation-by-fuel**, **178,778 neighboring interchange** (multiple observations per hour, not more authority-hours). **13 GHCNh primary/backup stations** were inventoried. These counts are audit results, not guaranteed future API output. The October 27 audit used official EIA six-month bulk CSVs and BA workbooks because that run lacked a credential; it did not verify authenticated API facets/pagination. The developer now reports authenticated API feasibility in ADR-0003. This follow-up found no newer EIA run evidence in the supplied folder and made no authenticated requests. Source choice is being reviewed on reproducibility/setup merits; historical forecast vintages remain unverified.

Confirmed issues to preserve and expose:

- SWPP bilateral interchange series have a **738-hour** terminal gap beginning December 1, 2025, 06:00Z; MISO–SIKE is almost entirely absent.
- ERCO December D/DF monthly coverage is **93.55%**, failing the audit's 95% monthly gate; one ERCO fuel series and a weather station fail their individual gates.
- EIA reported hourly labels represent **UTC hour ending**; canonical interval start = ending label minus one hour. SWPP/ERCO use Central reporting behavior; MISO uses fixed EST. DST and local daily peak grouping need explicit tests.
- Regional airport composites are **unweighted proxies**; observed temperature is not a historical temperature *forecast*. Generation and interchange contemporaneous with target demand can leak information. EIA published day-ahead forecast timestamps are valid target hours, **not proven issue times**. Later revisions are not recoverable from current bulk archives.
- The initial audit's **all-series completeness gate failed**; a narrower retrospective sample is conditionally workable. Do not relax quality thresholds silently or drop ERCO without approval.

Retain attributable methodology, counts, source URLs/hashes, coverage/gap/availability evidence and relevant summaries alongside the proposed full-study snapshot. Reports are evidence of a saved audit, not proof the future Django workflow has run. Revised ADR-0017 recommends full-period compressed source extracts plus official-source rebuild tools; original sources measured 853.64 MiB, and read-only in-memory full-study compression sizing measured 21.62 MiB. No final data package or fresh-clone run was performed.


## 3. Full-data scope and distribution proposal

### Final deliverable

Use the **complete available 2025 study scope** for all three authorities: demand, archived published forecasts, aggregate/fuel generation, total/bilateral interchange, and fixed NOAA primary/backup station inputs. Keep December 2024 warm-up/boundary records separate. Full scope means retaining available observations, gaps and excluded/flagged candidates, not fabricating a fully complete numeric matrix or discarding failed authorities/series.

Approved [ADR-0017](decisions/pr-phase0-design/0017-data-evidence-packaging.md) selects a hybrid: committed, versioned, compressed full-study source extracts and provenance/record manifests, plus tools to retrieve/extract official parent sources. A 21.62 MiB in-memory size probe supports this as practical; final contents/locators/hashes/size must be checked before any data staging. Preserve original CSV/PSV fields/row bytes and explicit workbook transformations. No working SQLite DB or unrelated preliminary pipeline is committed.

Original-source retrieval is an explicit reconstruction/refresh task, not ordinary startup. Changed parent hashes identify a new vintage and stop exact reconstruction; never silently accept current bytes as the saved archive. The committed snapshot enables the same offline study import for presentation/review after dependencies are installed.

### First development slice

Approved [ADR-0016](decisions/pr-phase0-design/0016-first-vertical-slice.md) remains SWPP, UTC starts **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**: 168 expected intervals, authentic demand/archived DF and fixed-primary NOAA weather → validated SQLite → persisted error metrics/weather context → Django output. The slice and synthetic unit fixtures are explicitly development/test inputs. The **final** command must use the full dataset.

### Out of scope

No operational/live refresh or dispatch advice, prospective alerts, uncertainty product, multi-user deployment, or recovered historical weather/forecast vintages. Do not remove an authority or silently relax a quality gate. If source/model limitations prevent a requirement, disclose it and obtain the appropriate decision rather than redefining completion.

## 4. Decision register and review gates

All 21 Phase 0 ADRs are explicitly developer-approved. ADR-0021 supersedes ADR-0015; all other records remain Approved. See the [cross-PR index](decisions/README.md) and [Phase 0 decision/review index](decisions/pr-phase0-design/README.md). Preserve approved bodies and developer responses; historical proposal/conditional wording does not reopen settled decisions.

Approved ADR-0020's organization is implemented under prototype/docs/decisions/pr-phase0-design/. IDs remain global across future originating-PR folders; each record has one authoritative copy, reused by links. Folder metadata records the actual draft PR; never invent a number. Keep this roadmap and the design in prototype/docs/, with AI_LOG.md at root.

The [runtime plan/pins](PHASE1_RUNTIME_PLAN.md) were approved and implemented; the runtime PR is merged. Task A's [concrete schema plan](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) is separately approved and merged. [Task B's plan](PHASE1_PROVENANCE_PLAN.md) and ADRs 0022/0023 are explicitly approved and implemented, with full/staged review and publication evidence recorded. [Task C's plan](PHASE1_OBSERVATION_SELECTION_PLAN.md) and ADRs 0024/0025 are explicitly approved and implemented; full/staged inspection and explicit commit/push/draft PR authorization are recorded. New substantive choices require a new Proposed ADR and explicit approval. Changes spanning more than two files still require a concrete file plan, objective, acceptance criteria, checks, risks and alternatives; approval is scoped to the named task.

## 5. Implementation phases and draft PR boundaries

Use one feature branch per well-scoped phase/task and small reviewed atomic changes. Never work/commit directly on main. PRs stay drafts; Codex does not merge, approve, or mark ready. Prior closeout/runtime/Task A publication authorization was scoped to those tasks. Task A's completed publication/merge does not authorize Task B implementation, staging/commit/push or PR publication.

### Phase 0 — Closed design and review package

Instructor approval and all 21 technical ADR approvals are complete. The closeout reconciles current statuses/paths, records 0015→0021 supersession without rewriting approved bodies, applies originating-PR indexes, links existing repository material, corrects the lock-file ignore pattern, and records remaining portfolio/privacy/final-path work without performing destructive cleanup.

**Exit achieved:** checked documentation, scoped student review and authorized closeout publication; the student subsequently merged PR #7. The separately approved [runtime task](PHASE1_RUNTIME_PLAN.md) is also merged as PR #8. The student retains merge authority.

### Phase 1 — First complete authentic slice

1. Establish reviewed Python 3.12 pins, minimal Django project/application, SQLite migrations, .env.example, safe local settings and clean setup instructions.
2. Implement only the first-tier tables identified in approved [ADR-0005](decisions/pr-phase0-design/0005-relational-record-families.md): authority/hour/provenance/series; demand/DF; station/reports/proxy; quality/selection history; persisted AnalysisRun.
3. In separate small tasks, import bounded electricity and NOAA, preserving source labels/locators/hash evidence, hour-ending conversion, QC, missingness and duplicate/revision behavior.
4. Compute paired forecast errors and observed-temperature context, store input-selection/result evidence, and render through selector → view → template.
5. Trace **43,926 MW** at **2025-07-07T00:00Z** from the saved EIA source row through the ORM, real paired DF/error calculation and HTTP page. Verify the actual source/locator and weather contributors; never invent them.

**Incremental progress:** Runtime setup is complete. Approved [Task A](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) implements Authority/AuthorityHour, without seed/source data; its 15 synthetic ORM/time tests passed on macOS and now pass in the combined Windows suite. Task B adds provenance; Task C adds separate D/DF candidates and minimal quality/selection support. W1 now adds two weather report candidate models; weather import/hourly proxies and persisted analysis remain unimplemented. Task A's scoped student questions/debugging exercise, restored passing rerun, full-diff review and explicit commit authorization of the supplied staged package are recorded. Identity/evidence schema is a prerequisite, not a replacement for the authentic slice.

**Task B implementation:** Approved [plan/results](PHASE1_PROVENANCE_PLAN.md), [ADR-0022](decisions/pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) and [ADR-0023](decisions/pr-phase1-task-b-provenance/0023-import-transformation-identity.md) implement four provenance models (including SourceRetrieval), a pure configuration-identity helper, one migration and 33 new synthetic tests. The separately approved Task A discovery assertion now expects six models; other Task A behavior tests are unchanged. All 48 tests pass on Windows; all six ordinary tables remain empty. Model validation/identity does not implement real import, retry/recovery, selected revisions or source-byte verification. Student answers and the changed-fixture/restored 48-test pass in 0.211 seconds are recorded separately from agent checks. Full/staged diff review and commit/push authorization are recorded; actual outcomes are supplied by Git history/completion output.

**Task B verification performed:** Existing Python 3.12.14/SQLite 3.53.1, all 33 applicable pins match; pip check/check passed; generated and inspected 0002 operations/SQL; migrate --plan and forward migrate --noinput passed; no migration drift; combined `python manage.py test gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2`: **48 passed**. Initial test-fixture naming failure and corrected rerun are recorded in the plan/log. No source/HTTP/full-study or macOS/Linux Task B check is claimed.

**Task C implementation/verification:** [Approved plan/results](PHASE1_OBSERVATION_SELECTION_PLAN.md), [ADR-0024](decisions/pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) and [ADR-0025](decisions/pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md) implement SeriesDefinition, separate DemandObservation/PublishedForecastObservation, QualityIssue and SelectionDecision. Registration retains raw evidence/idempotency/conflicts without selecting data. Selection derives from the latest complete reviewed evidence set; added evidence makes approval stale and pending/failed chosen imports are ineligible. Exact integer MW rejects unsupported precision without rounding. On existing Windows Python 3.12.14/SQLite 3.53.1: pip check/check, generated/inspected 0003 schema/SQL, migrate --plan, forward migrate and no drift passed. `python manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2`: **92 passed**, 1.305s. All eleven ordinary tables remain empty. Student scoped review/debugging and restored 92-test pass in 1.256s recorded; full/staged inspection and explicit commit/push/draft PR authorization recorded; no source parser/time conversion, import execution, weather/AnalysisRun, HTTP/full-study, regression or macOS/Linux Task C verification is claimed.

**Bounded EIA import verification:** `python manage.py build_eia_slice` with the saved official parent/metadata and explicit expected hash produced the raw-byte development package (three input files, 36,633 bytes before README). `python manage.py import_eia_slice` followed by the same command returned one succeeded run then reused=true; row counts, timestamps and original summary were unchanged. Combined `python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2`: **124 passed**, 13.341s. Existing Python 3.12.14/SQLite 3.53.1, pip/Django checks and no migration drift passed. Original 65-field CSV bytes, parent record 216567 and D=43926/DF=46798 at 2025-07-07T00:00Z were independently verified. No automatic selection, API/data download, source-vintage authentication, analytical metric, HTTP/browser, full-year or native macOS/Linux importer run is claimed. Source acquisition/processing are separate from human revision approval and quality gates.

**Task A verification performed:** `python manage.py check`; `python manage.py sqlmigrate gridforecast 0001`; `python manage.py migrate --plan`; `python manage.py migrate --noinput`; `python manage.py makemigrations --check --dry-run`; `python manage.py test gridforecast.tests.test_authority_spine --verbosity 2`. Environment/exact executable/results are in the task plan and root log.

**Complete-slice verification (future):** `python manage.py check`; `python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_weather gridforecast.tests.test_slice`; manual source-to-browser trace. Run from prototype/. The EIA/weather modules and Django check exist and have been run in their narrower tasks; test_slice and the complete source-to-browser path remain unimplemented/unverified.

**Exit:** a complete SS → DM → BA → SS slice with meaningful forecast-error analysis, not only a demand count. It does not establish annual/cross-authority results or complete the final reviewer path.

### Phase 2 — Full-study inputs and quality

Add record families in separate reviewed model/migration/import/test tasks: aggregate generation, fuel generation, total interchange, bilateral interchange; expand existing records/proxies to every authority and declared station/year. Preserve raw candidate conflicts, meaningful negatives, genuine missingness and station report multiplicity. Reduce fuel/neighbors deliberately before one-to-one hour joins.

Implement the approved full-study packaging/rebuild contract under approved ADRs 0017/0003 and a concrete approved file plan. Verify all artifact hashes, original URLs/retrieval dates, extract locators/transformations, counts and terms. Do not import a prebuilt external DB or copy the entire unrelated audit project.

**Verification (future):** `python manage.py test gridforecast.tests.test_record_families gridforecast.tests.test_quality gridforecast.tests.test_time`; reproduce counts or explain differences; write prototype/reports/ingestion_summary.md. Exactly 26,280 expected 2025 authority-hours, separately counted warm-up, and no multiplied joins. Record failed gates/residuals; a successful import does not certify physical correctness.

**Exit:** full available study scope persisted with lineage/quality reports and an honest gap inventory.

### Phase 3 — Three-authority analyst dashboard

Show actual versus currently archived DF, MAE, signed bias, WAPE, counts/exclusions and supporting conditions. Provide authority/date/hour/season/weather filters; distinguish available and explicitly matched cross-authority samples. Display provenance/failed gates/weather representation/vintage caveats beside affected results. Negative flow and partial component sums remain interpretable diagnostics, not forced accounting repairs.

**Verification (future):** `python manage.py test gridforecast.tests.test_reliability gridforecast.tests.test_slice`; hand-check metrics/common masks and a multi-authority HTTP path.

**Exit:** analyst can inspect where/when archived forecasts missed across all three authorities and understand exclusions. No predictive-alert claim.

### Phase 4 — Fixed-fit lagged regression and baseline

Preserve approved ADR-0004 features: target-hour/annual sine-cosine, weekday indicators, demand lag 168h and mean t−191h..t−168h, lagged gas/wind shares with positive aggregate NG, signed total interchange, and heating/cooling terms at fixed 18°C. Baseline is elapsed-168h seasonal-naive demand (ADR-0019). No published DF, target-time observed covariates, interpolation or undocumented calendar/imputation/features.

Enforce ADR-0010 per constituent: preceding-local-day noon origin; grid interval end +48h; NOAA observation +24h; calendar known ahead. These are availability **assumptions**, not release/vintage proof. Check training features against their own target origin and labels against the fit cutoff.

Approved [ADR-0011](decisions/pr-phase0-design/0011-chronological-evaluation.md) now proposes:

- Nominal UTC partitions: training [Jan 1, Sep 1), validation [Sep 1, Nov 1), holdout [Nov 1, Jan 1 2026).
- Fit each authority **once as of August 31, 2025 local noon = 17:00Z**; preprocessing uses retained training rows only.
- A training label at start s requires s+49h ≤ fit cutoff. Last potential training start **August 29 16:00Z**; exclude [August 29 17:00Z, September 1 00:00Z): **55 nominal hours per authority**.
- First scored validation/holdout targets **September 1/November 1 05:00Z**; the five leading UTC hours belong to the preceding local day. Require every prediction origin ≥ the frozen fit cutoff.
- **No validation-based tuning/selection or later refit.** Validation is diagnostic; the unchanged August model scores holdout. October 31 noon is only a holdout readiness check, not a new fit.
- Identical eligible comparator rows; separate common complete-day masks for daily metrics. Central days can have 23/25 hours; MISO fixed EST days have 24. Use earliest UTC interval for peak ties and elapsed UTC timing errors.

Persist ModelRun, Prediction and AvailabilityCheck, exact configuration/input revisions, coefficients, row/day eligibility and rejection reasons. Report MAE/WAPE, daily peak magnitude error, error at actual peak and timing error, with null zero-denominator WAPE. Retain results if OLS loses to baseline. Explain source revisions, failed gates and boundary/sample losses.

**Verification (future):** `python manage.py test gridforecast.tests.test_availability gridforecast.tests.test_modeling gridforecast.tests.test_time`; write prototype/reports/model_evaluation.md and show qualified DB-backed results in Django.

**Exit:** reproducible fixed-fit baseline/OLS comparison labeled **retrospective under availability assumptions**. No as-issued or operational superiority claims.

### Phase 5 — Persistent final startup and delivery

Under a concrete approved task plan, implement approved [ADR-0021](decisions/pr-phase0-design/0021-persistent-reviewer-startup.md): **python manage.py review_demo** performs initial full-study migration/import/validation/analysis/preparation, then serves locally. Matching subsequent launches reuse the SQLite/results fingerprint with no ingestion, recomputation or training. Incomplete/stale/corrupt state stops clearly, with no implicit sample fallback, deletion or source refresh.

**Required acceptance:** fresh clone on a **separate environment**, using only repository files/documented dependencies; cold full-data startup and the exact presentation snapshot/configuration identity; stop/relaunch and verify unchanged import/model/analysis run identities and predictions without import/fit calls. Record environment, durations and exact commands/results. A same-machine fresh clone alone does not fulfill this requested check; if unavailable, report separate-environment verification incomplete.

Run the full appropriate suite and manual browser trace; verify validated filters, escaped output, safe local settings and staged-secret checks. Maintain prototype/README.md with Python version, setup, one-command startup, full-data/provenance/terms/transforms, cold/warm behavior, source rebuild/revision limits and AI-use disclosure.

Finish all course artifacts at the announcement's exact paths: root navigation; portfolio/BIO.md, inventory/README.md and four final area README appraisals with cited artifacts; approved proposal/diagram/consultation response; prototype README/requirements/data or retrieval tools; deliverables/synthesis-paper.pdf or .md (**5–10 pages**), slides.pptx, and video.mp4 or video-link.md (**5–15 minutes**, accessible without login). Student authors thesis/outline before paper drafting. Ground the one-year/CN projection in actual prototype evidence and personal strengths/weaknesses.

Inspect each required GitHub path/link and repository/history privacy issues in an authorized task. The November 9 Excel lock file was already removed in commit 2f81460; propose the correct ~$*.xlsx ignore rule separately. Any portfolio moves/consolidation/duplicate deletion or history remediation needs an explicit inventory/approval; never edit feedback or the instructor's deadline confirmation.

**Exit:** full-data reviewer path and all deliverables verified, or outstanding limitations explicitly reported. Reserve paper/video/portfolio time before prototype polish.

## 6. Acceptance checks and human comprehension

| Area | Required evidence |
|---|---|
| Ingest/time | Repeat import stable; hashes/lineage; hour-ending to start; source UTC-year edges; Central DST/fixed EST; conflicts retained |
| Data management | Selected logical keys/candidate revision identity; no multiplied joins; missing ≠ zero; meaningful negative flows/partial sums; 26,280 expected spine |
| Weather | Actual report time, units/QC/tie rules, primary minimums/weights, station/proxy coverage and backup sensitivity kept distinct |
| Analytics | Hand-checked errors, denominators/common masks, zero WAPE denominator, boundary masks, complete local days/peak ties |
| Availability/modeling | Every feature constituent ≤ own origin; training label ≤ frozen fit cutoff; one August fit; no validation tuning; training-only preprocessing |
| Final startup | Fresh separate-environment cold full-data preparation, same presentation snapshot, warm reuse without import/fit, explicit invalid-state errors |
| Student ownership | Code-grounded Django guide; reviewed source/ORM/request trace; student-rerun checks and a practical change; contemporaneous AI log |

Update prototype/docs/DJANGO_GUIDE.md whenever relevant code changes. After each phase, ask the student about the actual models/migrations/queries/request cycle/settings/templates/commands and a practical modification; do not supply answers before the attempt. Log the actual attempts and checks. Generated explanations or unanswered questions do not establish understanding.

Every AI use/session produces a contemporaneous root AI_LOG.md entry naming tools/models, task/output, changed files, decisions, developer-kept/rejected/modified changes and actual verification. README AI use summarizes and links it. PRs include relevant entries and governing ADRs (or explain why none are new).

## 7. Review and Git protocol

Before staging/commit show status, relevant full diffs, actual check results and proposed contents; use named files/hunks and let the student inspect git diff --staged. Commit/push only when explicitly authorized, on feature branches, after relevant checks pass. Use small atomic imperative commits. PRs remain drafts with purpose, ADRs, actual tests, risks and AI contributions; only the student approves/marks ready/merges.

Do not force-push, reset hard, clean/delete data/branches, rewrite shared history, alter settings, publish/deploy, add services or modify instructor files without explicit authorization. Stop on new undocumented decisions, conflicting requirements or failed checks, resolve transparently, and never claim an unperformed test or review.

## 8. Next small decision

The verified [B2 package/import increment](PHASE1_NOAA_IMPORT_PLAN.md#increment-b2--build-and-import-the-authentic-development-package) is merged in local main as `d2fa146`, PR #15. The developer approved [ADRs 0035/0036](decisions/pr-phase1-weather-selection/README.md), the [W3 implementation plan](PHASE1_WEATHER_SELECTION_PLAN.md) and increment A. A verification and the scoped developer practical/restored passing rerun are recorded. Full generated-diff and actual report inspection are confirmed. The inspected report is authorized and applied; exact replay adds no decisions. B's versioned mappings and hourly proxies under Approved ADR-0036 are now implemented and verified through ordinary source-to-proxy preparation/reuse. Full B generated-diff inspection is confirmed; full/staged B inspection and atomic commit/push authorization are confirmed; after publication, next is a concrete paired-error/AnalysisRun task and Django delivery; the scoped B practical/restored passing rerun are recorded. Existing W1/W2 approvals remain settled; Phase 1 is incomplete until meaningful analysis is displayed through Django.

Task B's full/staged diff review and explicit commit/push authorization are recorded alongside scoped student answers, the deliberate fixture failure and restored passing combined rerun; no further fixture edit is requested. [Its plan](PHASE1_PROVENANCE_PLAN.md) and ADRs 0022/0023 are already approved; do not request those approvals again. The student confirmed staged inspection; commit/push are authorized, while draft-PR publication needs separate direction. Task C's selection/numeric-storage ADRs and concrete plan are now approved and implemented; its full/staged inspection and explicit commit/push/draft PR authorization are recorded. Task A is merged in local history; its exercise/review/publication evidence does not imply understanding of later components. Full-study packaging, ingestion/modeling and persistent reviewer startup remain later work, with their data-quality/vintage caveats unchanged.
