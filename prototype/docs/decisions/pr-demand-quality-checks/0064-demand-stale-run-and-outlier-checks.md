# ADR-0064: Reported-demand stale-run and outlier quality checks

**Status:** Approved
**Date:** 2026-12-18
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0009](../pr-phase0-design/0009-quality-gates.md), [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), [ADR-0057](../pr-phase3-study-reliability-engine/0057-full-study-reliability-analysis-and-dashboard.md), and [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md) by adding deterministic post-selection demand stale-run and outlier detection, quality-report disclosures, persisted `AnalysisHour` flags, and dashboard clean/raw filtering without altering raw `SourceRecord` or `SelectionDecision` rows)

**Approval recorded:** 2026-12-18. Developer replied "ADR approved", approving ADR-0064 (including its three proposed defaults: `>= 6h` stale-run threshold, `demand_quality=clean` default dashboard mode with `all`/`flagged` toggles, and deferring Phase 4 causal demand-anomaly filtering to a separate follow-up ADR) and its concrete implementation scope on branch `feat/demand-quality-checks`.

## Context

In [feedback/final-project.md](../../../../feedback/final-project.md) ("Most important next step"), Dr. Babb identified a critical gap in GridForecast's quality checks: [`quality.py`](../../../gridforecast/quality.py) checks for stale weather-proxy runs, but nothing checks reported electricity demand (`D`) for stuck values or extreme reporting outliers.

A read-only audit of `prototype/db.study.sqlite3` across all three authorities (`SWPP`, `MISO`, `ERCO`) over the 2025 target window (`26,280` expected authority-hours, plus the December 2024 warm-up window) confirms the exact scope and impact:

1. **Repeated-value (stale) demand runs:** `SWPP` contains `18` contiguous runs of `>= 6` identical hourly `D` values totaling `694` hours (lengths `11` to `155` hours; longest `2025-12-15T19:00:00Z`–`2025-12-22T05:00:00Z` at `37,455 MW`; also `109h` at `33,813 MW`, `82h` at `33,915 MW`, and `39h` at `33,630 MW`). Every stuck run ends at `04:00Z` or `05:00Z` (local midnight in `America/Chicago`). `SWPP` also has `1` four-hour repeated run (`2025-05-29T01:00:00Z`–`04:00:00Z` at `33,257 MW`, ending at CDT midnight before a `-5,788 MW` drop) and zero 2-, 3-, or 5-hour runs. `MISO` has only two 2-hour coincidental matches (`0` runs `>= 3h`), and `ERCO` has `0` runs `>= 2h`. December 2024 warm-up has `0` runs `>= 4h` across all three authorities.
2. **Implausible outlier:** `SWPP 2025-06-21T09:00:00Z` reports `D = 1,505 MW` (`DF = 36,741 MW`, adjacent hours `34,934` and `34,024 MW`), while `NG = 34,810 MW` and `TI = 33,305 MW` so the accounting residual `D - (NG - TI) = 0 MW` (meaning balance-residual checks alone do not catch it). The next lowest `SWPP` demand in 2025 is `24,390 MW`. Exact Tukey extreme fences (`[Q1 - 3 * IQR, Q3 + 3 * IQR]`) produce `[8,923, 58,816]` for `SWPP` (observed range `[1,505, 54,411]`), `[21,835, 127,780]` for `MISO` (`[52,940, 118,106]`), and `[6,044, 104,071]` for `ERCO` (`[38,359, 83,597]`), isolating **only** `SWPP 2025-06-21T09:00:00Z` with zero false positives.
3. **Analyst impact on `/` and Top-25:** All **25 of 25** top absolute-error hours on the raw `/` dashboard are `SWPP` reporting anomalies (`#1`: `1,505 MW` outlier, `+35,236 MW` error; `#2–#25`: stuck runs `33,630 MW` and `37,455 MW`). Excluding the `695` flagged `SWPP` hours (`694` stale-run + `1` outlier; `0` MISO; `0` ERCO) replaces the Top-25 table with genuine forecast misses across all three authorities (led by `ERCO 2025-05-26T20:00:00Z` `+11,607 MW`, `ERCO 2025-02-19T19:00:00Z` `-9,447 MW`, `SWPP 2025-08-01T17:00:00Z` `+9,318 MW`, and `MISO 2025-08-18T23:00:00Z` `+9,036 MW`), changes `SWPP` available-paired annual MAE from `2,633.40` to `2,556.10 MW` (WAPE `7.71%` -> `7.49%`, `8,041` clean paired hours), and shifts cross-authority UTC common hours from `8,641` to `7,946` (`SWPP` MAE `2,604.32` -> `2,523.55 MW`).
4. **Monthly clean-coverage transparency:** Excluding the `695` `SWPP` hours reduces `SWPP` clean paired coverage below `95%` in 8 months (`2025-02` `94.79%`, `2025-03` `92.47%`, `2025-04` `90.00%`, `2025-05` `82.12%`, `2025-06` `91.11%`, `2025-07` `90.05%`, `2025-10` `85.75%`, `2025-12` `75.94%`), which must be disclosed transparently alongside raw completeness rather than silently hidden.

