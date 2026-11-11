# GridForecast — Approved Phase 0 Design

**Status:** Phase 0 design/planning complete. The developer approved all 21 ADRs on November 11, 2026; ADR-0015 is now Superseded by ADR-0021. Closeout commit/push/draft-PR review is authorized. Application implementation awaits the next concrete task plan.

**Prepared:** October 31, 2026. **Revised:** November 11, 2026.

**Scope:** Local Django decision support for retrospective forecast reliability across SWPP (SPP), MISO, and ERCO (ERCOT), using 2025 official electricity records and NOAA temperature proxies, plus a separately qualified regression experiment. Preserve the existing architecture, database design, ingestion path, and forecasting safeguards.

## 1. Governing evidence and approval status

Read together:

- [Agent instructions](../../AGENTS.md), including mandatory ADR approval, per-session logging, Django simplicity, the code-grounded guide, and student comprehension checks.
- [Existing implementation plan](IMPLEMENTATION_PLAN.md).
- [Proposal](../../proposal/proposal.md), [diagram](../../proposal/diagram.svg), and [October 31 consultation response](../../proposal/consultation-response.md). The actual filename uses a hyphen, not `consultation_response.md`.
- [October 27 instructor feedback](../../feedback/proposal.md), retained as historical conditional approval.
- [Final-project announcement](project_expectations.md), supplied locally by the developer.
- The approval message supplied by the developer as November 9, transcribed below. Its text was independently matched to the instructor-authored [November 7 addendum on origin/main](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/blob/e04adce05a901a2d427977b63c88d82e2c44c31e/feedback/proposal-addendum-2026-11-07.md). The source dates differ; the scope/approval text matches. No instructor file was changed.
- October 27 external feasibility evidence, with the limits in section 2.

### November 9 approval, supplied by the developer

> Jake,
>
> I approve your proposal. You may begin the build.
>
> My October 27 note made the greenlight depend on questions 1, 2, and 3, and your response of October 31 answers all three. GridForecast now covers SPP, MISO, and ERCOT for 2025, and DM joins four record types to demand: published forecasts, generation by fuel, interchange, and NOAA weather. The analyst uses GridForecast to see where, and under what conditions, the published forecasts have missed most. Your regression states its inputs, excludes the published forecasts, and checks each input against the forecast origin. You also answered questions 4 and 5.
>
> If the regression does not beat the seasonal naive or moving-average baseline, report that result, as your response says you will. At the debrief I will ask you to explain and change parts of the Django code that Codex helps you write, so keep the small commits and pull requests you described. Remove `BA/work/~$Red_River_Data.xlsx` from the repository; it is a temporary lock file that Excel creates while a workbook is open.

This satisfies the earlier instructor gate and approves the consultation's multi-authority retrospective purpose. **No further instructor confirmation of questions 1–3 is pending.** The developer separately approved all 21 technical ADRs on November 11. Neither approval establishes historical vintages or turns failed data-quality gates into passes.

### Historical authority conflicts resolved in closeout

| Earlier wording | Current authority / disposition |
|---|---|
| Conditional project greenlight | Instructor approval is tracked on origin/main in the November 7 addendum and matches the developer-supplied November 9 message. AGENTS.md and the roadmap now reflect full greenlight. |
| SPP-only prospective proposal/diagram | The approved consultation scope is three-authority retrospective reliability plus a qualified regression benchmark. Preserve the historical proposal/diagram; README and design explain the difference. |
| November 25 deadline | The announcement's November 29 default and conditional alternatives govern; section 11 preserves all dates. No selected alternative or confirmation is inferred. |
| Root docs/IMPLEMENTATION_PLAN.md path and flat ADRs | Roadmap remains prototype/docs/IMPLEMENTATION_PLAN.md. Approved ADR-0020's originating-PR organization is implemented under decisions/pr-phase0-design/ with indexes and global IDs. |
| Pending ADR conditions | All 21 decisions are explicitly approved. Preserve their bodies and developer responses as history; approval/supersession metadata and the current decision index govern. ADR-0021 supersedes ADR-0015. |

The developer authorized this closeout, commit, push and draft PR. Staged-diff student inspection remains required before committing. There is no application implementation, dependency installation, data packaging or merge in this Phase 0 change.

## 2. Evidence: verified findings, assumptions, and open limitations

### Evidence inspected in this session

The branch is `docs/phase0-design`. Before this task, AGENTS.md already had a developer modification adding the Django simplicity/understanding section, and project_expectations.md was untracked. Both are preserved. AI_LOG.md existed but was empty. The current prototype contains documentation; coursework Django code is under portfolio/SS/work/, not a GridForecast application.

