# ADR-0065: Causal reported-demand anomaly filtering in Phase 4 modeling

**Status:** Approved
**Date:** 2026-12-19
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0004](../pr-phase0-design/0004-forecasting-methodology.md), [ADR-0009](../pr-phase0-design/0009-quality-gates.md), [ADR-0010](../pr-phase0-design/0010-feature-availability.md), [ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md), [ADR-0019](../pr-phase0-design/0019-seasonal-naive-baseline.md), [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), [ADR-0058](../pr-phase4-availability-and-features/0058-phase4-availability-features-regression-and-baseline.md), [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md), [ADR-0060](../pr-replace-ols-regression/0060-side-by-side-ridge-and-huber-regression.md), [ADR-0061](../pr-replace-ols-regression/0061-residual-quantile-histgbr-and-closer-lags.md), and [ADR-0064](../pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md))

**Approval recorded:** 2026-12-19. Developer replied "ADR approved", approving ADR-0065 (including its three proposed defaults: Design A causal clean lags + clean targets with raw-eval sensitivity disclosed side by side, Migration `0025` adding `AvailabilityCheck.demand_quality_eligible`, and 2025 training-window frozen Tukey fence) and its concrete implementation scope on branch `feat/phase4-causal-demand-quality`.

## Context

Following [ADR-0064](../pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md), Phase 3 (`/`) excludes `695` `SWPP` reported-demand anomalies (`18` contiguous stale runs `>= 6h` totaling `694` hours + `1` extreme outlier at `2025-06-21T09:00:00Z`, `D = 1,505 MW`) by default (`demand_quality=clean`), whereas Phase 4 ([`availability.py`](../../../gridforecast/availability.py), [`modeling.py`](../../../gridforecast/modeling.py), `/models/`) still trains and evaluates all six comparators (`ols_lagged`, `ridge_lagged`, `huber_lagged`, `quantile_delta_lagged`, `hist_gbr_delta_lagged`, `seasonal_naive_168h`) on those stuck-feed plateaus and the `1,505 MW` spike.

A read-only audit of `prototype/db.study.sqlite3` across all three authorities (`SWPP`, `MISO`, `ERCO`) establishes three empirical facts:

1. **Strict causality parity (`0` mismatches across `26,280` target hours):** Under [ADR-0010](../pr-phase0-design/0010-feature-availability.md) (`+48h` grid delay, so grid observations are available at `origin_utc` iff `interval_start_utc <= origin_utc - 49h`), every Phase 4 demand lag (`D(t - 96h)`, `D(t - 168h)`, and `D(t - 191h .. t - 168h)`) precedes `origin_utc - 49h` by `12h`–`35h`. Evaluating contiguous `>= 6h` identical-value runs truncated strictly at `<= origin_utc - 49h` and outliers using a **training-only frozen Tukey `3*IQR` fence** computed over `[2025-01-01T00:00:00Z, 2025-08-29T16:00:00Z]` (`SWPP`: `[6,825.0, 62,020.0]`, `MISO`: `[17,508.5, 134,956.2]`, `ERCO`: `[1,516.0, 110,394.0]`) plus `D <= 0` achieves **`0` mismatches** (`1,451 / 1,451` lag-flagged `SWPP` hours; `0` `MISO`; `0` `ERCO`) against full-window detection with zero look-ahead leakage.
2. **Material impact on `SWPP` comparator rankings:** In unfiltered `v3` (`n = 1,457` holdout), `Ridge` (`2,646.72 MW`) and `Huber` (`2,689.32 MW`) appeared to beat `seasonal_naive_168h` (`2,824.82 MW`). Once causally anomalous lags and anomalous targets are excluded (**Design A**), `SWPP` holdout `seasonal_naive_168h` MAE drops by **`-769.73 MW`** (`2,824.82` -> **`2,055.09 MW`**), **beating both `Ridge` (`2,188.23 MW`) and `Huber` (`2,191.92 MW`)**, while closer-lag residual models (`HistGBR ΔD` **`1,765.06 MW`**, `Quantile ΔD` **`1,826.49 MW`**) still outperform `seasonal_naive_168h`. `MISO` (`train=5,683`, `val=1,429`, `hold=1,459`) and `ERCO` (`train=5,773`, `val=1,433`, `hold=1,288`) have `0` flagged hours and remain 100% unchanged.
3. **Measured `SWPP` benchmark across candidate filtering designs (`MAE` in `MW`):**

