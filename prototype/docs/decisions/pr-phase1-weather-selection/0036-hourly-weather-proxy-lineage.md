# ADR-0036: Persist versioned weather mappings and exact hourly proxies

**Status:** Approved
**Date:** 2026-11-17
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-17 — Developer stated "All docs are approved, get started on increment A." Both W3 decisions and the concrete plan are approved. Increment B execution still follows completed increment A verification and developer review; approval does not authorize ordinary weather report selection or Git publication. Historical proposal wording below is retained.

**B execution authorization:** 2026-11-17 — After A's actual verification, scoped practical, full/staged diff inspection, ordinary review application and atomic commit/push `9bd3791`, the developer explicitly requested "Go ahead and begin increment b". This starts the already approved B scope; generated-code review, developer participation and B Git publication remain separate.

## Context

Approved ADRs [0005](../pr-phase0-design/0005-relational-record-families.md), [0008](../pr-phase0-design/0008-noaa-weather-proxies.md) and [0029](../pr-phase1-weather-schema/0029-weather-report-schema.md) require versioned mappings, station-hour choices, authority-hour proxies and contributor lineage. W2 preserves the verified ICAO/GHCNh/HOMR inputs, but has no derived tables. [ADR-0035](0035-reviewed-weather-selection.md) proposes the prerequisite review ledger.

Exact integer-tenths candidates do not imply that an average of three stations has one-decimal precision. Rounding during persistence would lose information. Later feature availability checks also need each contributing observation instant, rather than only the hour label or latest timestamp.

## Decision

Propose six additional models: WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun, StationHour, AuthorityWeatherHour and WeatherContributor. Together with ADR-0035's ledger these implement the required first-tier weather groups; they do not add AnalysisRun or model evaluation.

A definition records authority, versioned canonical configuration/digest, effective UTC interval, primary count and minimum usable stations. Its immutable memberships link each verified WeatherStation to ICAO, original HOMR SourceArtifact, exact mapping evidence, ordinal and fixed integer weight unit. The first definition contains exactly KOKC/USW00013967, KICT/USW00003928 and KOMA/USW00014942, each weight unit 1, minimum 2, scoped to the development week. These are analytical mappings supported by saved HOMR evidence, not new claims about historical station geography. No backup substitution or configurable unequal weights are introduced.

One WeatherProxyRun captures a definition, bounded scope, algorithm version, complete input-review snapshot/digest, creation time and deterministic coverage summary. An atomic management-command build creates the run and its entire derived graph, or commits none of them. There is no separately committed pending run for this small local calculation. Identical inputs require exact graph/summary verification and preserve all IDs/times; corruption stops without deletion or repair. Changed reviewed input identities create a separate run and preserve prior evidence.

For every expected mapped station/hour, StationHour links the current reviewed decision, its optional selected candidate, AuthorityHour and run. For every expected authority hour, AuthorityWeatherHour stores the valid proxy or explicit missingness. WeatherContributor links each available selected StationHour to its authority-hour result with exact effective weight when a valid proxy exists. With too few primaries, retain the available contributor lineage but use NULL effective weights and NULL temperature. No raw candidate join may multiply an authority hour.

Persist a valid temperature as an exact rational in Celsius: numerator is the sum of the selected integer-tenths values; denominator is ten times the contributor count. For example, tenths 278 + 228 + 278 produce 784/30 degrees Celsius, not 26.1. Numerator/denominator are jointly NULL below the minimum; a real zero numerator remains numeric zero. Keep the unreduced representation to make its units and contributor count easy to check. For a valid proxy, each contributor's exact weight is 1/count. Use standard-library rational/decimal arithmetic at calculation/display boundaries; no new dependency or binary-float persisted value is needed.

Definition/membership evidence, review identities, source identities and algorithm policy all participate in freshness. A consumer must select an explicit verified current run and obtain at most one authority result per hour. An old run remains historical evidence but cannot silently supply current context after source/review changes. No automatic build, import, review or fallback occurs during ordinary reads.

## Alternatives Considered

- One mutable temperature column on AuthorityHour: loses station membership, review and revision history.
- Recompute from all raw observations for every view: risks multiplied joins, stale evidence and repeated processing.
- Round to tenths or fixed decimal places during storage: introduces a new approximation into equal-weight averages.
- Persist only a maximum observation time or a JSON contributor list: loses straightforward protected joins to individual selected reports. A small contributor table supports future constituent-level availability checks.
- Reuse ImportRun for derived proxies: conflates source ingestion with reviewed local derivation. A completed atomic proxy run has a smaller lifecycle.

## Rationale

The models directly implement approved first-tier groups and required relationships. Immutable run-specific rows make reuse, stale-input detection and independent contributor tracing explicit. Exact rational arithmetic preserves the approved equal-weight mean without selecting an arbitrary rounding precision.

## Consequences

This adds six weather-derived tables and one review table across two increments. Historical runs can repeat a definition/hour, so analytical queries must restrict to one current run; uniqueness within that run prevents multiplied joins. Supported writes validate cross-table agreement with `full_clean()` and service checks. Database constraints protect keys, pointer shapes, positivity and relationships; they cannot enforce every cross-row sum or protect against arbitrary SQL.

The one-week result does not demonstrate annual coverage, BA-wide temperature exposure, as-issued weather availability or regression performance. No database/source evidence is replaced. AnalysisRun, forecast-error metrics and HTTP delivery remain separate tasks.

## Verification

Implement increment B in the [concrete W3 plan](../../PHASE1_WEATHER_SELECTION_PLAN.md): protected mapping evidence, exact rational units/weights, 0/1/2/3 usable stations, current review, atomic build/reuse, graph corruption, changed inputs, scope cardinality and source-linked real-hour checks. Preserve actual contributor observation instants for later availability testing; do not claim that later test has run here.