External audit location (evidence inspected, **never a reviewer runtime dependency**):

```text
C:\Users\jquie\Documents\capstonePrelim\verification
```

Read the saved feasibility report, gate results, configuration, accounting checks, contract-fixture report, and offline reproducibility manifest. Recomputed SHA-256 for all **12** files in `manifests/offline_reproducibility.json`; all matched saved rerun hashes. This verifies integrity against the saved manifest, not source truth or a new numerical audit execution.

### Recorded October 27 feasibility results

These are saved audit findings, not tests of the future Django app and not freshly downloaded source results.

| Authority | Valid demand / 8,760 | Archived DF / 8,760 | Aggregate NG / 8,760 | Total interchange / 8,760 | Weather-proxy hours / 8,760 |
|---|---:|---:|---:|---:|---:|
| SWPP | 8,760 | 8,736 | 8,760 | 8,760 | 8,746 |
| MISO | 8,737 | 8,760 | 8,737 | 8,760 | 8,744 |
| ERCO | 8,712 | 8,712 | 8,712 | 8,712 | 8,743 |

The audit reports official bulk ingestion, three-authority identity/time mapping, raw-to-joined lineage, and a **26,280-row expected UTC spine** with no multiplied joins. It reports 217,641 fuel-generation and 178,778 neighboring-interchange observations, plus 13 inventoried primary/backup stations. These additional observations are not extra authority-hours. Full-family completeness **failed**. The saved synthetic contract-fixture report is test evidence, not observed source data; it was read, not rerun here.

### Assumptions and proposed policies, not verified source facts

- Grid interval end +48h and weather observation +24h are **assumed** availability delays. Preceding-local-day noon is the chosen prediction origin, not a recovered source publication timestamp.
- The 18°C heating/cooling base, equal primary-station weights, geographic representativeness, station/QC selection, eligibility gates, OLS form, baseline, and chronological split are approved project policies/modeling assumptions, not verified source facts.
- Archived published DF is a valid-target-hour series; its as-issued value and historical access at the chosen origin are not established.
- A full-data one-command startup, persistent SQLite/results, compatible dependency pins, and separate-environment verification remain implementation requirements. EIA/GHCNh distribution terms were inspected; a full-study compressed package was sized in memory, not created or verified as a deliverable.
- The audit fitted no regression. Feature eligibility and descriptive benchmark arithmetic do not prove regression skill or operational usefulness.

### Unresolved data quality and historical availability

| Limitation observed in saved audit evidence | Required treatment / unresolved question |
|---|---|
| SWPP bilateral series share a 738-hour terminal gap starting December 1, 2025, 06:00Z | Preserve missing values and per-series coverage. Cause/retirement is not established; do not substitute counterpart reporting views or invent zeros. |
| MISO–SIKE has only 24 / 5,131 eligible hours (0.47%) | Reporting omission versus reference/physical reporting difference remains unresolved. Absence does not prove the connection nonexistent. |
| ERCO December demand/DF coverage 93.55%, below the 95% monthly gate | Show dates and denominators. Full project approval does not make the gate pass; retain all three authorities with qualified samples. |
| ERCO December conditional regression eligibility 83.87%, below 90% | Disclose exclusions and sample selection. No exception or silent threshold relaxation is granted by this design. |
| ERCO UES fuel coverage 94.86%; Midland October station coverage 83.47% | Retain individual failures even where the regional composite exceeds its 98% gate. No undocumented retirement, station-outage cause, or backup repair. |
| MISO demand-generation-interchange median absolute residual 1,620 MW; SWPP maximum 10,663 MW | Diagnose/flag separately from forecast errors. Numeric completeness is not proof of physical accuracy; causes remain unverified. |
| Airport point observations and incomplete component sums | Disclose proxy geography, QC limitations, changing available-station composition, partial sums, and nonrandom missingness. Do not present composites as load-weighted BA weather. |
| Current archives may contain revisions; original issue/release histories not recovered | Label all model experiments **retrospective under availability assumptions**. No claim of as-issued historical backtesting, operational forecast improvement, or validated next-day alerting. |
| October 27 audit did not authenticate EIA; developer now reports authenticated API feasibility | Treat the older finding as historical and the newer claim as developer-reported. This session found no newer EIA run evidence in the supplied folder and made no authenticated call. Approved ADR-0003 compares viable API/bulk options on frozen-snapshot setup/reproducibility, not alleged API infeasibility. Bounded ISO samples remain insufficient to prove an annual replacement source. |
| Original source containers measured 853.64 MiB; full-study extraction sizing measured 21.62 MiB compressed | Approved ADR-0017 selects full-period three-authority/station extracts plus official-source rebuild tools. Final package locator/row/hash integrity and full cold/warm startup in a separate environment remain unverified. No dataset was copied here. |

