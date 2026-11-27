# GridForecast: Evaluating Electricity Demand Forecast Reliability Across Disciplines

**Author:** Jake Burleson  
**Program:** MS Computer Information Systems & Business Analytics, West Texas A&M University  
**Date:** November 25, 2026

---

## 1. Introduction

Electricity demand forecasting underpins grid operations, resource planning, and bulk power reliability. Because electricity supply and demand must remain continuously balanced across the bulk power grid, regional operators rely on accurate forecasts as load fluctuates with temperature, time of day, weekday schedules, and seasons. Evaluating whether published forecasts are reliable requires more than loading one table into a chart. As I learned working in leadership at T-Mobile with Excel and Power BI ([Professional Bio](../portfolio/BIO.md)), operational numbers support decisions only when the underlying data is trustworthy and framed for the people using it. In power systems, evaluating forecast reliability demands acquiring multi-source grid and weather archives, validating missing or conflicting records, reconciling regional clocks, aligning observations without row duplication, and presenting transparent metrics alongside their limits.

GridForecast is a reproducible Django decision-support prototype built to answer *where, when, and under what historical conditions archived electricity demand forecasts have been least reliable*. Following my initial Southwest Power Pool proposal ([proposal.md](../proposal/proposal.md), [diagram.svg](../proposal/diagram.svg)), instructor consultation ([consultation-response.md](../proposal/consultation-response.md)), and greenlight ([proposal-addendum-2026-11-07.md](../feedback/proposal-addendum-2026-11-07.md)), the prototype spans all of **2025** across **Southwest Power Pool (`SWPP`)**, **Midcontinent Independent System Operator (`MISO`)**, and **Electric Reliability Council of Texas (`ERCO`)**. Using authentic **EIA-930** electricity and **NOAA** GHCNh weather archives, the Django web application delivers two capabilities: retrospective error analysis of archived published forecasts (`DF`) versus actual demand (`D`), and a separate multiple linear regression model benchmarked against a seasonal-naive baseline across a dashboard (`/`), charts (`/charts/*.png`), single-hour lineage (`/trace/`), and model evaluation (`/models/`).

GridForecast demonstrates how Software Systems, Data Management, and Business Analytics can be integrated to develop a reproducible electricity-demand forecasting and evaluation system. By combining validated historical data, transparent analytical methods, and a functioning Django application, the prototype establishes a foundation for investigating forecast reliability across three regional balancing authorities. Although its original regression models did not outperform a seasonal-naive baseline, the system demonstrates the ability to evaluate predictive performance and identify meaningful limitations. Building on these capabilities, a full GridForecast system developed over one year would integrate Computer Networking and Cybersecurity more extensively to support continuous data acquisition, improved forecasting methods, and secure access for utility analysts.

## 2. Defining the Four Areas of the Program

### 2.1 Software Systems (SS)

**Software Systems** is the practice of engineering modular code, execution pipelines, automated checks, and interfaces into reliable software that runs predictably for another user. In GridForecast, SS isolates ingestion and analytical workflows inside repeatable Django commands while keeping read-only web views decoupled from heavy processing; a single `review_demo` command prepares the database, verifies integrity, and serves the dashboard, stopping cleanly if inputs drift. My [SS Appraisal](../portfolio/SS/README.md) and [Skills Inventory](../portfolio/inventory/README.md) connect this design to [CIDM 6303 Django](../portfolio/SS/work/6303-project-3b-django-jakeb7757/) and [CIDM 6325 Evolve](../portfolio/SS/work/evolve/README.md), building on my Django strengths while addressing my weaknesses in independent coding and architectural tradeoff analysis.

### 2.2 Data Management (DM)

**Data Management** structures, validates, and preserves raw records so downstream analysis relies on traceable evidence rather than silent assumptions. In GridForecast, DM reconciles regional time conventions (`America/Chicago` daylight saving time for `SWPP` and `ERCO` versus fixed `UTC-05` for `MISO`), enforces natural keys and schema constraints, retains missing observations without interpolation, and keeps multi-row fuel, interchange, and weather records from multiplying demand rows during joins. This extends rule enforcement from [CIDM 6350 Project Deliverable 3](../portfolio/DM/work/Project%20Deliverable%203.pdf), SQL joins in [Homework 5](../portfolio/DM/work/Homework%205.pdf), and [CIDM 6355](../portfolio/DM/work/cidm6355/) ([DM Appraisal](../portfolio/DM/README.md)), moving beyond pre-cleaned classroom tables into provenance-tracked ETL governance.

### 2.3 Business Analytics (BA)