| Design | Train `n` | Val `n` | Hold `n` | Naive Hold | OLS Hold | Ridge Hold | Huber Hold | Quantile ΔD Hold | HistGBR ΔD Hold | SWPP Months `<90%` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **0. Current `v3` (Raw)** | 5,777 | 1,433 | 1,457 | 2,824.82 | 6,799.36 | 2,646.72 | 2,689.32 | 2,540.74 | 2,227.74 | 0 |
| **A. Causal Clean Lags + Clean Targets (All)** | 4,509 | 1,127 | 1,087 | **2,055.09** | 7,428.91 | 2,188.23 | 2,191.92 | 1,826.49 | **1,765.06** | 8 (`50.27%`–`79.30%`) |
| **B. Clean Train; Eval Clean Targets Only** | 4,509 | 1,327 | 1,278 | 2,784.25 | 7,351.35 | 2,669.04 | 2,542.86 | 2,528.25 | 2,257.38 | 8 (`60.00%`–`84.95%`) |
| **C. Clean Train; Eval Raw (Sensitivity)** | 4,509 | 1,433 | 1,457 | 2,824.82 | 6,830.61 | 2,661.23 | 2,683.54 | 2,535.64 | 2,242.43 | 6 (`60.00%`–`79.30%`) |

*(In `SWPP` validation under Design A (`n = 1,127`), `Quantile ΔD` is lowest at `2,128.43 MW` vs. `seasonal_naive_168h` `2,241.92 MW`, `HistGBR ΔD` `2,533.37 MW`, `Huber` `2,738.74 MW`, `Ridge` `2,739.25 MW`, `OLS` `8,455.64 MW`.)*

4. **ADR-0009 monthly gate transparency:** Excluding causally anomalous `SWPP` lags and targets drops `SWPP` below the `90%` monthly conditional regression sample threshold in 8 months (`2025-02` `79.02%`, `2025-03` `79.30%`, `2025-04` `69.58%`, `2025-05` `60.22%`, `2025-06` `60.00%`, `2025-07` `77.15%`, `2025-10` `58.06%`, `2025-12` `50.27%`), which must be disclosed honestly alongside `MISO 2025-08` (`88.84%`) and `ERCO 2025-12` (`83.87%`) without threshold waivers.

## Decision

Apply causal reported-demand anomaly filtering to Phase 4 feature availability, training, and primary evaluation (`v4`) while disclosing raw-evaluation sensitivity side by side:

### 1. Causal demand-anomaly helpers in [`demand_quality.py`](../../../gridforecast/demand_quality.py)
- Add `compute_tukey_fence(values, *, tukey_multiplier=3)` returning exact `Fraction` bounds (`None` when `< 4` observations or `IQR == 0`).
- Add `check_causal_demand_hour(d_by_utc, target_utc, *, available_cutoff_utc, tukey_fence, min_stale_run_hours=6)` which inspects **only** timestamps `<= available_cutoff_utc` to detect contiguous identical-value runs of length `>= 6` and flags `D <= 0` or values outside the frozen `tukey_fence`.

### 2. Explicit `demand_quality_eligible` field on `AvailabilityCheck` (Migration `0025`)
- Add `demand_quality_eligible = models.BooleanField(default=True)` to `AvailabilityCheck` in [`models/modeling.py`](../../../gridforecast/models/modeling.py) (`0025_availability_check_demand_quality.py`), keeping `target_demand_present` strictly representing raw presence of selected numeric `D(t)`.
- Update `avail_check_common_eligible_shape` `CheckConstraint`, `AvailabilityCheck.clean()`, and `_reject_evidence_changes(...)` so `common_eligible == (structural_eligible and target_demand_present and baseline_eligible and ols_feature_eligible and demand_quality_eligible)`.