Retain the original audit gates (ADR-0009); any coverage exception needs explicit recorded approval and must not be presented as passing the original gate. Instructor approval of the product scope and technical data feasibility are distinct.

## 3. Approved architecture

Use one Django project and one application, with clear Python module boundaries.

```mermaid
flowchart LR
    A[Official EIA / NOAA files] --> B[Management commands]
    B --> C[Provenance and validation]
    C --> D[(SQLite)]
    D --> E[Reliability and regression analysis]
    E --> D
    D --> F[Validated queries and Django views]
    F --> G[Templates and charts]
```

This preserves the required **SS → DM → BA → SS** path.

| Location under `prototype/` | Responsibility |
|---|---|
| `config/` | Django settings and project URLs |
| `gridforecast/models/` | Provenance, electricity, weather, and analysis models |
| `gridforecast/ingestion/` | Source parsing, timestamps, validation, import services |
| `gridforecast/analytics/` | Reliability metrics, feature construction, baselines, regression |
| `gridforecast/selectors.py` | Explicit database queries used by views |
| `gridforecast/management/commands/` | Reproducible import, validation, and analysis commands |
| `gridforecast/templates/` | Server-rendered pages |
| `gridforecast/tests/` | Database, ingestion, analytics, and response tests |
| `docs/`, `reports/` | Decisions, evidence, and reproducibility documentation |

Views validate filters and display database-backed results. Downloads, imports, and model fitting run through management commands. Matplotlib charts and Django templates are sufficient for the initial interface.

SQLite remains a local file, with the development server bound to localhost. PostgreSQL, multi-user access, TLS, monitoring, and deployment remain described CN extensions.

### Source path and dependencies

Use **official EIA six-month bulk CSVs**, supplemented by official BA workbooks for December 2024 history and UTC-year boundary records. The audit shows that CSV partitioning alone omits the first six target hours for SWPP/ERCO and five for MISO. NOAA GHCNh station-year files supply observed temperature proxies.

The existing audit provides reference behavior and fixtures. Adapt its parsing rules into small tested services instead of copying the entire reporting pipeline into Django.

Use the Python 3.12 stack specified in the governing documents. Approved supporting dependencies include `openpyxl` for the necessary workbooks and `tzdata` for Windows timezone support. Exact compatible pins require review/verification during runtime setup. Audit dependency pins are not automatically the application dependency set.

## 4. Approved database design

Separate source evidence, observations, and analytical results. Each model has a surrogate primary key plus the natural uniqueness rules below. Names are proposed; implementation details remain subject to review.

| Model or family | Logical key and essential contents |
|---|---|
| `Authority` | Unique code; name; operating-clock convention |
| `AuthorityHour` | Unique authority + UTC interval start; expected target spine, independent of observation availability |
| `SourceArtifact` | Source URL, retrieval time, SHA-256, size, product, raw-file location, timestamp convention |
| `ImportRun` | Artifact, parser/configuration version, status, counts, validation results |
| `SourceRecord` | Artifact row/cell or sheet locator; original labels and values; import lineage |
| `SeriesDefinition` | Record family, reporter, fuel/counterparty where applicable, units, direction, documented eligibility dates |
| `DemandObservation` | Reporting authority + interval start; MW and source lineage |
| `PublishedForecastObservation` | Authority + target interval + product; archived forecast MW; issue time remains unknown unless evidenced |
| `AggregateGenerationObservation` | Authority + interval; aggregate net generation |
| `FuelGenerationObservation` | Authority + interval + fuel |
| `TotalInterchangeObservation` | Reporting authority + interval; signed aggregate interchange |
| `BilateralInterchangeObservation` | Reporting authority + counterparty + interval; original reporting perspective |
| `WeatherStation` / `WeatherObservation` | Station metadata; raw report identity includes station, observation time, report type, source code, and source-station ID |
| `WeatherProxyDefinition` / membership | Versioned station mapping, primary/backup roles, weights, minimum station count, QC rules |
| `StationHour` / `AuthorityWeatherHour` | Selected hourly station report and derived authority proxy; contributor lineage retained |
| `QualityIssue` / `SelectionDecision` | Missingness, conflicts, anomalies, exclusions, and explicit resolution history |
| `AnalysisRun` / `ModelRun` | Frozen input manifest, configuration, splits, versions, coefficients, and results |
| `Prediction` / `AvailabilityCheck` | Run + authority-hour + comparator; feature inputs, origin, assumed availability, eligibility, and rejection reason |

### Revisions and idempotency