## Decision

Add deterministic, post-selection reported-demand stale-run and outlier detection across quality auditing, persisted `AnalysisHour` rows, and the Django dashboard while preserving raw source/selection records and leaving Phase 4 modeling unchanged:

### 1. Pure deterministic detector (`prototype/gridforecast/demand_quality.py`)
- Operate strictly post-selection on chronologically ordered hourly selected `D` values without modifying `SourceRecord`, `DemandObservation`, `QualityIssue`, or `SelectionDecision` (`prototype/data/study/review_approvals.json` stays untouched).
- **Stale-run rule (`demand_stale_run`):** Flag every hour belonging to a contiguous 1-hour UTC run of `>= 6` identical non-null `D` integer values (`DEFAULT_MIN_STALE_RUN_HOURS = 6`).
- **Outlier rule (`demand_outlier`):** Flag any non-null `D` hour where `D <= 0` OR `D` falls outside the authority's exact Tukey extreme fence `[Q1 - 3 * IQR, Q3 + 3 * IQR]` computed over the window's non-null selected `D` values using exact `Fraction` linear-interpolated quartiles (zero binary float ambiguity; skip fence if `< 4` observations or `IQR == 0`, while still enforcing `D <= 0`).

### 2. Quality Audit and Report ([`quality.py`](../../../gridforecast/quality.py), [`preparation.py`](../../../gridforecast/preparation.py), [`ingestion_summary.md`](../../../reports/ingestion_summary.md))
- Add a `demand_anomalies` section to `evaluate_study_quality()` reporting per-authority stale runs (count, hours, max length, full UTC start/end/value inventory), outlier hours (timestamp, `D`, `DF`, `NG`, `TI`, `D - (NG - TI)`, exact fence bounds), unique flagged hour totals, monthly flagged breakdowns, and clean-demand coverage alongside raw [ADR-0009](../pr-phase0-design/0009-quality-gates.md) completeness gates (keeping the raw `16`-gate completeness audit clearly distinguished from clean-demand quality diagnostics).
- Include `demand_anomaly_hours`, `demand_stale_run_count`, and `demand_outlier_hours` in `summarize_quality_report()` (`PreparationState.quality_summary`) and render a dedicated Demand Stale-Run & Outlier section in [`ingestion_summary.md`](../../../reports/ingestion_summary.md).

### 3. Persisted `AnalysisHour` flags (Migration `0024`) and Reliability Engine ([`models/analysis.py`](../../../gridforecast/models/analysis.py), [`study_reliability.py`](../../../gridforecast/study_reliability.py))
- Add `demand_anomaly_flagged = BooleanField(default=False)` and `demand_anomaly_reasons = JSONField(default=list, blank=True)` to `AnalysisHour` in `0024_analysis_hour_demand_quality_flags.py`, with a `CheckConstraint` requiring `demand_anomaly_flagged=False` whenever `demand_observation__isnull=True`, an index `(run, paired, demand_anomaly_flagged, absolute_error_mw)`, and `clean()` validation ensuring `demand_anomaly_reasons` is a sorted list of allowed tokens (`"demand_stale_run"`, `"demand_outlier"`) matching `demand_anomaly_flagged == bool(demand_anomaly_reasons)`.
- Preserve `paired=True` on flagged hours so raw data remains auditable and queryable; bump `STUDY_ALGORITHM` to `"study-2025-paired-errors-v2"` (`config-v2`, `result-v2`) and persist exact `demand_anomalies` summary plus both clean and raw aggregate summaries on `AnalysisRun.results`.