### 3. Causal lag & target checks in [`availability.py`](../../../gridforecast/availability.py)
- Compute each authority's **training-only frozen Tukey fence** strictly from eligible `D` observations in `[target_start, min(fit_cutoff_utc - 49h, validation_start))` (i.e., `<= LATEST_TRAINING_LABEL_START_UTC = 2025-08-29T16:00:00Z` for 2025), binding it into `ModelRun.preprocessing["demand_quality_fence"]`.
- For every target hour `t` with `origin_utc` and `grid_cutoff = origin_utc - timedelta(hours=1 + grid_delay_hours)`:
  - Check `D(t - 168h)`, `D(t - 96h)`, and every hour in `D(t - 191h .. t - 168h)` using `check_causal_demand_hour(..., available_cutoff_utc=grid_cutoff, tukey_fence=train_fence)` -> distinct `rejection_reasons`: `causal_demand_lag_168h_anomaly`, `causal_demand_lag_96h_anomaly`, `causal_demand_window_anomaly`.
  - Check training targets (`partition == "train"`) causally as of `fit_cutoff_utc - 49h` (`causal_target_demand_anomaly`), and evaluation targets (`partition in ("validation", "holdout")`) using [ADR-0064](../pr-demand-quality-checks/0064-demand-stale-run-and-outlier-checks.md)'s authority-wide target anomaly check (`target_demand_anomaly`).
  - Set `demand_quality_eligible = not (any lag or target anomaly reason)` and store float-free per-hour anomaly details in `constituent_summary["demand_quality"]`.
  - Still materialize `feature_values` whenever `ols_feature_eligible` is `True` so `modeling.py` can compute the read-only unfiltered-evaluation sensitivity table using the same clean-trained models with zero extra fitting.

### 4. Phase 4 `v4` modeling, unfiltered sensitivity, report & `/models/` UI ([`modeling.py`](../../../gridforecast/modeling.py), [`selectors.py`](../../../gridforecast/selectors.py), [`study_models.html`](../../../gridforecast/templates/gridforecast/study_models.html), [`model_evaluation.md`](../../../reports/model_evaluation.md))
- Bump `STUDY_MODEL_ALGORITHM = "study-2025-six-comparator-v4"`, `MODEL_CONFIG_SCHEMA = "gridforecast-study-modeling-config-v4"`, and `MODEL_RESULT_SCHEMA = "gridforecast-study-modeling-result-v4"`, adding `"demand_quality_policy": "causal-lag-and-target-clean-v1"` to configuration and updating `MODELING_CAVEATS`.
- Fit `StandardScaler` and all 5 parametric models on `train` rows with `common_eligible=True` (causally clean lags + clean training targets) and persist out-of-sample `Prediction` rows on `validation`/`holdout` rows with `common_eligible=True` (Design A primary evaluation).
- Persist `results["demand_quality_summary"]` (exact per-partition lag-anomaly, target-anomaly, and combined exclusion counts + frozen training Tukey fence) and `results["unfiltered_eval_sensitivity"]` (scoring the same clean-trained `v4` models on all raw `structural & target_present & baseline & ols_feature` evaluation rows, Design C, with zero extra `Prediction` rows or refits).
- Update `render_model_evaluation_markdown()`, `study_models_page()`, and `study_models.html` to display the primary clean causal evaluation, `Demand-Anomaly Excl.` counts in the eligibility funnel, all failed monthly `<90%` ADR-0009 gates, and a compact **Unfiltered-Evaluation Sensitivity** table comparing Clean Causal Eval vs. Raw Unfiltered Eval side by side.

## Alternatives Considered

- **Zero-migration overloading of `target_demand_present`:** Rejected because it conflates missing observations with post-selection reporting anomalies.
- **Design B (keeping lag-anomalous evaluation hours):** Rejected as primary because it forces `seasonal_naive_168h` to forecast from stuck `D(t - 168h)` plateaus, creating artificial `Ridge`/`Huber` wins that disappear once stuck lags are removed.
- **Full-year 2025 Tukey fence inside Phase 4:** Rejected because validation/holdout extremes would leak into training outlier bounds ([ADR-0011](../pr-phase0-design/0011-chronological-evaluation.md)).
- **Imputing or interpolating anomalous demand lags:** Rejected per `AGENTS.md` §5 zero-interpolation policy.

## Rationale

Separating `demand_quality_eligible` on `AvailabilityCheck`, enforcing strict `<= origin_utc - 49h` causality with a training-only frozen Tukey fence, and publishing raw-evaluation sensitivity beside the primary clean causal results eliminates reporting-failure distortion from Phase 4 while preserving full auditability and zero look-ahead leakage.

## Consequences