Observation families retain immutable candidate revisions, with **at most one selected revision per logical key**. Reimporting identical bytes with the same transformation is idempotent.

Conflicting values are preserved and flagged. Unresolved conflicts are excluded from analysis. A later download does not silently replace a selected value. Analysis runs record their selected input revisions so results remain explainable after subsequent imports.

Missing observations remain missing. The 2025 target spine contains **26,280 expected authority-hours**, with December 2024 warm-up records counted separately. Fuel and neighbor observations do not increase the authority-hour count.

Only the models needed for each approved task should be implemented at that stage; the first slice does not require the entire schema. Approved [ADR-0005](decisions/pr-phase0-design/0005-relational-record-families.md) now distinguishes required first-slice models, cumulative full-prototype families/modeling tables, and deferred CN/vintage capabilities. Provenance, quality/selection history, fixed weather mapping and persisted reliability results are required in the first slice.

## 5. Approved data and time rules

1. **Time:** Preserve EIA's original UTC hour-ending label and subtract one hour for the canonical interval start. Use Central clock behavior for SWPP/ERCO and fixed UTC−05 for MISO. UTC keys preserve repeated fall hours.
2. **Joins:** Validate uniqueness before joining. Reduce fuel and neighbor series deliberately before joining the authority-hour spine.
3. **Weather:** Preserve the audited primary stations and QC policy. Require two of three primaries for SWPP/MISO and three of four for ERCO. Backups remain a separate sensitivity analysis. Retain actual observation timestamps and all contributing reports.
4. **Quality:** Retain negative values when meaningful, incomplete component sums, failed coverage gates, and accounting residuals. Coverage does not establish physical correctness.
5. **Availability:** Check every feature constituent against preceding-local-day noon, using the documented **assumed** delays of grid interval end +48 hours and weather observation +24 hours. Rolling windows and weather composites need constituent-level lineage.

Airport composites remain regional temperature proxies, not measured BA-wide exposure or historical weather forecasts. Current corrected archives do not establish historical publication times or vintages.

## 6. Analyst-facing behavior

The initial interface answers:

> Where and when have archived published forecasts been least reliable?

Provide authority/date/hour/season filters, actual-versus-archived-forecast charts, MAE, signed bias, WAPE, sample counts, and exclusions. Observed temperature regimes are explicitly retrospective. Quality and provenance details remain accessible beside affected results.

For fair comparisons:

- Distinguish each authority's available sample from an explicitly matched cross-authority sample.
- Use identical eligible observations for the comparators shown in each model comparison table.
- Report unavailable WAPE when its denominator is zero.
- Label published forecasts as currently archived values unless historical issue/vintage evidence is obtained.
- Present historical high-error conditions as retrospective findings, not validated prospective alerts.

## 7. Separate regression experiment

Use separate ordinary least-squares models per authority with these inputs:

- Hour and annual sine/cosine terms; weekday indicators.
- Demand at `t−168h`.
- Mean demand over the 24 intervals `t−191h…t−168h`.
- Gas and wind shares at `t−168h`, requiring positive aggregate generation.
- Signed total interchange at `t−168h`.
- Lagged heating/cooling terms using the fixed 18°C assumption.

The baseline is seasonal-naive demand at `t−168h`. This is an elapsed UTC lag and can differ from the same local hour across DST. Published forecasts are excluded from predictors.

### Splits and evaluation

Approved [ADR-0011](decisions/pr-phase0-design/0011-chronological-evaluation.md) specifies nominal UTC Jan–Aug training, Sep–Oct validation and Nov–Dec holdout. Fit each authority once as of August 31 local noon (17:00Z), then reuse unchanged coefficients/preprocessing. Validation is diagnostic only, with no tuning or refit. The latest eligible training label starts August 29 16:00Z, producing a 55-hour nominal training embargo per authority. First scored validation/holdout targets are September 1/November 1 05:00Z; omit the five leading UTC hours belonging to the prior local day. Each feature constituent obeys its target's own origin; preprocessing uses retained training rows only.

Report MAE, WAPE, daily peak magnitude error, forecast error at the actual peak, and peak timing error. Daily comparisons require complete eligible local days, including legitimate 23- and 25-hour Central days. Approved ADR-0011 selects the earliest UTC interval among tied maxima, with timing error measured in elapsed UTC hours. Keep common hourly/complete-day masks separate and report boundary/missingness losses.

All experiment results carry the label **“retrospective under availability assumptions.”** ERCO's December eligibility failure remains visible and requires an accepted exception before being treated as satisfying the planned coverage requirement. Preserve results if regression underperforms the baseline.

## 8. Mandatory ADR review and AI activity records

