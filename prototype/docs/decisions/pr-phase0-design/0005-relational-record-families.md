# ADR-0005: Keep distinct record families and an independent hour spine

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

The developer's review status is preserved. This revision answers the Response below and awaits any further explicit approval; drafting an answer does not satisfy the condition automatically. No application implementation is authorized by this edit.

## Context

The first complete SWPP slice needs a smaller implementation than the final three-authority prototype. Record-family distinctions, source revisions, selected natural keys, and UTC joins remain unchanged. The table below scopes implementation order; it does not remove required full-prototype families.

## Decision

Retain the Phase 0 schema, with surrogate identities, family-specific candidate revision keys, at most one selected revision per logical key, and one independent expected authority-hour spine. Implement the following cumulative tiers.

| Tier | Required model/table groups | Purpose |
|---|---|---|
| First complete SS → DM → BA → SS slice | Authority, AuthorityHour; SourceArtifact, ImportRun, SourceRecord; SeriesDefinition; DemandObservation, PublishedForecastObservation; WeatherStation, WeatherObservation; WeatherProxyDefinition and membership; StationHour, AuthorityWeatherHour; QualityIssue, SelectionDecision; AnalysisRun | Authentic SWPP demand/archived DF and fixed-primary NOAA observations → validated SQLite rows → persisted paired-error metrics/weather context → a database-backed Django page. Provenance, conflicts, QC and selected-revision history are required from the first slice. |
| Full-prototype additions | AggregateGenerationObservation, FuelGenerationObservation, TotalInterchangeObservation, BilateralInterchangeObservation; ModelRun, Prediction, AvailabilityCheck | Complete available 2025 records for all three authorities, distinct grid families, lagged baseline/OLS, feature-constituent availability ledger, frozen inputs, coefficients, and common-sample evaluation. |
| Full-prototype expansion of first-tier tables | Same Authority/Hour/provenance/series/quality/weather/AnalysisRun groups, extended to SWPP/MISO/ERCO, all declared stations, all 2025 intervals, and separately counted warm-up history | Exactly 26,280 expected target authority-hours, with genuine gaps, exclusions, data-quality diagnostics and archived reliability comparisons. A failed coverage gate remains visible. |
| Deferred capabilities; no tables created this semester | Organizations/teams/roles and network access administration; scheduled job/operational monitoring history; authentic release-vintage/forecast-issue catalogs; historical weather-forecast-vintage storage; probabilistic forecast/interval products | One-year multi-user/CN operations or new source capabilities that are not needed for the local retrospective prototype and lack historical evidence today. |

An AnalysisRun stores the first slice's configuration, input-selection references, eligible/excluded counts and metric results. A separate per-hour prediction/model store is unnecessary until the regression/baseline task. Minimal SelectionDecision and QualityIssue records are needed immediately; their presence does not require building an administrative resolution UI.

All originally proposed semester model groups belong to the first two tiers or their expansion. Do not label lineage, missingness, revision handling, weather mappings, or availability checks as future-only conveniences. Table names are logical groups, not a demand to scaffold the entire schema in one migration.

## Alternatives Considered

One wide observation table loses family-specific keys; joining fuel/neighbor candidates directly to hours multiplies rows. Creating all models before the first browser path delays integration feedback. Deferring provenance or quality until later makes the initial result untraceable. Adding speculative multi-user/vintage tables creates unsupported capability.

## Rationale

This preserves the database design while making the first runnable path and the full required scope independently testable. Source lineage and weather QC are real parts of the MVP, rather than documentation detached from the first analytical result.

## Consequences

The first slice still requires several small reviewed model/import tasks. Full-year source records, station/report multiplicity and revisions do not increase target-hour counts. Uniqueness applies to selected observations; immutable candidates need their own revision identity. CN and unavailable historical vintages remain described, not fabricated.

## Verification

Future: `python manage.py test gridforecast.tests.test_eia_import gridforecast.tests.test_weather gridforecast.tests.test_slice` for the first tier; then `python manage.py test gridforecast.tests.test_record_families gridforecast.tests.test_quality gridforecast.tests.test_availability gridforecast.tests.test_modeling` for expansion. Inspect one source-to-screen trace, selected logical uniqueness, rerun idempotency, conflicts, join cardinality, and the full 26,280-row expected spine. No tables or migrations were implemented here.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md).

## Response

Distinguish between:
1. Required MVP tables needed for the first complete SS → DM → BA → SS workflow.
2. Required full-prototype tables needed for all three authorities and data families.
3. Deferred tables that support future capabilities but aren't necessary this semester.