- **Benefits:** Aligns Phase 4 `/models/` with Phase 3 `/` (`ADR-0064`), reveals that `SWPP` `seasonal_naive_168h` beats `Ridge` and `Huber` on clean holdout (`2,055.09` vs. `2,188.23`/`2,191.92 MW`), and confirms closer-lag residual models (`HistGBR ΔD` `1,765.06 MW`, `Quantile ΔD` `1,826.49 MW`) remain the strongest comparators.
- **Limitations & risks:**
  - Migration `0025` and `v4` schemas require `review_demo --prepare-new-run` on existing `db.study.sqlite3` files.
  - `SWPP` fails the `90%` ADR-0009 monthly conditional sample gate in 8 months (`50.27%`–`79.30%`), disclosed explicitly alongside `MISO 2025-08` and `ERCO 2025-12`.

## Verification

- **Unit & integration tests:**
  - `test_demand_quality.py`: `compute_tukey_fence()` and `check_causal_demand_hour()` strict `available_cutoff_utc` truncation (future hours ignored).
  - `test_availability.py`: `AvailabilityCheck` Migration `0025` `CheckConstraint` / `clean()` / immutability, training-only Tukey fence, causal lag/target exclusions, and `feature_values` preservation for sensitivity.
  - `test_modeling.py`: `v4` fit/replay/verify, `demand_quality_summary`, `unfiltered_eval_sensitivity`, monthly `<90%` gate reporting, and `/models/` HTTP `200` rendering.
  - `test_review_demo.py`: Cold/warm `PreparationState` verification with Migration `0025` and `v4`.
- **Full-study verification:** `manage.py check`, `check --settings=config.study_settings`, `makemigrations --check --dry-run`, full `manage.py test gridforecast.tests`, `review_demo --prepare-new-run --no-server`, `run_study_modeling --verify-only --output-markdown prototype/reports/model_evaluation.md --overwrite`, `review_demo --verify-only`, and live `Client` check on `/models/`.

## Concrete Scope for Approval

*(No code or schema changes are authorized until this ADR and concrete implementation scope are approved.)*

| Path | Planned Change |
|---|---|
| `prototype/gridforecast/demand_quality.py` | Add `compute_tukey_fence()` and `check_causal_demand_hour()` causal helpers. |
| `prototype/gridforecast/models/modeling.py`, `prototype/gridforecast/migrations/0025_availability_check_demand_quality.py` | Add `AvailabilityCheck.demand_quality_eligible`, update `CheckConstraint`, `clean()`, and immutability list. |
| `prototype/gridforecast/availability.py` | Compute training-only frozen Tukey fence, evaluate causal lag/target anomaly checks, and retain `feature_values` for raw-eval sensitivity. |
| `prototype/gridforecast/modeling.py` | Upgrade to `v4`, fit/score on clean `common_eligible`, persist `demand_quality_summary` + `unfiltered_eval_sensitivity`, and update Markdown report. |
| `prototype/gridforecast/selectors.py`, `prototype/gridforecast/templates/gridforecast/study_models.html` | Display `Demand-Anomaly Excl.` funnel column, clean causal primary metrics, and Unfiltered-Evaluation Sensitivity table on `/models/`. |
| `prototype/gridforecast/tests/{test_demand_quality,test_availability,test_modeling,test_review_demo}.py` | Automated unit, constraint, causality, modeling, and `review_demo` tests. |
| `prototype/reports/model_evaluation.md`, `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Regenerate Phase 4 report, update migration/test/result docs, index approved ADR-0065, and log verification. |

## Open Decisions for Developer Review

| Topic | Proposed Default | Alternative |
|---|---|---|
| Primary evaluation mask | **Design A:** Exclude both causally anomalous lags (`<= origin - 49h`) and anomalous targets, with raw-eval sensitivity disclosed side by side | **Design B:** Clean train + exclude anomalous targets only on eval (keeping lag-anomalous eval hours) |
| Schema design | **Migration `0025`:** Explicit `AvailabilityCheck.demand_quality_eligible` boolean (keeps `target_demand_present` honest) | Zero-migration reuse of existing booleans + `rejection_reasons` |
| Frozen training Tukey fence window | 2025 training window `[2025-01-01T00:00Z, 2025-08-29T16:00Z]` (mirrors ADR-0011 training partition) | Dec 2024 warm-up + 2025 training window `[2024-12-01T00:00Z, 2025-08-29T16:00Z]` |