All 21 decisions were explicitly approved by the developer on November 11. Existing **Approved** labels mean developer-accepted decisions; they are preserved. ADR-0015 is Superseded by approved ADR-0021, whose full-data persistent startup contract now governs.

[Cross-PR index](decisions/README.md) · [Phase 0 PR index and review URL](decisions/pr-phase0-design/README.md)

| ADR | Current status | Decision |
|---|---|---|
| [ADR-0001](decisions/pr-phase0-design/0001-django-framework.md) | Approved | Use one Django application |
| [ADR-0002](decisions/pr-phase0-design/0002-sqlite-database.md) | Approved | Retain SQLite for the local prototype |
| [ADR-0003](decisions/pr-phase0-design/0003-eia-data-ingestion.md) | Approved | Use official bulk EIA files with bounded workbook supplements |
| [ADR-0004](decisions/pr-phase0-design/0004-forecasting-methodology.md) | Approved | Use separate per-authority multiple linear regression |
| [ADR-0005](decisions/pr-phase0-design/0005-relational-record-families.md) | Approved | Keep distinct record families and an independent hour spine |
| [ADR-0006](decisions/pr-phase0-design/0006-revisions-idempotency.md) | Approved | Preserve immutable candidates with explicit selection |
| [ADR-0007](decisions/pr-phase0-design/0007-time-conventions.md) | Approved | Use UTC interval-start identity and explicit operating clocks |
| [ADR-0008](decisions/pr-phase0-design/0008-noaa-weather-proxies.md) | Approved | Retain fixed primary-station temperature proxies |
| [ADR-0009](decisions/pr-phase0-design/0009-quality-gates.md) | Approved | Retain declared coverage gates and disclose exclusions |
| [ADR-0010](decisions/pr-phase0-design/0010-feature-availability.md) | Approved | Enforce a constituent-level assumed-availability ledger |
| [ADR-0011](decisions/pr-phase0-design/0011-chronological-evaluation.md) | Approved | Use chronological common-sample evaluation |
| [ADR-0012](decisions/pr-phase0-design/0012-reliability-interface.md) | Approved | Center the interface on retrospective forecast reliability |
| [ADR-0013](decisions/pr-phase0-design/0013-python-dependencies.md) | Approved | Retain the Python 3.12 dependency contract |
| [ADR-0014](decisions/pr-phase0-design/0014-local-security.md) | Approved | Keep the prototype local with controlled inputs |
| [ADR-0015](decisions/pr-phase0-design/0015-reviewer-startup.md) | Superseded by ADR-0021 | Provide one management command for reviewer startup |
| [ADR-0016](decisions/pr-phase0-design/0016-first-vertical-slice.md) | Approved | Complete a meaningful data-to-page slice before expansion |
| [ADR-0017](decisions/pr-phase0-design/0017-data-evidence-packaging.md) | Approved | Distribute a frozen full-study snapshot with source rebuild tools |
| [ADR-0018](decisions/pr-phase0-design/0018-review-governance.md) | Approved | Record technical approval and human comprehension separately |
| [ADR-0019](decisions/pr-phase0-design/0019-seasonal-naive-baseline.md) | Approved | Use an elapsed-168-hour seasonal-naive baseline |
| [ADR-0020](decisions/pr-phase0-design/0020-documentation-locations.md) | Approved | Organize ADRs by their originating pull request |
| [ADR-0021](decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) | Approved | Prepare full study once and reuse reviewer results |

Approved decision bodies and developer Response sections remain intact. Historical draft/conditional statements inside them are decision history, not reopened gates; current headers and supersession metadata govern. New substantive choices still need a globally numbered Proposed ADR and explicit approval before implementation. Keep one record in its originating PR folder and link it from later PRs instead of copying/moving it.

Exact dependency pins and the next concrete runtime file plan remain implementation preparation; approving ADR-0013's stack does not invent tested version numbers. The [proposed first runtime task](PHASE1_RUNTIME_PLAN.md) records the next file plan, acceptance checks and pin-review boundary.

[AI_LOG.md](../../AI_LOG.md) remains mandatory per AI use/session under AGENTS.md. Record date, tools/models, task/output, files, governing ADRs, developer-kept/rejected/modified work, actual checks and review outcomes contemporaneously. Every PR identifies relevant log entries and decisions; README AI-use disclosure summarizes and links the log.

Maintain prototype/docs/DJANGO_GUIDE.md as real code is added. After each implementation phase, ask the student to explain the affected code and attempt a practical change/debugging task before supplying answers; log actual attempts/results. This documentation closeout does not certify code comprehension or application behavior.

## 9. One-command review and the first complete slice

### Approved final reviewer startup contract — not implemented