**Business Analytics** turns validated measurements into fair comparisons, interpretable metrics, and honest evaluations that inform decisions. In GridForecast, BA defines MAE, signed bias, WAPE, and peak error metrics; separates available paired hours from matched cross-authority UTC common hours; enforces preceding-day noon forecast-origin checks; and benchmarks lagged linear regression against a 168-hour seasonal-naive baseline on identical samples. These methods build on my Pandas/SQL prep ([SQL Notebook](../portfolio/BA/work/SQLNotebook.ipynb)), exploratory modeling ([Attrition Report](../portfolio/BA/work/AttritionReport.pdf), [Notebook](../portfolio/BA/work/AttritionReportNotebook.ipynb)), and dashboards ([Red River Dashboard](../portfolio/BA/work/RedRiverDashboard.pdf), [Data](../portfolio/BA/work/Red_River_Data.xlsx); [BA Appraisal](../portfolio/BA/README.md)), directly confronting my weakness in statistical modeling and open-ended scoping.

### 2.4 Computer Networking and Cybersecurity (CN)

**Computer Networking and Cybersecurity** protects confidentiality, integrity, and availability across hosts, networks, and application boundaries. In the prototype, CN contributes limited application-security and integrity safeguards—including local host restriction via `127.0.0.1` loopback binding, explicit `DJANGO_SECRET_KEY` configuration for cryptographic signing, SHA-256 integrity checks on source packages and database state, and GET allow-list input validation (returning HTTP `400` on invalid parameters). These safeguards do not constitute a complete production security architecture; multi-user authentication, TLS, segmented database access, and operational monitoring belong to the one-year projection. My [CN Appraisal](../portfolio/CN/README.md) links these controls to [Nmap discovery](../portfolio/CN/work/NMAP_assignment.docx.pdf), [Shields Up & Nessus](../portfolio/CN/work/Shields%20Up%20and%20Nessus.pdf), [CIDM 6340](../portfolio/CN/work/6340_Audit.pdf)/[6341 Audits](../portfolio/CN/work/6341_Audit.pdf), and [Contingency Planning](../portfolio/CN/work/Contingency%20Plan.pdf).

## 3. Integration of the Four Areas in GridForecast

The prototype demonstrates substantive integration of Software Systems, Data Management, and Business Analytics, with Computer Networking and Cybersecurity contributing local access and integrity controls. The full system will require deeper integration of CN to support secure, reliable access for multiple analysts.

### 3.1 Data Acquisition, Timekeeping, and Source Provenance

Data acquisition couples **SS**, **CN**, and **DM** (full command and architecture details live in [prototype/README.md](../prototype/README.md), [DJANGO_GUIDE.md](../prototype/docs/DJANGO_GUIDE.md), and the [ADR Index](../prototype/docs/decisions/README.md)). Official EIA-930 electricity archives and NOAA GHCNh weather records are frozen into offline packages ([eia-2025](../prototype/data/study/eia-2025/README.md), [noaa-2025](../prototype/data/study/noaa-2025/README.md)). **SS** runs deterministic verification and idempotent imports, halting if **CN**'s SHA-256 checks detect altered bytes.

**DM** then secures two foundational guarantees. First, **handling regional time differences and daylight saving time**, EIA UTC hour-ending labels shift to canonical UTC interval starts on an independent authority-hour spine, preserving `America/Chicago` 23-hour and 25-hour DST transitions (`SWPP`/`ERCO`) alongside `MISO`'s fixed `UTC-05` convention so diurnal comparisons never collide. Second, **preserving source records and selection decisions**, raw records retain URLs, hashes, and original file locators, while explicit selection tracking against [review_approvals.json](../prototype/data/study/review_approvals.json) documents selected, blank, and absent hours without silent interpolation.

### 3.2 Preventing Join Duplication and Analytical Alignment

Next, **DM** and **BA** protect analytical validity. Because fuel generation, bilateral interchange, and airport weather feeds contain multiple rows per authority-hour, DM keeps them keyed separately from the demand-and-forecast spine and aggregates reviewed primary stations (`>= 2/3` for `SWPP`/`MISO`, `>= 3/4` for `ERCO`) into regional composites so analytical joins never multiply demand rows.

On that unmultiplied base, **BA** builds consistent samples: reliability analysis separates per-authority **Available** paired hours from the **Cross-Authority UTC Common Hour** intersection, while modeling checks lagged grid (`+48h`) and weather (`+24h`) inputs against a preceding-day noon origin. **SS** executes a single August 31 fixed-fit `StandardScaler` and OLS model per authority (excluding `DF`, with a 55-hour embargo) and benchmarks it against a 168-hour seasonal-naive baseline on identical eligible masks across September–October validation and November–December holdout.

