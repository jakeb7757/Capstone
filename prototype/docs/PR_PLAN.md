# GridForecast Consolidated PR and Recovery Plan

**Last updated:** 2026-11-23 (PR #45 merged on `main` at `77ff11e`; refreshing prototype documentation on `docs/prototype-readme-refresh`)
**Hard submission deadline:** Sunday, November 29, 2026, 11:59 p.m. Central
**Code-freeze checkpoint:** Wednesday, November 25, 2026 (buffer before Thanksgiving Day, Nov 26, and academic deliverable completion)

This document preserves the consolidated PR roadmap and schedule in version-controlled documentation so architectural scope, ADR boundaries, and critical-path priorities remain intact across sessions. See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [project_expectations.md](project_expectations.md), and [decisions/README.md](decisions/README.md) for governing history.

---

## 1. Guiding Constraints & Developer-Approved Strategy

1. **Benchmarks remain estimates until measured:** Never claim unmeasured database sizes, RAM usage, or execution timings. Measure every full-study addition on a disposable SQLite database using `--settings=config.study_settings`.
   - *Measured baseline after PR #37 (6 EIA cohorts, 310,402 `SourceRecord`, 543,685 `SelectionDecision`):* cold build `212.432s` (`261.086s` with `--inspect`), warm replay `86.930s`, SQLite `823,140,352` bytes (`785.01 MiB`), peak working set `737.4 MiB`, byte-identical replay.
   - *Measured baseline after PR #39 / #40 (complete EIA + 13-station NOAA cohort + read-only ADR-0009 audit on `1,195.32 MiB` SQLite with real inner-child Python peak RSS):* `apply_eia_study_selection` `142.762s` (`731.12 MiB` RSS), `import_noaa_study` `33.268s` (`483.97 MiB` RSS), `apply_noaa_study_selection` `146.425s` (`2,062.49 MiB` RSS), `build_study_weather_proxies` `156.675s` (`1,698.59 MiB` RSS), and `generate_study_quality_report` `13.300s` write / `10.313s` warm (`216.99 MiB` RSS) with bit-for-bit identical SQLite and deterministic Markdown (`all_gates_passed: false`, `16` failed gates, `65` gaps `>24h`).
   - *Measured baseline after PR #41 (`analyze_study_reliability` across 3 authorities / `26,280` `AnalysisHour` rows on `1,203.39 MiB` SQLite, `+8.00 MiB` added):* cold build `19.448s` (`174.06 MiB` inner-child RSS), warm replay `15.218s` (`166.95 MiB` RSS, `reused: true`), `--verify-only` `14.217s` (`166.65 MiB` RSS), bit-for-bit identical SQLite; fast watermarked verification `429.75 ms`, unfiltered 26,280-row query `802.92 ms`, filtered query `16.69 ms`.
   - *Measured baseline after PR #44 (`run_study_modeling` across 3 authorities / `26,280` `AvailabilityCheck` + `17,182` `Prediction` rows on `973.91 MiB` modeling-cohort SQLite, `+30.32 MiB` added):* cold build `21.603s` (`366.50 MiB` inner-child RSS), warm replay `18.789s` (`367.45 MiB` RSS, `reused: true`), `--verify-only` `17.885s` (`365.92 MiB` RSS), bit-for-bit identical SQLite; fast watermarked verification `260.53 ms`, `/models/` HTTP `200` `532.60 ms`.
   - *Measured baseline after PR #45 (clean-clone Windows `review_demo` end-to-end on `db.study.sqlite3`):* cold 12-stage build `750.352s` wall-clock (`748,158 ms` internal) producing `1,293,799,424` bytes (`1,233.86 MiB`) SQLite (`Authority=3`, `AuthorityHour=28,512`, `AnalysisHour=26,280`, `AvailabilityCheck=26,280`, `Prediction=17,182`, `PreparationState=1`, `16` failed gates, `65` `>24h` gaps); warm fingerprint verification **`747–943 ms`** (`2.654s` warm relaunch wall-clock / `3.776s` post-cold wall-clock including Python/Django/scikit-learn imports, `reused: true`, bit-for-bit identical SQLite); `--verify-only` `785 ms` (`2.764s` wall-clock); live loopback HTTP `200` across `/`, `/charts/*.png`, `/trace/`, `/trace/SWPP/2025-07-07T00:00:00Z/`, and `/models/`.
2. **Preserve 5-state selection semantics:** Keep `proposed_selection`, `reported_blank` / `excluded`, `absent_source_hour`, `rejected_candidate`, and `unreviewed_or_blocked` distinct in compact manifests and streaming verifiers. Never auto-select silently during import.
3. **Preserve full source-byte traceability:** When projecting SQLite `SourceRecord.raw_payload` for scale (TI 7-column projection, NOAA 13-column projection), store exact `raw_row_sha256` / `raw_sha256` and original row/cell locators pointing back to compressed full-column frozen extracts, and preserve all immutability and selection-staleness tests.
4. **Consolidate capability PRs without weakening governance:** Bundle related implementation, migrations, tests, README/[DJANGO_GUIDE.md](DJANGO_GUIDE.md) updates, and contemporaneous [AI_LOG.md](../../AI_LOG.md) entries into cohesive capability PRs. Eliminate redundant standalone plan files, separate post-PR log commits, and redundant ceremony while preserving required working-diff/staged-diff review, explicit commit/push/PR authorization, and phase-level student comprehension checks.
5. **Prioritize complete end-to-end scope over optional UI polish:** Build only the minimum complete implementation needed to satisfy every instructor-approved functional, analytical, provenance, and `review_demo` reproducibility requirement. Never silently remove or weaken an approved requirement.
6. **Run academic deliverables in parallel with engineering:** Do not defer portfolio privacy cleanup, appraisal revisions, thesis/outline drafting, slides, or video prep past Nov 25–26.

---

## 2. Consolidated ADR Sequence (Phase 2 Completion → Phase 5)

| ADR | Status | Governs | Scope Summary |
|---|---|---|---|
| [ADR-0055](decisions/pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md) | **Approved** (PR #37) | PR #37 | Compact frozen-snapshot `review_approvals.json`, streaming 5-state EIA selection verifier, and annual TI/BI imports. |
| [ADR-0056](decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md) | **Approved** (PR #38–#39) | PR #38, PR #39 | Bounded 10-station HOMR acquisition, frozen 13-station 2024–2025 NOAA package, 13-field `import_noaa_study`, migration `0017` ERCO 4-primary/min-3 constraint, compact weather selection, and 3-authority proxy runs. |
| [ADR-0057](decisions/pr-phase3-study-reliability-engine/0057-full-study-reliability-analysis-and-dashboard.md) | **Approved** (PR #41–#42) | PR #41, PR #42 | Phase 3 persisted full-year 3-authority reliability analysis (`AnalysisRun` + normalized `AnalysisHour`), validated filters, server-rendered Matplotlib charts, and record trace UI. |
| [ADR-0058](decisions/pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md) | **Approved** (PR #43–#44) | PR #43, PR #44 | Phase 4 `ModelRun`/`Prediction`/`AvailabilityCheck`, 48h grid / 24h weather availability ledger, Aug 31 17:00Z single-fit OLS + 55h embargo, 168h seasonal-naive baseline, peak metrics, and `/models/` view. |
| [ADR-0059](decisions/pr-phase5-review-demo/0059-persistent-review-demo-startup.md) | **Approved** (PR #45) | PR #45 | Phase 5 `python manage.py review_demo` zero-flag study startup, `PreparationState` fingerprint, cold 12-stage prep, `<1s` warm fingerprint verification, and invalid-state diagnostics. |

*(PR #40 executes already-approved [ADR-0009](decisions/pr-phase0-design/0009-quality-gates.md) quality gates and does not require a new ADR unless an unforeseen gate ambiguity requires a decision.)*

---

## 3. Capability PR Roadmap (PR #37 – PR #48)

### Phase 2 — Full-Study Inputs & Quality (PR #37 – PR #40)

| PR | Branch | Status | Governing ADR | Concrete Deliverables & Scope |
|---|---|---|---|---|
| **PR #37** | `feat/phase2-eia-study-selection-interchange` | **Merged** (`4482fe1`) | ADR-0055 | Annual TI & BI importers/verifiers (`28,464` TI numeric + `48` ERCO blanks; `194,402` BI numeric + `16,943` blanks + `7,247` pre-June `SIKE` absent hours), streaming 5-state approval verifier (`apply_eia_study_selection`), committed [review_approvals.json](../data/study/review_approvals.json) (`543,685` EIA selections), tests, docs, benchmark. |
| **PR #38** | `feat/phase2-noaa-study-package-import` | **Merged** (`9e4ebf2`) | Approved ADR-0056 | Bounded 10-station official HOMR recovery (pairing with 3 Nov 17 HOMR files and 26 verified 2024/2025 PSVs), frozen offline package in `prototype/data/study/noaa-2025/` (`13.13 MiB` gzipped full-header extracts + locators + HOMRs), `build_noaa_study` / `verify_noaa_study`, `import_noaa_study` (13-field `raw_payload` + `raw_sha256` + batched inserts), tests, docs, disposable SQLite benchmark. |
| **PR #39** | `feat/phase2-noaa-study-selection-proxies` | **Merged** (`5c1e27c`) | Approved ADR-0056 | Schema migration `0017` lifting `AuthorityWeatherHour` constraints for ERCO 4-primary/min-3 (`contributor_count <= 4`, `minimum_stations` check in `clean()`), compact annual weather selection (`apply_noaa_study_selection` + `123,552`-slot `"noaa_weather"` entry in `review_approvals.json`), 3-authority `build_study_weather_proxies` (`SWPP` `9,490/9,504`, `MISO` `9,483/9,504`, `ERCO` `9,487/9,504`, backups excluded), tests, docs, benchmark. |
| **PR #40** | `feat/phase2-study-quality-report` | **Merged** (`e388708`) | ADR-0009 (+ 0005, 0007, 0008, 0050–0056) | Read-only full-study quality, `>24h` continuous gap inventory, `D - (NG - TI)` accounting residual, partial fuel/bilateral sum, and backup-station (`KAMA`/`KIND`/`KAUS`) sensitivity service ([quality.py](../gridforecast/quality.py)) + `generate_study_quality_report`; `test_quality`, `test_record_families`, `test_time`; committed [ingestion_summary.md](../reports/ingestion_summary.md) reconciling all `26,280` 2025 target & `2,232` warm-up hours (`16` failed gates, `65` gaps `>24h`), synced docs, and `AI_LOG.md`. **Phase 2 complete.** |

### Phase 3 — Three-Authority Reliability Dashboard (PR #41 – PR #42)

| PR | Branch | Status | Governing ADR | Concrete Deliverables & Scope |
|---|---|---|---|---|
| **PR #41** | `feat/phase3-study-reliability-engine` | **Merged** (`e092df3`) | Approved ADR-0057 | Persisted full-year 2025 reliability analysis across SWPP, MISO, ERCO (`AnalysisRun` + `26,280` normalized immutable `AnalysisHour` rows via migration `0018_analysis_hour`, [study_reliability.py](../gridforecast/study_reliability.py), `analyze_study_reliability`): exact MAE/signed bias/WAPE (`None` on zero denominator), operating-clock DST/EST dimensions, `0°C`/`18°C` `temp_regime`, explicit per-authority available (`8,736`/`8,737`/`8,688`) vs. matched cross-authority UTC common hours (`8,641` paired / `8,619` weather-matched), `3` surfaced reliability/weather failed gates, `test_study_reliability` (`79/79` combined pass), disposable full-study benchmark (`19.448s` cold / `15.218s` warm / `429.75 ms` fast read), synced docs, and `AI_LOG.md`. |
| **PR #42** | `feat/phase3-analyst-dashboard` | **Merged** (`400e4f0`) | Approved ADR-0057 | Server-rendered Django `/` three-authority dashboard (`GRIDFORECAST_DASHBOARD_MODE="study"` in [study_settings.py](../config/study_settings.py) while keeping default `"slice"` intact) with strictly allow-listed GET filters (`authority`, `month`, `date_from`/`date_to`, `season`, `local_hour`, `temp_regime`, `sample_mode`), side-by-side available vs. UTC common-hour KPIs, server-rendered Matplotlib `Agg` PNG charts (`/charts/{monthly_error,diurnal_profile,temp_regime}.png`), `/trace/` single-hour source lineage UI + top-25 error links, visible ADR-0009 failed quality gates (`ERCO D/DF 2025-12`, `KMAF 2025-10`, plus `16`-gate full-audit disclosure) & caveats beside results, UI tests (`test_study_dashboard`), doc sync, and **Comprehension Check #1** (`AI_LOG.md`). **Phase 3 complete.** |

### Phase 4 — Fixed-Fit Lagged Regression & Baseline (PR #43 – PR #44)

| PR | Branch | Status | Governing ADR | Concrete Deliverables & Scope |
|---|---|---|---|---|
| **PR #43** | `feat/phase4-availability-and-features` | **Merged** (`db7dbb7`) | Approved ADR-0058 (+ ADR-0004, 0010, 0011) | `ModelRun`, `Prediction`, and `AvailabilityCheck` models + migration `0019_modeling`; constituent-level availability ledger (preceding-local-day noon origin: Central for SWPP/ERCO, fixed UTC−05 for MISO; grid interval end +48h, weather `observed_at_utc + 24h`); exact ADR-0004 17-feature builder (no DF, no target-hour covariates, no interpolation), unit tests (`test_availability`, `test_time`, `test_authority_spine`: `30/30` pass). |
| **PR #44** | `feat/phase4-regression-and-baseline` | **Merged** (`2e524e5`) | Approved ADR-0058 (+ ADR-0004, 0011, 0019) | Single OLS fit per authority as of `2025-08-31T17:00:00Z` (`55`h embargo, training-only `StandardScaler`, zero validation tuning/refit; `17,182` out-of-sample `Prediction` rows), elapsed-168h seasonal-naive baseline on identical masks (honestly reporting that seasonal-naive achieved lower MAE than OLS across all 3 authorities in both validation and holdout), complete-local-day peak metrics with earliest-tie UTC timing, ADR-0009 monthly `>=90%` conditional gates (flagging MISO `2025-08` `88.84%` and ERCO `2025-12` `83.87%`), committed [model_evaluation.md](../reports/model_evaluation.md), `/models/` Django view labeled **Retrospective under availability assumptions**, `test_modeling` (`59/59` combined pass), disposable benchmark (`21.603s` cold / `18.789s` warm / `260.53 ms` fast read / `532.60 ms` `/models/`), docs, and `AI_LOG.md`. **Phase 4 complete.** |

### Phase 5 & Academic Deliverables (PR #45 – PR #48)

| PR | Branch | Status | Governing ADR | Concrete Deliverables & Scope |
|---|---|---|---|---|
| **PR #45** | `feat/phase5-review-demo` | **Merged** (`77ff11e`) | Approved ADR-0059 (+ ADR-0021) | `python manage.py review_demo` targeting `config.study_settings` (`db.study.sqlite3`) without extra flags: cold start verifies frozen EIA+NOAA packages, migrates (`0020_preparation_state`), runs 12-stage idempotent full-study pipeline, persists `PreparationState` fingerprint, and serves `127.0.0.1:8000` (`--no-server`, `--verify-only`, `--prepare-new-run`, loopback `--addrport`); warm start verifies fingerprint in `747–943 ms` (`2.654s–3.776s` wall-clock) with zero reimport/refit and bit-identical SQLite; invalid/incomplete/stale/corrupt state stops cleanly; finalized [prototype/README.md](../README.md) & [DJANGO_GUIDE.md](DJANGO_GUIDE.md); full `gridforecast.tests` (`563` tests) + clean-clone Windows verification (`750.352s` cold, `1,233.86 MiB`, all 7 HTTP `200`). **Phase 5 & Code-Freeze Checkpoint.** |
| **PR #46** | `chore/portfolio-privacy-and-readme` | Planned | — | Remove tracked `portfolio/SS/work/6303-project-3b-django-jakeb7757/db.sqlite3`, redact `portfolio/CN/work/Shields Up and Nessus.pdf` (paired with off-repo privatization of personal repos `jakeb7757/6303` and `jakeb7757/6340`), copy cited Evolve excerpts, fix [portfolio/inventory/README.md](../../portfolio/inventory/README.md), consolidate/revise `portfolio/{BA,DM,SS,CN}/README.md` per `feedback/evolution-0..4.md`, create `portfolio/BIO.md`, and write root [README.md](../../README.md). |
| **PR #47** | `docs/synthesis-paper-and-slides` | Planned | — | Commit `deliverables/synthesis-paper.pdf` (or `.md`, **5–10 pages**, student-authored thesis & outline grounded in actual prototype metrics and the 1-year CN architectural projection) and `deliverables/slides.pptx`. |
| **PR #48** | `docs/final-video-and-verification` | Planned | — | Commit `deliverables/video-link.md` (or `.mp4`, **5–15 min** self-narrated walkthrough including live `review_demo` run and 1-year CN projection, verified accessible without login), log **Comprehension Check #2** (30-min mock closeout drill) in [AI_LOG.md](../../AI_LOG.md), and complete final GitHub path, relative-link, fresh-clone, and secret verification. |

---

## 4. Critical-Path Schedule (Nov 20 – Nov 29, 2026)

| Date | Target Milestones / PRs | Exit Criteria |
|---|---|---|
| **Fri Nov 20 (PM)** | PR #37 merged (`4482fe1`); branch PR #38, commit `PR_PLAN.md`, approve ADR-0056; inspect local NOAA caches. | PR #37 on `main`; ADR-0056 approved for PR #38 implementation. |
| **Sat Nov 21** | Approve ADR-0056; complete **PR #38** (10-station HOMR recovery, frozen `noaa-2025`, 13-field import) + **PR #39** (migration `0017`, weather selection, 3-authority proxies). | All 6 EIA families + 13 NOAA stations & 3-authority proxies verified in disposable SQLite. |
| **Sun Nov 22** | Complete **PR #40** (`ingestion_summary.md`, quality gates, residuals) + draft/approve ADR-0057 (Phase 3). **Phase 2 complete.** | All audit counts/gaps/residuals reconciled; Phase 3 ready. |
| **Mon Nov 23** | Complete **PR #41** (3-authority reliability engine) + **PR #42** (filtered `/` dashboard, Matplotlib charts, `/trace/`, caveats) + Comprehension Check #1. **Phase 3 complete.** | Multi-authority reliability dashboard & source trace working locally. |
| **Tue Nov 24** | Approve ADR-0058; complete **PR #43** (`ModelRun`/`Prediction`/`AvailabilityCheck`, 48h/24h ledger, features) + **PR #44** (Aug 31 OLS + baseline, peak metrics, `model_evaluation.md`, `/models/`). **Phase 4 complete.** | Reproducible regression vs. baseline results persisted & rendered. |
| **Wed Nov 25** | Approve ADR-0059; complete **PR #45** (`review_demo`, docs, fresh-clone Windows verification). **Prototype Code Freeze.** *(Parallel: start PR #46 privacy/portfolio cleanup.)* | Fresh-clone `review_demo` passes cold prep, <3s warm reuse, and full tests. |
| **Thu Nov 26** *(Thanksgiving)* | Light day / buffer: finish **PR #46** (portfolio/privacy cleanup, `BIO.md`, root `README.md`) + student authors synthesis paper thesis & outline. | Zero open portfolio feedback/privacy items; paper outline locked. |
| **Fri Nov 27** | Draft, verify page budget, and polish `deliverables/synthesis-paper.*` (5–10 pp) + `deliverables/slides.pptx` (**PR #47**). | Paper strictly within 5–10 pages; slides complete. |
| **Sat Nov 28** | Record self-narrated **5–15 min** demo video (`review_demo` live demo + 1-year CN projection), verify no-login playback, commit **PR #48** video link. | All deliverables present under `deliverables/` within limits. |
| **Sun Nov 29** *(Due 11:59 p.m.)* | Complete Comprehension Check #2 (30-min mock closeout & live code edit drill logged in [AI_LOG.md](../../AI_LOG.md)), fresh-clone rehearsal from [prototype/README.md](../README.md), and final link/secret verification. | Final PR merged well before 11:59 p.m. Central. |

---

## 5. Minimum Complete Scope Cutoffs & Explicit Risks

### Must-Have vs. Deferrable Polish
- **Defer/Cut if schedule tightens:** JS charting libraries, CSV download buttons, rendering 26,280 hourly rows in one HTML table, interactive backup-station UI toggle (report backup-station coverage/sensitivity in `ingestion_summary.md`), extra moving-average baseline beyond ADR-0019's 168h seasonal naive, residual scatter/QQ plots, and automated live upstream HTTP re-acquisition CLI (deterministic offline builders `build_eia_study` / `build_noaa_study` satisfy ADR-0017).
- **Hard Nov 22 Cutoff Trigger:** If Phase 2 (**PR #38–#40**) is not merged by Sunday night Nov 22, immediately lock Phases 3–4 views to clean HTML tables + 3 core Matplotlib charts so Nov 26–29 remains protected for paper, slides, video, and portfolio cleanup.

### Honest Disclosures & Risk Register
1. **10 Missing Station HOMR Responses:** Local caches already hold all 26 2024/2025 PSV files (`184,807` study rows) and 3 SWPP HOMR JSONs, leaving 10 official NCEI HOMR responses to retrieve under bounded ADR-0034-style acquisition in PR #38.
2. **Backup-Station Re-Modeling Floor:** Packaging/importing all 13 stations (`10` primary + `3` backup) and reporting backup coverage/sensitivity diagnostics in `ingestion_summary.md` is mandatory; full separate proxy/regression runs over backups are secondary if time is tight and would be disclosed honestly.
3. **Separate-OS Fresh-Clone Check (ADR-0021):** Clean-clone cold/warm `review_demo` verification on Windows is required; unless a clean macOS/Linux host is tested separately, cross-OS verification must be reported as unverified rather than claimed ([IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md#L164)).
4. **Git History for Legacy Privacy Files:** Removing/redacting the two portfolio files on `main` (PR #46) stops exposure at HEAD; rewriting historical commits requires instructor guidance and explicit developer authorization ([AGENTS.md](../../AGENTS.md)).