The final application, presentation and professor's review use the **same complete available 2025 three-authority dataset**, all required electricity families and declared NOAA inputs, plus separate warm-up records. Approved [ADR-0017](decisions/pr-phase0-design/0017-data-evidence-packaging.md) selects committed full-study compressed source extracts/manifests plus official-source retrieval/extraction tools. Original source containers measure 853.64 MiB; in-memory extraction sizing measures 21.62 MiB compressed before final locator/manifests and package verification. This is a full-period scope extract, not a limited demo dataset.

After the README's explicit Python 3.12 environment and pinned-dependency installation steps, the approved interface is:

```console
python manage.py review_demo
```

Approved [ADR-0021](decisions/pr-phase0-design/0021-persistent-reviewer-startup.md) **supersedes ADR-0015**:

1. Cold preparation verifies the committed full-study snapshot, migrates SQLite, imports/validates all required data, persists quality/reliability and approved baseline/OLS results, and records a completed source/schema/transformation/configuration fingerprint before serving.
2. A matching warm launch reuses persisted observations, analytical runs, predictions and metrics. It performs **no reimport, reanalysis or retraining**.
3. Missing/mismatched evidence, stale configuration or incomplete preparation produces an actionable stop. No implicit deletion, new-vintage download or development-sample fallback.
4. Known source coverage failures remain visible with exclusions; completed preparation does not make failed gates pass. Invalid schema/hash/keys are different from disclosed missing source values.
5. The reviewer uses the presentation's full-data application and snapshot/configuration identity without an external directory, API key, prebuilt DB or network download at ordinary startup.

Original-source retrieval is an explicit reproduction/refresh operation. Changed upstream hashes stop exact reconstruction and identify a candidate new vintage; the frozen committed snapshot remains available for import. Final acceptance requires cold and warm startup from a fresh clone on a **separate environment**, with documented commands/durations/results. This approved contract is not implemented yet. No final package, startup or regression was implemented here.

### Development slice versus final delivery

Approved ADR-0016 still defines the first complete slice below. It proves integration early and remains an explicit development/test input. It does **not** replace the dataset selected by final reviewer startup.

### First authentic vertical slice

Use **SWPP UTC interval starts [2025-07-07T00:00Z, 2025-07-14T00:00Z)**, a spine of **168 expected intervals**, with demand, archived published forecasts, and NOAA observations from the fixed SWPP primary stations.

| Stage | Work and acceptance evidence |
|---|---|
| SS acquire | Read attributable official EIA/NOAA source extracts; preserve source labels, raw values, hashes, retrieval metadata, and source row/report locators. |
| DM validate/store | Normalize hour-ending labels, retain raw NOAA observation times, enforce family keys/revision rules, compute the minimum-station proxy, persist missingness/quality and lineage in SQLite. |
| BA analyze | Pair demand/DF on explicit eligible intervals; compute MAE, signed bias and WAPE with counts/exclusions, and show observed-temperature context. Persist run/input selection. Hand-check at least one paired error and aggregate. |
| SS deliver | A Django selector/view/template shows actual versus archived DF, computed errors, weather context, provenance, and caveats from the database. HTTP assertions and a manual browser trace verify the same values. |

The saved audit's demand anchor is **43,926 MW**, from `EIA930_BALANCE_2025_Jul_Dec.csv`, raw row locator `216567`, UTC ending `07/07/2025 1:00:00 AM`, canonical start `2025-07-07T00:00Z`. Verify that locator against the approved parent artifact/extract convention; do not invent the paired DF or weather values. Trace the record through parsing, ORM, paired-error calculation, persisted analysis, selector, view, and template. Use source-derived eligible counts; 168 expected hours is not a promise of 168 valid pairs.

**Justified milestone change:** replace the old demand-only summary as the first completed milestone with useful archived-forecast error analysis plus weather context. Demand-only import can remain an intermediate plumbing task. One authority/week proves integration only; expand later to all 2025 record families and authorities, then the separate regression. Neither the source path nor the architecture/schema/forecasting safeguards changes.

### Future small implementation tasks

Each task requires an objective, acceptance criteria, concrete file plan, risks, rejected alternatives, and explicit developer approval for changes spanning more than two files. Each remains a small review unit; do not implement the whole table as one change. Proposed commands below assume prototype/ and do **not** currently exist.

