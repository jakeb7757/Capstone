# ADR-0037: Freeze paired-error analysis and its eligible samples

**Status:** Approved
**Date:** 2026-11-18
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-18 ? Developer explicitly stated "Both documents approved, you are clear to begin", approving this decision and PHASE1_RELIABILITY_PLAN.md, including its scoped discovery-test update and ordinary bounded preparation/reuse. Historical proposal wording below is preserved. Code acceptance and Git publication remain separate.

## Context

Approved ADRs [0005](../pr-phase0-design/0005-relational-record-families.md), [0006](../pr-phase0-design/0006-revisions-idempotency.md), [0009](../pr-phase0-design/0009-quality-gates.md), [0012](../pr-phase0-design/0012-reliability-interface.md) and [0016](../pr-phase0-design/0016-first-vertical-slice.md) require persisted, traceable forecast errors and weather context for the first authentic slice. W3 now supplies reviewed station choices and exact hourly proxies under [ADR-0036](../pr-phase1-weather-selection/0036-hourly-weather-proxy-lineage.md).

Those decisions do not settle the physical AnalysisRun representation, exact run reuse identity, or whether missing weather should remove an otherwise eligible electricity pair. ADR-0024 explicitly leaves analytical exclusions beyond revision selection for later review. These substantive choices need approval before implementation; the November 18 request starts planning, not approval of this unwritten decision.

## Decision

### One immutable AnalysisRun

Propose one new model with protected Authority and WeatherProxyRun foreign keys; aware whole-hour start/end boundaries; algorithm version; configuration and its digest; input_evidence and its digest; results and its digest; and aware creation time. The initial service accepts only SWPP UTC starts [2025-07-07T00:00Z, 2025-07-14T00:00Z). Database constraints enforce end > start and unique configuration/input digest pairs. Model/service validation enforces authority/scope agreement, exact JSON schemas, valid references, digest agreement and immutable retained fields.

Use the existing canonical configuration_identity helper for all three digests. Configuration includes scope, operating-clock convention, algorithm and evidence/result schema versions, error sign, metric units and the eligibility policies below. No invocation timestamp participates in reuse identity. Input evidence includes the explicit weather run ID, mapping/input digests and one ordered entry for each of 168 expected UTC hours.

Each electricity entry retains its hour and series identities, complete candidate/quality evidence, latest decision identity/sequence/review snapshot, selected candidate or exclusion reason, and original source-record/import/artifact identities. Include source fields/values, original locators, raw-payload fingerprints, import configuration/status and artifact hashes. Retain an ordered shared provenance section to avoid repeating raw records. Artifact references preserve access to the existing official URLs and retrieval timestamps through SourceRetrieval; do not copy the changing list of retrieval events into analytical identity. A new retrieval event for identical artifact bytes alone does not change selected content identity or erase the existing acquisition evidence.

Results contain 168 ordered hourly entries with selected actual/DF values or NULL, signed/absolute errors or NULL, eligibility reasons, and the corresponding AuthorityWeatherHour identity, exact temperature fraction, contributor count and context eligibility. They also contain separate sample summaries and quality diagnostics. This bounded JSON representation implements AnalysisRun without another per-hour table or a model/prediction store. JSON references are checked by supported services; they are not database foreign keys and do not promise protection against arbitrary SQL/deletion. Existing source-retention rules remain in force.

### Eligibility and weather context

1. Require the complete 168-hour spine and a verified current W3 proxy graph for the same authority/window. Missing prerequisites, malformed provenance, duplicate/cross-scope joins or corrupt retained evidence stop preparation without writes. A valid graph may contain explicit missing temperatures. An absent/stale/corrupt graph is a preparation problem, not 168 fabricated weather exclusions.
2. Resolve each D/DF key through current_selection, using only the latest reviewed decision. No decision, excluded/unresolved outcome, stale evidence or an unsuccessful chosen import produces an excluded pair with family-specific reasons. Never choose another candidate or fall back to an older decision.
3. Validate each chosen numeric candidate against its raw source. Retain all quality issues as diagnostics. Reviewed conflict evidence is resolved only by the current explicit selection; its historical presence alone does not veto that selection. Other quality issues exclude the affected family when they attach to the chosen SourceRecord or to the key without a source pointer. Issues confined to an unchosen alternative remain visible without removing a valid chosen revision. There is no new waiver or issue-resolution mechanism. Negative/zero numeric values are preserved; no additional magnitude threshold is invented.
4. The **paired sample** includes hours eligible for both D and DF. Its summary uses every such pair, including those without a usable temperature. The **weather-matched sample** is the subset also having a valid proxy under the existing minimum-station policy; calculate the same metrics for that explicitly labeled subset. Missing weather never silently changes the paired-sample denominator. Show the exact temperature as context, without adding temperature bins, causal claims or prospective availability claims.
5. Store the complete per-hour reason lists and counts. expected_hours = paired_hours + excluded_pair_hours; paired_hours = weather_matched_hours + paired_hours_without_weather. Per-reason counts may overlap and must be labeled non-additive. Keep source/review quality diagnostics distinct from exclusion counts.