### 3.3 Application Delivery and Local Security Boundaries

Finally, **SS** surfaces persisted SQLite results through read-only Django routes (`/`, `/charts/<name>.png`, `/trace/`, `/models/`); warm `review_demo` launches verify database fingerprints before serving without re-importing or refitting. Analysts filter KPI cards and charts, trace high-error hours to source records in `/trace/`, and inspect quality gates beside affected metrics. Local **CN** safeguards guard these endpoints, restricting access to loopback and rejecting invalid parameters (`400`) or unverified database state (`503`).

### 3.4 Summary of the Integration

| Area | Receives | Does | Passes On |
| ---- | -------- | ---- | --------- |
| **SS** | EIA/NOAA packages, DM schemas, BA rules, GET requests | Verifies packages, orchestrates ingestion and modeling, renders Django views and charts | Verified inputs to DM; reproducible runs; `/trace/` and dashboards to analysts |
| **DM** | Raw EIA-930 and NOAA records from SS | Normalizes UTC starts and clocks, tracks provenance and selections, builds proxies, audits gates | Unmultiplied, time-aligned, provenance-linked SQLite data to BA and SS |
| **BA** | Validated, non-interpolated grid and weather series | Computes MAE/bias/WAPE/peak errors, aligns common hours, audits origin availability, benchmarks OLS | Persisted reliability tables, predictions, and honest model comparisons to SS |
| **CN** | Package/DB bytes, secrets, HTTP inputs *(Prototype)*; user traffic *(1-Year)* | *Prototype:* Local access, secret-key, GET allow-list, SHA-256 checks. *1-Year:* TLS, auth, DB segmentation, monitoring | Local integrity safeguards today; secure multi-user operations in the full system |

## 4. Evidence of Synthesis and Prototype Results

### 4.1 Evidence from the Working Application

End-to-end execution confirms the **SS → DM → BA → SS** path runs reproducibly on authentic 2025 data (setup and measured benchmarks live in [prototype/README.md](../prototype/README.md) and [DJANGO_GUIDE.md](../prototype/docs/DJANGO_GUIDE.md)). `review_demo` builds the persistent SQLite database and verifies subsequent warm launches in under two seconds with bit-for-bit consistency. In [ingestion_summary.md](../prototype/reports/ingestion_summary.md), the full-year audit confirms `zero_duplication_verified=True` across all `26,280` expected 2025 authority-hours while transparently retaining `16` failed quality gates, including ERCOT's December demand/forecast gap and SPP's December bilateral interchange outage.

Representative Phase 3 findings across available paired hours and the `8,641`-hour **Cross-Authority UTC Common Hour** sample reveal clear regional contrasts (full breakdowns remain in the repository reports and dashboard). **`SWPP` (SPP)** recorded the largest errors (`2,633.40 MW` MAE, `7.71%` WAPE available; `2,604.32 MW` MAE common), rising in summer (`9.59%` WAPE), fall (`10.49%` WAPE), and hot weather (`>= 28°C`). **`MISO`** showed moderate relative error on a larger load base (`1,787.79 MW` MAE, `2.36%` WAPE available), remaining steady across seasons (`2.28%–2.48%` WAPE). **`ERCO` (ERCOT)** achieved the lowest annual MAE (`1,367.13 MW`, `2.45%` WAPE available), but experienced sharp degradation during freezing hours (`< 0°C`: `2,822.82 MW` MAE, `4.16%` WAPE).

Every figure links to raw evidence in `/trace/`: `SWPP` at `2025-07-07T00:00:00Z` ties actual demand (`43,926 MW`), archived forecast (`46,798 MW`), and `+2,872 MW` error to its EIA source record and primary station temperatures averaging `26.13 °C`.

### 4.2 Regression Model Evaluation

Labeled **Retrospective under availability assumptions**, [model_evaluation.md](../prototype/reports/model_evaluation.md) documents that fixed-fit OLS regression trailed the elapsed-168-hour seasonal-naive baseline across all three authorities in both validation (`Sep–Oct`) and holdout (`Nov–Dec`).

| Authority | Holdout Hours | OLS MAE (MW) | Seasonal-Naive MAE (MW) |
| --- | ---: | ---: | ---: |
| **SPP** | 1,458 | 6,801.24 | 2,822.93 |
| **MISO** | 1,459 | 11,729.69 | 5,449.07 |
| **ERCOT** | 1,338 | 10,071.94 | 3,923.17 |