| Task/objective | Proposed file groups | Acceptance and future verification |
|---|---|---|
| Establish reviewed runtime | requirements.txt, manage.py, config/, app config, .env.example, README, root .gitignore | Reviewed pins resolve, migrations/check succeed, local artifacts excluded; `python -m pip check`; `python manage.py check`. |
| Import bounded electricity | Minimal provenance/demand/DF models and migration, ingestion service/command, tests | Source anchor, UTC start, keys, candidate conflicts, repeat-import stability; `python manage.py test gridforecast.tests.test_eia_import`. |
| Import bounded weather | Minimal station/report/proxy models, NOAA service/command, tests | Audited QC, timestamps, fixed minimum-station composite, lineage/missingness; `python manage.py test gridforecast.tests.test_weather`. |
| Complete BA-to-browser path | Metric/run service/models, selector, URL, view, template, tests | Hand-checked errors and DB-derived HTTP result with quality/provenance; `python manage.py test gridforecast.tests.test_slice`. |
| Complete final reviewer entry point | review_demo command, approved full-study snapshot/manifest, README, integration tests | First run prepares all required data/analysis; warm run reuses persisted SQLite/results without import/refit. Fresh clone in a separate environment; `python manage.py review_demo` (ADR-0021 approved; implementation pending). |
| Expand records in separate tasks | Family-specific model/migration/import/tests; quality reports | All authorities/year, aggregate/fuel generation and total/bilateral interchange remain distinct; denominator/joins/time tests; `python manage.py test gridforecast.tests.test_record_families gridforecast.tests.test_quality gridforecast.tests.test_time`. |
| Deliver three-authority reliability | Metric/filter services, templates, response tests | Available/matched samples, season/hour/weather breakdowns and caveats; `python manage.py test gridforecast.tests.test_reliability`. |
| Deliver separate regression | Availability/features/baseline/OLS/evaluation services and tests, model report | Cutoffs, training/tuning timing, chronological common samples, complete local days, honest baseline comparison; `python manage.py test gridforecast.tests.test_availability gridforecast.tests.test_modeling`. |
| Verify final delivery | README/navigation, trace/guide, reports and separately approved course artifacts | Clean-clone startup, `python manage.py test`, student practical review, required paths and paper/video limits checked. |

These are future acceptance commands, not evidence of implemented tests. Supplement automated checks with the source-to-screen walkthrough. Update the guide and AI log with each implementation change. Preserve schema/source/analysis decisions described in sections 3–7; no standalone notebook or detached dashboard substitutes for this path.

## 10. Repository cleanup and review boundaries

The November 9 request specifically identifies `BA/work/~$Red_River_Data.xlsx`. Neither it nor `portfolio/BA/work/~$Red_River_Data.xlsx` is tracked/present in the inspected checkout. Git history shows the earlier lock-file removal in commit `2f81460`; historical appearances are not evidence the current tree still contains it. No cleanup was performed in this session.

The existing ignore entry `~$.xlsx` is too narrow to match `~$Red_River_Data.xlsx`; propose a separately reviewed `~$*.xlsx` rule and verify it with `git check-ignore --no-index` before future staging. Do not delete genuine workbooks or rewrite history to hide a temporary file.

The announcement also requires final-path cleanup. The current tree still has portfolio/evolution-0/ rather than portfolio/inventory/, and area README files link to separate evolution.md appraisals. No BIO.md or deliverables are present in the inspected file inventory. Plan a **separate approved cleanup task** to:

- Inventory exact moves, content consolidation, duplicate/draft removals, and link repairs before editing; use git mv for approved moves, retaining one final appraisal per required README path.
- Preserve cited coursework artifacts and course-required locations. Check all appraisal feedback, inventory completeness, internal artifact copies, root navigation, and source citations.
- Review privacy/secrets in files and history, including the specific private-data issues already identified in feedback, without claiming this session performed that audit.
- Show proposed removals and get explicit human authorization before destructive cleanup. Never edit feedback/ or an instructor deadline-confirmation file; any history remediation is a separate authorized task.

Use feature branches and small atomic commits only after relevant checks and explicit authorization. This Phase 0 closeout is authorized for commit, push and a draft PR after the student inspects the staged diff. The PR identifies governing ADRs, actual checks, caveats, AI contributions and inherited branch commits. No merge, PR-ready marking or approval on the student's behalf is authorized.

## 11. Final submission dates and deliverable paths

Source: the supplied [final-project announcement](project_expectations.md). All times are **Central**. No selected alternative or instructor confirmation is inferred.

| Event/option | Final commit / action deadline | Closeout window |
|---|---|---|
| Choose posted, early, or late | Email the instructor by **November 15, 2026, 11:59 p.m.** even if keeping the default | Instructor reply and instructor-created repository confirmation file record the choice. No email is sent by this task. |
| Posted default | **Sunday, November 29, 2026, 11:59 p.m.** | **December 1–4**; no November 30 closeouts |
| Early, only after instructor approval | **Sunday, November 22, 2026, 11:59 p.m.** | **November 23 noon–November 25 noon** |
| Late, only after instructor approval | **Sunday, December 6, 2026, 11:59 p.m.** | **December 7 noon–December 9 end of day**; no penalty for this approved option |
| Absolute limits | Nothing after **December 6, 11:59 p.m.** can be graded | No closeout after **December 9** |
| Scheduling | Calendly link announced by **November 14** | Book only after the final commit and within the confirmed option's window. |