### 4. Dashboard, Charts, and `/trace/` UI ([`selectors.py`](../../../gridforecast/selectors.py), [`charts.py`](../../../gridforecast/charts.py), [`study_dashboard.html`](../../../gridforecast/templates/gridforecast/study_dashboard.html), [`hour_trace.html`](../../../gridforecast/templates/gridforecast/hour_trace.html))
- Add strictly allow-listed GET filter `demand_quality` with choices `"clean"` (default — excludes `demand_anomaly_flagged=True` hours from KPIs, charts, breakdowns, common-hour intersection, and Top-25), `"all"` (raw unfiltered baseline including flagged hours with badges), and `"flagged"` (isolates flagged reporting-anomaly hours for inspection). Invalid values return HTTP `400`.
- Display exact flagged/excluded counts (`695` SWPP: `694` stale-run, `1` outlier; `0` MISO; `0` ERCO) prominently in the `#gates-caveats` strip, KPI cards, and Top-25 header; add anomaly badges on flagged rows in `"all"`/`"flagged"` views and on `/trace/<authority>/<utc_hour>/`; default `/trace/` lookup example links to clean (`demand_anomaly_flagged=False`) hours.

### 5. Phase 4 Modeling Boundary (Deferred to Separate Follow-up ADR)
- Keep Phase 4 ([`availability.py`](../../../gridforecast/availability.py), [`modeling.py`](../../../gridforecast/modeling.py), [ADR-0061](../pr-replace-ols-regression/0061-residual-quantile-histgbr-and-closer-lags.md)) unchanged in this PR. Excluding flagged demand hours from Phase 4 lag features (`D(t-96h)`, `D(t-168h)`, `D(t-191h..t-168h)`) requires a causal origin-bounded detector (to avoid look-ahead leakage from future hours of a stale run or full-year quartiles under [ADR-0010](../pr-phase0-design/0010-feature-availability.md)/[ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md)) and affects SWPP monthly `>=90%` sample gates (`2025-10` `85.75%`, `2025-12` `75.94%`), warranting its own focused decision if desired next.

## Alternatives Considered

- **Insert `QualityIssue(ANOMALY)` rows during ingestion/selection:** Rejected because it mutates ingestion provenance and invalidates committed `prototype/data/study/review_approvals.json` digests.
- **Accounting-residual `|D - (NG - TI)|` rule alone:** Rejected because `SWPP 2025-06-21T09:00:00Z` has `TI = 33,305 MW`, making `D - (NG - TI) == 0`.
- **Local neighbor-deviation spike filter alone:** Rejected because a single-hour `1,505 MW` drop induces `+16,241`/`+16,264 MW` neighbor deviations on its valid adjacent hours (`08:00Z` and `10:00Z`), risking false-positive contamination of valid neighbors; Tukey extreme fence + `D <= 0` isolates the bad hour cleanly.
- **`>= 4`-hour stale-run threshold vs. `>= 6`-hour threshold:** `>= 4` additionally catches `SWPP 2025-05-29T01:00Z..04:00Z` (`D = 33,257 MW`) while still flagging `0` hours on `MISO` and `ERCO`; surfaced in Open Decisions below.
- **Flag-only on `/` without default exclusion:** Rejected as default because leaving Top-25 dominated 25/25 by reporting failures leaves the primary analyst view presenting reporting failures as forecast misses; raw view remains one click away via `demand_quality=all`.

## Rationale

A pure post-selection detector paired with persisted `AnalysisHour` flags keeps raw EIA-930 provenance and selection approvals immutable while giving analysts a clean default view, transparent exclusion counts, and full raw/flagged drill-down. Exact `Fraction` Tukey extreme fences and deterministic contiguous-run checks avoid floating-point drift and preserve bit-for-bit reproducible SQLite builds under [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), and [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md).

## Consequences

- **Benefits:** Eliminates the 25/25 reporting-anomaly distortion in the Top-25 error table, surfaces exact `SWPP` stale-run and outlier counts in `ingestion_summary.md` and `/`, and preserves both clean and raw perspectives via `demand_quality`.
- **Limitations & risks:**
  - Migration `0024` and `STUDY_ALGORITHM = "study-2025-paired-errors-v2"` advance the schema and `AnalysisRun` version, requiring `review_demo --prepare-new-run` (or fresh `review_demo`) on existing `db.study.sqlite3` files.
  - Excluding `695` `SWPP` hours lowers `SWPP` clean paired coverage below `95%` in 8 months (`2025-02`–`2025-07`, `2025-10`, `2025-12`), which is explicitly disclosed alongside raw completeness.
  - Phase 4 regression targets and lags remain raw until a separate causal-filtering ADR is proposed and approved.

