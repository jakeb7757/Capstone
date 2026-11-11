# ADR-0011: Use chronological common-sample evaluation

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

The developer's review status is preserved. This revision answers the Response below and awaits any further explicit approval; drafting an answer does not satisfy the condition automatically. No application implementation is authorized by this edit.

## Context

Nominal month boundaries alone cannot stop unavailable late-August labels from entering a model used on September 1. Daily refitting or validation-driven tuning would add temporal complexity. This revision proposes one fixed per-authority fit and no validation-driven model selection.

All dates below are canonical UTC interval-start partitions unless explicitly labeled local. These are retrospective **as-of cutoffs under assumed delays**, not evidence an actual model was fitted or a value published in 2025.

## Decision

Use the following fixed protocol, preserving the approved features, baseline and clocks.

| Stage | Exact window / fitting rule |
|---|---|
| Nominal training targets | [2025-01-01T00:00Z, 2025-09-01T00:00Z) |
| Fit/preprocessing cutoff, all three authorities | **2025-08-31 12:00 local operating time = 2025-08-31T17:00Z**. Central is on daylight time then; MISO is fixed UTC−05. Fit once per authority using only eligible training labels/features available by this cutoff. |
| Nominal validation targets | [2025-09-01T00:00Z, 2025-11-01T00:00Z); exclude targets whose preceding-local-day-noon origin is before the frozen fit cutoff |
| First scored validation target | **2025-09-01T05:00Z**, local September 1 midnight for all three authorities; its origin equals the fit cutoff. The first five nominal UTC hours belong to local August 31 and are excluded from model evaluation. |
| Validation use | Diagnostic reporting only. No tuning, feature/station/threshold changes, comparator selection, coefficient updates, or refitting based on validation outcomes. Full September–October metrics can be computed retrospectively after their labels are assumed available; they never alter holdout predictions. |
| Nominal holdout targets | [2025-11-01T00:00Z, 2026-01-01T00:00Z) |
| Holdout readiness check | **2025-10-31 12:00 local = 2025-10-31T17:00Z**: reuse the August 31 model/preprocessor unchanged. There is **no October/November refit** and no validation-dependent choice to backdate. |
| First scored holdout target | **2025-11-01T05:00Z**, local November 1 midnight; omit the five leading nominal UTC hours to avoid assigning partial local October 31 to holdout. Full local days are required only for daily metrics. |

### Exact inclusion and exclusion rules

1. For training target start `s`, its demand label is assumed available at `s + 1h + 48h`. Require that time **≤ 2025-08-31T17:00Z**. The latest potentially usable training start is **August 29 16:00Z**; August 29 17:00Z is too late (label available August 31 18:00Z). Thus embargo **[2025-08-29T17:00Z, 2025-09-01T00:00Z)**: 55 nominal training hours per authority, before other data-quality exclusions.
2. For every retained training, validation and holdout row, compute its own prediction origin as preceding operating-day noon in ADR-0007's clock. Apply ADR-0010 to **every constituent**: grid interval end +48h; actual weather report +24h; calendar known ahead. Require all assumed availability times ≤ that row's origin, and complete required nonconflicting inputs. Training additionally obeys the label fit cutoff in rule 1; fitting later does not excuse a feature unavailable at its target's own origin.
3. Fit any preprocessing on those retained training rows only. Freeze feature order, coefficients, station/QC policy, baseline and preprocessing in ModelRun. Validation and holdout demand labels are read only for scoring, never to build their predictors. The validation/holdout availability of outcome labels affects when retrospective scores could be observed, not feature eligibility at the forecast origin.
4. Keep predictions independent of later outcomes. If a future request introduces validation-driven tuning or refitting, propose another reviewed evaluation decision before doing it. Do not silently fit on September/October labels for this protocol.
5. Evaluate comparator tables on identical eligible target rows. Use separate common-day masks for daily metrics; do not force every available hourly result onto the daily mask. Show expected, structural-boundary, missing/conflicting-input, assumed-cutoff and comparator-intersection losses by authority/month without double-counting exclusions.
6. Daily metrics require each day's exact expected UTC intervals in its operating clock. Central November 2 has 25; spring days have 23; MISO remains 24. Days crossing the UTC-year/split endpoint with missing target intervals are excluded from daily metrics and reported. Never add synthetic edge hours.
7. Peak ties use the **earliest UTC interval start** among equal maxima for both actual and predicted peaks. Peak timing error is absolute elapsed UTC hours between those instants. Peak magnitude error is abs(max prediction − max actual); error at actual peak is abs(prediction at chosen actual peak − actual peak). WAPE is unavailable if sum(abs(actual)) is zero.

## Alternatives Considered

A single frozen fit avoids rolling retraining state and the need to embargo late validation outcomes before a November refit. Refitting after October 31 with late-October actuals would violate earlier November origins unless separately delayed or embargoed. Random splitting and full-data preprocessing leak information. A fixed predeclared experiment sacrifices tuning flexibility for a much simpler auditable boundary.

## Rationale

One model fit per authority, identical baseline rows, explicit 55-hour training embargo, and deterministic scoring masks are straightforward to explain and test. Validation measures generalization without becoming an undocumented second training step.

## Consequences

Effective training ends before the nominal August endpoint; boundary exclusions reduce model samples, not the full data inventory or archived-reliability scope. The same model is evaluated through December, so model drift/underperformance remains a reportable result. ERCO December 83.87% conditional feature eligibility remains a saved audit finding that fails its declared gate; this protocol grants no exception. Revised archive values and assumed delays still prevent as-issued claims.

## Verification

Executed documentation arithmetic checks establish the August 31 cutoff, equality at the last usable training label, and rejection one hour later; this is not model/application testing. Future `python manage.py test gridforecast.tests.test_modeling gridforecast.tests.test_availability gridforecast.tests.test_time` must verify the 55-hour embargo, five leading scoring exclusions, exact per-row origins/constituent cutoffs, training-only preprocessing, no post-August fit or tuning, common row/day masks, peak ties, and Central/fixed-EST edge cases. No model was fitted here.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md).

## Response

How exactly will we handle training and validation observations near the split boundaries? Specify the model-fitting dates, prediction origins, exclusion rules, and how the availability assumptions will be enforced. Keep the implementation as simple as possible while ensuring that no data from the future influences earlier forecasts.