Validation results followed the same pattern; WAPE, complete-local-day peak errors, and monthly conditional sample gates are detailed in [model_evaluation.md](../prototype/reports/model_evaluation.md).

Establishing this result required the integrated disciplines working together: **Data Management** ensured both models were evaluated on aligned observations and identical eligible sample masks; **Business Analytics** defined the forecasting methods, evaluation metrics, and look-ahead controls under the project's availability assumptions; **Software Systems** implemented repeatable execution, persisted predictions, and rendered findings in Django; and **Computer Networking and Cybersecurity** contributed local integrity protections for source artifacts and the application environment. The significance of the experiment is not that the model succeeded, but that the integrated system produced a trustworthy, reproducible evaluation showing where it fell short—directly tying the application to the competencies across my portfolio ([SS](../portfolio/SS/README.md), [DM](../portfolio/DM/README.md), [BA](../portfolio/BA/README.md), [CN](../portfolio/CN/README.md)).

## 5. Limitations and Lessons from the Prototype

### 5.1 Predictive Model Limitations

While fixed-fit OLS consistently trailed seasonal naive across `SWPP`, `MISO`, and `ERCO`, the prototype has not isolated which design factor caused that shortfall. Rather, the experiment raises four candidate hypotheses for the full system: **linear functional form** (OLS assumes additive responses, whereas load exhibits nonlinear heating and cooling curves); a **single August 31 fixed fit** without periodic retraining across autumn and winter; **168-hour lagged predictors**, pushed back one week by assumed `48h` grid and `24h` weather delays; and the **absence of forecast-origin weather predictions**, leaving seven-day-old observed temperatures unable to anticipate next-day cold fronts or heatwaves.

### 5.2 Data and Evaluation Limitations

As documented in [ingestion_summary.md](../prototype/reports/ingestion_summary.md) and [model_evaluation.md](../prototype/reports/model_evaluation.md), source realities constrain interpretation. Missing observations are preserved rather than interpolated, and their effect on sample eligibility depends on the analysis being performed. Hours with valid demand and forecast values remain eligible for electricity reliability metrics even when weather data is unavailable, whereas weather-conditioned comparisons and regression models impose additional input requirements, potentially excluding observations that remain valid for electricity-only analysis. Across the dataset, sixteen quality gates failed—notably ERCOT December demand/forecast coverage, `KMAF` October station coverage, and SPP's December bilateral interchange outage—and remain disclosed alongside results rather than waived.

Three additional scope boundaries apply to these archives and modeling inputs. The `+48h` grid and `+24h` weather availability rules are documented modeling assumptions rather than proven historical publication timestamps. Likewise, archived EIA-930 `DF` series lack verified historical issue timestamps and may reflect post-publication revisions; consequently, the prototype conducts retrospective comparisons rather than historically verified as-issued forecast evaluations, and makes no claim of validated operational next-day forecasting. Finally, unweighted averages across 3–4 primary airport stations approximate regional weather rather than load-weighted balancing-authority meteorological exposure.

### 5.3 System Limitations

Finally, the prototype is intentionally scoped as a single-user local reviewer application rather than an operational platform. It relies on frozen 2025 extracts in single-file SQLite, serves via Django's local development server on `127.0.0.1`, lacks automated scheduling, alerting, backups, and multi-user authentication, and has been verified clean-clone end-to-end on Windows only (macOS and Linux execution remain unverified).

## 6. One-Year Projection: From Prototype to Full System

Over one year of development, GridForecast would advance from a local retrospective prototype to a continuous, multi-user system aligned with the five dashed extensions in [diagram.svg](../proposal/diagram.svg).

### 6.1 Incremental Data Acquisition and Automation (SS)

Replacing one-time extracts with scheduled EIA-930 API v2 and NOAA GHCNh ingestion would add incremental updates, retry queues, vintage capture, and health alerts. The **SS** prototype already provides idempotent importers, run tracking, SHA-256 verification, and selection ledgers that detect changed bytes without overwriting approvals. **Not yet demonstrated / feasibility risk:** Unattended polling, pagination, and backoff are unbuilt, leaving API rate limits, schema drift, and delayed revisions as operational risks.

### 6.2 Migration to PostgreSQL (DM)

Migrating from single-file SQLite to **PostgreSQL** ([proposal.md](../proposal/proposal.md)) would support multi-year archives, concurrent ingestion and analyst queries, partitioned tables, and role-separated access. GridForecast's normalized Django ORM schema, migrations, natural-key constraints, and rational numeric storage establish a **DM** relational contract independent of SQLite. **Not yet demonstrated / feasibility risk:** PostgreSQL has not been tested or benchmarked, leaving constraint parity, bulk-insert tuning, locking, and zero-downtime migrations unverified.