## Verification

- **Unit & integration tests:**
  - `test_demand_quality.py`: Stale-run detection (`>= 6` hours, non-contiguous gaps, null breaks, boundary lengths), exact `Fraction` Tukey fence + `D <= 0` outlier detection, `< 4` / `IQR == 0` edge cases, and determinism.
  - `test_quality.py`: `evaluate_study_quality()` `demand_anomalies` section, monthly clean coverage, and Markdown rendering.
  - `test_study_reliability.py`: Migration `0024` constraints/`clean()`, `AnalysisRun` `v2` persistence, and `query_study_reliability()` `demand_quality` (`clean`, `all`, `flagged`) filtering and metrics.
  - `test_study_dashboard.py`: `/` `demand_quality` GET validation (`HTTP 400` on invalid values, `200` on `clean`/`all`/`flagged`), `/charts/*.png` parity, anomaly badges, and `/trace/` display.
  - `test_review_demo.py`: Cold/warm `PreparationState` fingerprint and `quality_summary` persistence with `0024`.
- **Full-study verification:** `manage.py check`, `check --settings=config.study_settings`, `makemigrations --check --dry-run`, full `manage.py test gridforecast.tests`, `review_demo --prepare-new-run --no-server`, `generate_study_quality_report`, and `review_demo --verify-only` against `prototype/db.study.sqlite3`.

## Concrete Scope for Approval

*(No code or schema changes are authorized until this ADR and concrete implementation scope are approved.)*

| Path | Planned Change |
|---|---|
| `prototype/gridforecast/demand_quality.py` | Pure deterministic stale-run (`>= 6h`) and exact `Fraction` Tukey extreme fence + `D <= 0` outlier detector. |
| `prototype/gridforecast/models/analysis.py`, `prototype/gridforecast/migrations/0024_analysis_hour_demand_quality_flags.py` | Add `demand_anomaly_flagged`, `demand_anomaly_reasons`, `CheckConstraint`, index, and `clean()` validation on `AnalysisHour`. |
| `prototype/gridforecast/quality.py`, `prototype/gridforecast/preparation.py`, `prototype/reports/ingestion_summary.md` | Add `demand_anomalies` audit, `PreparationState.quality_summary` counts, and Markdown report section. |
| `prototype/gridforecast/study_reliability.py` | Persist `AnalysisHour` flags (`study-2025-paired-errors-v2`), store clean/raw summaries on `AnalysisRun`, and support `demand_quality` filtering. |
| `prototype/gridforecast/selectors.py`, `prototype/gridforecast/charts.py`, `prototype/gridforecast/templates/gridforecast/{study_dashboard,hour_trace}.html` | Add `demand_quality` (`clean`/`all`/`flagged`) GET filter, chart forwarding, counts/disclosures, badges, and clean `/trace/` examples. |
| `prototype/gridforecast/tests/{test_demand_quality,test_quality,test_study_reliability,test_study_dashboard,test_review_demo}.py` | Automated unit, constraint, filter, dashboard, and `review_demo` tests. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Document demand-quality filtering, update migration/test counts, index approved ADR-0064, and log implementation/verification. |

## Open Decisions for Developer Review

| Topic | Proposed Default | Alternative |
|---|---|---|
| Stale-run threshold | `>= 6` consecutive identical hours (`18` SWPP runs / `694` hrs, matching Dr. Babb's audit) | `>= 4` consecutive identical hours (`19` SWPP runs / `698` hrs, also catching `2025-05-29T01:00Z..04:00Z`) |
| Default `/` dashboard mode | `demand_quality=clean` (excludes flagged hours from KPIs/charts/Top-25 with prominent counts and `all`/`flagged` toggle) | Default `demand_quality=all` (flag-only badges unless analyst filters) |
| Phase 4 modeling scope | Defer Phase 4 causal demand-anomaly filtering to a separate follow-up ADR (keeps ADR-0061 baselines unchanged and avoids look-ahead leakage) | Include causal lag/target exclusion in this same PR |