The one-week result explicitly marks annual/monthly coverage gates as not evaluated. It cannot pass those gates by treating a partial month as a full month, and it does not waive any approved threshold.

### Exact hourly metrics

For each eligible pair, e = archived forecast - actual demand, in MW. For each sample with n > 0, retain integer sufficient statistics and exact numerator/denominator objects:

- MAE = sum(abs(e)) / n MW.
- Signed bias = sum(e) / n MW.
- WAPE = 100 * sum(abs(e)) / sum(abs(actual)), in percent, when the denominator is positive.

For an empty sample, metrics are NULL with no_eligible_pairs. For a nonempty sample whose actual values are all zero, MAE/bias remain defined; WAPE is NULL with zero_actual_denominator. A real zero metric stays numeric. No binary floating-point values or display rounding enter persisted evidence. Decimal display formatting belongs to the later presentation task.

This task implements hourly reliability and temperature context. Local-day peak metrics, filters, charts, full-year comparisons and the separate regression remain subsequent approved-design work; no new daily eligibility/tie convention is introduced here.

### Preparation, reuse and reads

An explicit management command gathers/validates current inputs and atomically creates a complete run, or creates nothing. Gather input identity again before commit to detect supported in-process changes. It performs no import, revision approval, weather rebuild, source refresh or automatic repair.

Identical configuration/content inputs require exact verification of the retained run and calculated results, preserving its ID/time and all existing rows. Do not create a replacement for corrupt evidence. Changed reviewed inputs produce a separate historical run; prior results remain unchanged. Changed but unreviewed evidence makes affected electricity keys ineligible; stale weather remains a blocking preparation problem until separately prepared through its existing command.

A separate read function returns only the verified current run, or an explicit missing/stale/corrupt reason. It checks present input identity, stored schemas/references and result digest without recalculating metrics or writing. Historical runs remain inspectable as historical evidence; they cannot silently supply current output. Full metric recomputation belongs to explicit preparation/reuse verification, not HTTP requests.

## Alternatives Considered

- Recompute in views or add mutable summary columns to AuthorityHour: loses frozen result identity and repeats analytical processing during reads.
- Add AnalysisHour plus normalized per-input link tables now: stronger relational reference protection, but expands the first-tier task beyond the approved minimal run store. Revisit if full-study querying demonstrates a need; do not assume the bounded JSON approach settles future scale requirements.
- Store summaries alone: prevents direct verification of sample membership, hourly exclusions and the source-to-page anchor.
- Require weather for every reliability metric: silently discards otherwise eligible D/DF pairs. Ignore missing weather entirely: hides the sample behind weather comparisons.
- Block every key with any historical quality issue: makes reviewed conflict resolution ineffective and lets a malformed unchosen alternative permanently remove a valid revision. Ignore all issues after selection: treats revision approval as a physical-quality waiver.
- Persist rounded decimal/float metrics: makes exact verification depend on an arbitrary precision policy.

## Rationale

One model and an explicit preparation service complete the missing BA persistence step using existing selected observations and proxy lineage. Separate samples make weather missingness visible. Exact sufficient statistics support independent checks without adding dependencies or analytical methodology beyond this reviewed scope.

## Consequences

The bounded run duplicates some values already retained in source/candidate tables to freeze the actual calculation evidence. Supported model/service checks protect consistency; SQLite cannot enforce all JSON reference and sum relationships. The full-study task must review manifest size/query behavior before scaling this representation. Source-quality flags still require honest interpretation; numeric completeness is not physical validity.

Results are retrospective comparisons of currently archived forecasts. They do not establish as-issued performance, BA-wide temperature exposure, prospective alerts or regression superiority. The task supplies no Django page and does not finish Phase 1 by itself.

## Verification

Follow the [concrete implementation plan](../../PHASE1_RELIABILITY_PLAN.md): constraints/immutability; current selection and issue scope; missing/zero/signed values; exact metrics and both samples; one-to-one UTC joins; atomic failure; exact reuse/corruption/staleness; changed-input history; no-write/no-recalculation reads; and independent authentic source/aggregate checks. Trace D=43926 and independently verified DF/source locator plus weather contributors through the persisted run. These checks are planned, not executed application verification.