If no choice email arrives by November 15, the announcement assigns November 29. A changed confirmed option needs a request before the confirmed due date; it is not automatic. Do not alter/delete the instructor's confirmation file.

Reserve time for **all** required paths, not just prototype polishing:

| Exact repository path | Required contents/check |
|---|---|
| README.md | Navigation to bio, inventory, four appraisals, proposal, runnable prototype, paper/slides/video; disclose approved scope changes and AI use here or in prototype README. |
| portfolio/BIO.md | Professional bio. |
| portfolio/inventory/README.md | Final Evolution 0 skills inventory, with cited work copied into the repository. |
| portfolio/BA/README.md | Final Data Analytics appraisal addressing feedback. |
| portfolio/DM/README.md | Final Data Mining and Management appraisal addressing feedback. |
| portfolio/SS/README.md | Final Systems Development appraisal addressing feedback. |
| portfolio/CN/README.md | Final Networking and Cybersecurity appraisal addressing feedback. |
| proposal/proposal.md | Approved/revised proposal; explain later implementation differences in READMEs. |
| proposal/diagram.png or proposal/diagram.svg | Project drawing. |
| proposal/consultation-response.md | Answers to numbered consultation questions. |
| prototype/README.md | Clean-clone prerequisites, one-command startup, integrated areas and what breaks without each, data/provenance/terms/transforms, limitations, approvals, AI use. |
| prototype/requirements.txt | Compatible reviewed pinned dependencies. |
| prototype/data/ | Lawful attributed data or official retrieval script; identify synthetic test data separately. |
| deliverables/synthesis-paper.pdf or deliverables/synthesis-paper.md | **5–10 pages**; student-authored thesis/outline, four-area argument grounded in portfolio/prototype evidence, one-year projection including CN. |
| deliverables/slides.pptx | Presentation slides. |
| deliverables/video.mp4 or deliverables/video-link.md | **5–15 minute** self-narrated demonstration/projection; link opens without login. Voiceover-only exception discussed with instructor before recording. |
| AI_LOG.md | Additional repository-mandated contemporaneous AI log linked from AI-use disclosure and relevant PRs. |

The closeout is **30 minutes**: roughly two-minute synthesis opening, README startup and live run (possibly ≥5 minutes), source-to-screen/code-change/paper-evidence questions, and strongest point/first limitation. Practice using the actual repository and log the questions, student attempts, changes, and verification.

Before final commit: open every required path on GitHub; follow root README links; clone into a new folder and start from prototype/README.md; review whole-history privacy/credential issues in an appropriately authorized task. The one-year system is a credible projection supported by demonstrated prototype behavior; CN remains described rather than implemented this term. Missing artifacts or out-of-range paper/video lengths take priority over UI polish.

## 12. Phase 0 closeout, verification and next task

The developer approved the complete design and all 21 ADRs, then authorized documentation/organization closeout, commit/push and a draft PR. AGENTS.md and the roadmap are synchronized; originating-PR folders/indexes, navigation, and the Excel lock-file ignore correction are included. [The Phase 0 PR folder](decisions/pr-phase0-design/README.md) records the actual review URL.

Verification and AI contributions are recorded in [AI_LOG.md](../../AI_LOG.md). Relevant checks include preserved approved bodies/Responses, 21 global IDs and supersession, links/indexes, temporal-cutoff arithmetic, ignore behavior, whitespace and the staged file/size/secret review. Earlier saved-output hash and in-memory compression checks remain feasibility evidence, not a reconstructed data package or an application test.

No GridForecast code, migrations, dependencies, dataset package, model fitting, startup or separate-environment run exists yet. Prior coursework relocations on this branch are inherited work; their contents were not changed by closeout. Portfolio privacy/history checks, final inventory/appraisal consolidation, bio and deliverables remain explicitly scheduled course work.

**Phase 0 exit:** instructor greenlight and technical design decisions are complete. The authorized closeout is delivered through the draft PR review boundary; the student retains merge authority. Application implementation begins only after approval of the next concrete task plan.

**Next small decision:** review [PHASE1_RUNTIME_PLAN.md](PHASE1_RUNTIME_PLAN.md), including exact dependency-pin review and the first runtime file/check plan. Deadline choice remains a separate November 15 course action.