### 6.3 Expanded Weather Data Integration (SS and BA)

Acquiring archived and operational **numerical weather predictions** (issue-stamped forecasts) alongside station observations would enable load-weighted regional coverage and humidity, wind, and nonlinear terms (**SS** for retrieval; **BA** for weighting and evaluation). Existing proxy definitions, station bounds, and origin availability checks already enforce weather governance. **Not yet demonstrated / feasibility risk:** Retrieving historical weather forecasts with verified issue times is unbuilt, with no guarantee of beating baselines.

### 6.4 Forecast Uncertainty and Improved Predictive Modeling (BA)

The **BA** roadmap tests alternative predictors, nonlinear models (such as splines, gradient-boosted trees, or time-series methods), rolling windows, and periodic retraining, adding calibrated **prediction intervals** alongside point estimates and peak diagnostics. Every proposed model would still be evaluated against seasonal naive using consistent, time-aware procedures, treating improved accuracy as a measurable objective rather than a guaranteed outcome. Persisted model runs, availability checks, complete-local-day peak metrics, and identical-sample baseline comparisons demonstrate a reproducible evaluation framework with explicit controls against look-ahead bias under the project's documented availability assumptions. **Not yet demonstrated / feasibility risk:** Nonlinear search, retraining pipelines, prediction intervals, and outperforming seasonal naive remain unbuilt, leaving overfitting, extreme-weather miscalibration (`ERCO`), and unproven analyst utility as key risks.

### 6.5 Secure Network Operations (CN)

Production **CN** operations require HTTPS/TLS termination behind a reverse proxy, role-based multi-user authentication, private-subnet PostgreSQL segmentation, automated encrypted backups with recovery drills, centralized audit logging, and operational monitoring. Today's prototype provides only the local application-security and integrity safeguards discussed in Section 2.4 paired with coursework auditing methods ([CN Appraisal](../portfolio/CN/README.md)). **Not yet demonstrated / feasibility risk:** Secure Network Operations represents a substantial extension beyond the current prototype. Unlike the data-management and analytical capabilities, production authentication, TLS termination, database segmentation, monitoring, and tested disaster recovery have not been demonstrated within GridForecast and will require significant additional design, implementation, and validation.

### 6.6 Integration and Feasibility of the Full System

Together, these five extensions form one operational loop: incremental ingestion continuously populates PostgreSQL; expanded weather integration supplies forecasting inputs; improved models produce point estimates and uncertainty intervals evaluated alongside historical reliability; and secure network operations deliver authenticated, resilient access so utility planning analysts can flag upcoming hours needing peak-demand review.

Because the prototype already establishes the relational data model, ingestion contracts, analytical calculations, and user-facing application, the proposed year of development can concentrate on extending and operationalizing demonstrated capabilities rather than designing the entire system from the beginning. PostgreSQL migration, incremental ingestion, and baseline CN hardening must precede multi-user rollout, followed iteratively by weather-forecast integration and modeling experiments. This roadmap targets the growth areas in my [Skills Inventory](../portfolio/inventory/README.md)—independent modeling (**BA**), database scaling (**DM**), multi-service Django operations (**SS**), and network security (**CN**)—while my capstone record ([AI_LOG.md](../AI_LOG.md)) shows why a full year remains realistic: AI accelerated coding and tests, but diagnosing data anomalies, auditing temporal leakage, and validating production security require disciplined human judgment.

## 7. Conclusion

GridForecast demonstrates substantive prototype integration across Software Systems, Data Management, and Business Analytics, supported by focused local Computer Networking and Cybersecurity controls. Moving authentic 2025 EIA-930 and NOAA GHCNh data across `SWPP`, `MISO`, and `ERCO` through a reproducible Django pipeline, the prototype unites provenance-tracked data management, transparent reliability breakdowns, modeling with explicit look-ahead controls, and local integrity verification in one working application.

Equally important, the regression model's underperformance against seasonal naive underscores why transparent evaluation and reproducible analytical systems matter. Detecting where a model falls short—while retaining failed quality gates and unverified forecast issue-time caveats—proves analytical integrity rather than failure. Extending these verified capabilities over one year toward incremental ingestion, PostgreSQL, expanded weather forecasts, uncertainty-aware modeling, and secure network operations offers a credible path to a full four-area system, provided remaining engineering and production security challenges are rigorously addressed.
