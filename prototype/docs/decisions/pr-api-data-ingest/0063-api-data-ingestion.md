# ADR-0063: Authenticated EIA API v2 and official NOAA HTTP data ingestion

**Status:** Approved
**Date:** 2026-12-06
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md), [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md), [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0022](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md), [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), [ADR-0034](../pr-phase1-noaa-import/0034-windows-source-recovery.md), [ADR-0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md), [ADR-0055](../pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md), and [ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md) by adding an opt-in live API/HTTP acquisition and local import adapter; preserves the offline frozen 2025 study packages, `review_demo`, and existing bulk/PSV importers unchanged)

**Approval recorded:** 2026-12-08. Developer replied "ADR approved", approving ADR-0063 (including its three proposed defaults: combined EIA API v2 + NOAA HTTP scope, Migration 0023 for authentic `"value"`, and Fetch + Verify + Import boundary) and its concrete implementation scope on branch `feat/api-data-ingest`.

## Context

Following PR #55 ([ADR-0062](../pr-retire-phase1-slice/0062-retire-phase1-development-slice.md)), GridForecast operates exclusively on a consolidated 19-command full-study architecture (`SWPP`, `MISO`, `ERCO`) backed by frozen offline 2025 source packages (`prototype/data/study/eia-2025/` and `prototype/data/study/noaa-2025/`). [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) recognized the authenticated EIA Open Data API as a viable alternative for selective retrieval or later source refreshes once backed by a tested route, facet, query, ordering, pagination, credential-hygiene, and vintage-isolation contract.

Supporting live API/HTTP acquisition without weakening GridForecast's provenance, validation, or deterministic reviewer startup reveals two concrete constraints in the current models (`prototype/gridforecast/models/`):

1. **`SourceRecord` JSON leaf restriction:** [`SourceRecord.clean()`](../../../gridforecast/models/provenance.py) enforces `_raw_tree_valid()`, requiring every leaf value inside `raw_payload` and `original_locator` to be `str` or `None` (no raw JSON integers, floats, or booleans).
2. **Electricity `source_value_field` and bilateral validation restrictions:** `AggregateGenerationObservation`, `FuelGenerationObservation`, and `TotalInterchangeObservation` ([`models/electricity.py`](../../../gridforecast/models/electricity.py)) enforce database `CheckConstraint`s restricting `source_value_field` to bulk CSV and workbook column headers (`"Net Generation (MW)"`, `"Net generation"`, `"Total Interchange (MW)"`, `"Total interchange"`, `"Net Generation (MW) from ..."`, and `"NG: ..."`). In addition, `_validate_bilateral_source()` only recognizes bulk CSV or workbook keys. Retaining authentic EIA API v2 JSON keys (`period`, `respondent`, `type` / `fueltype`, `fromba`, `toba`, `value`, `value-units`) therefore requires a targeted schema migration (`0023`) and validator update.

## Decision

Add an opt-in, two-stage HTTP/API acquisition and offline local import adapter for EIA Open Data API v2 and NOAA NCEI GHCNh/HOMR while keeping the frozen 2025 study workflow strictly offline and unchanged:

### 1. Preserve offline frozen `review_demo` and isolate API ingestion as opt-in CLI commands
- `python manage.py review_demo`, normal Django startup, and all read-only `@require_safe` HTTP endpoints remain 100% offline, key-free, and bound to `prototype/data/study/` and `db.study.sqlite3` ([ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md), [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md), [ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md)).
- API ingestion runs only via explicit Django management commands targeting a separate SQLite database or explicitly isolated vintage/window `ImportRun`s. It never modifies `prototype/data/study/` or overwrites the graded 2025 `PreparationState`.

### 2. Two-stage Fetch-to-Cache (`fetch_*`) + Deterministic Offline Import (`import_*`)
Following [ADR-0022](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md), [ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md), and [ADR-0034](../pr-phase1-noaa-import/0034-windows-source-recovery.md), separate network retrieval from database import:

- **Stage 1 — Authenticated/HTTPS Acquisition (`fetch_eia_api`, `fetch_noaa_ghcnh`):**
  - Require explicit half-open UTC window flags `--start-utc` and `--end-utc` (`[start_utc, end_utc)`), allow-listed `--authorities` (default `SWPP,MISO,ERCO`), `--families` (`region`, `fuel`, `interchange`, `all`), `--stations` (defaulting to the 13 approved stations from [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md)/[ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)), and `--output-dir` (defaulting to gitignored `prototype/data/api_cache/<vintage-id>/`).
  - Use the existing pinned `requests==2.34.2` dependency only (no new dependencies per [ADR-0013](../pr-phase0-design/0013-python-dependencies.md)).
  - Persist deterministic gzipped raw source payloads alongside `manifest.json` (`gridforecast-eia-api-v2-bundle-v1` / `gridforecast-noaa-http-bundle-v1`) and sanitized acquisition sidecars recording sanitized public URL, UTC request-start and completion timestamps, HTTP status code, whitelisted public headers, raw byte size, SHA-256 digest, pagination totals, and query contract using exclusive directory/file creation.
- **Stage 2 — Deterministic Offline Import (`import_eia_api`, `import_noaa_api`):**
  - Operate strictly offline from a local bundle directory; verify manifest structure, schema version, and SHA-256 digests before touching the database.
  - Populate `Authority` / `AuthorityHour` (`America/Chicago` DST for `SWPP`/`ERCO`; fixed `UTC-05:00` for `MISO` per [ADR-0007](../pr-phase0-design/0007-time-conventions.md)), `SourceArtifact`, `SourceRetrieval`, `ImportRun` (distinct parser identifiers `eia930-api-v2-region`, `eia930-api-v2-fuel`, `eia930-api-v2-interchange`, `noaa-ghcnh-http-v1`, preserving existing `DEVELOPMENT_PARSERS` guards), `SourceRecord`, candidate observation rows, and `QualityIssue` rows.
  - Remain **strictly non-selecting** (`0` `SelectionDecision` or `WeatherSelectionDecision` rows created on import per [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md)/[ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md)), and preserve exact `(artifact, parser_name, parser_version, configuration_sha256)` repeat-import idempotency.

### 3. EIA Open Data API v2 route, pagination, timestamp, and payload contract
- **Strict HTTPS base:** `https://api.eia.gov/v2/`
  - `electricity/rto/region-data/data/` -> `D`, `DF`, `NG`, and `TI` (`facets[respondent][]`, `facets[type][]`, `frequency=hourly`, `data[0]=value`).
  - `electricity/rto/fuel-type-data/data/` -> `FUEL_*` mapped strictly to `FUEL_GENERATION_SOURCE_FIELDS` (`COL`, `NG`, `NUC`, `OIL`, `WAT`, `PS`, `SUN`, `SNB`, `WND`, `WNB`, `BAT`, `OES`, `UES`, `GEO`, `OTH`, `UNK`); unexpected or unmapped fuel codes fail closed or record an explicit diagnostic rather than being silently dropped.
  - `electricity/rto/interchange-data/data/` -> `BI` (`facets[fromba][]`, `frequency=hourly`, `data[0]=value`), retaining reported `fromba`, `toba`, and signed `value`.
- **Deterministic Pagination & Completeness:** Request `length=5000` (`offset=0, 5000, ...`) with explicit deterministic sorting (`sort[0][column]=period&sort[0][direction]=asc` plus deterministic secondary facet sort). Verify that received row counts match `int(response.total)` across complete non-overlapping pages and fail closed on truncated, missing, or duplicate page boundaries.
- **Timestamp Conversion & Pre-Implementation Live Anchor Probe:** Parse API `period` (`YYYY-MM-DDTHH`) as UTC hour-ending and subtract 1 hour (`period_utc - 1h`) per [ADR-0007](../pr-phase0-design/0007-time-conventions.md), retaining verbatim `period` inside `SourceRecord.raw_payload`. Before finalizing parser constants during implementation, run a developer-authorized bounded live probe against known 2025 bulk anchors (`SWPP` `43,926 MW`, `2025-01-01T00:00Z` boundary, and DST transitions) to confirm live `period`, `value-units`, and `fromba`/`toba` sign semantics empirically.
- **Payload & Numeric Integrity:** Retain authentic EIA API v2 JSON keys in `SourceRecord.raw_payload` with scalar leaves converted to canonical strings (preserving `None` as `None`) to satisfy `_raw_tree_valid()`, store page/row locators plus `raw_row_sha256` in `original_locator`, and bind raw bundle/page bytes SHA-256 on `SourceArtifact`. Parse `value` strictly via `parse_whole_mw()`; `None`/blank values record `QualityIssue(MISSING)` (never `0` or interpolated); unexpected `value-units` (not `"megawatthours"`) or non-integer decimals raise explicit errors or `QualityIssue` diagnostics.

### 4. NOAA NCEI official HTTPS acquisition contract
- Reuse the official unauthenticated HTTPS endpoints established in [ADR-0034](../pr-phase1-noaa-import/0034-windows-source-recovery.md) and [ADR-0056](../pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md):
  - GHCNh v1.1 by-year PSV (`https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/{year}/psv/GHCNh_{ghcnh_id}_{year}.psv`) for the 13 approved stations (`10` primary + `3` backup) across calendar years intersecting `[start_utc, end_utc)`.
  - HOMR station-identity JSON (`https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:{icao}`) enforcing single-station `ICAO`/`GHCNH` identity verification.
- Reuse [`noaa_psv.py`](../../../gridforecast/ingestion/noaa_psv.py) validation (`HEADER_SHA256`, 13-field `raw_payload` projection + `raw_sha256`, `parse_temperature_tenths`) parameterized for explicit requested UTC windows, requiring zero weather schema changes.

### 5. Targeted electricity schema and validator extension (Migration `0023`)
- Add `EIA_API_VALUE_FIELD = "value"` to allowed `source_value_field` choices and database `CheckConstraint`s on `AggregateGenerationObservation`, `FuelGenerationObservation`, and `TotalInterchangeObservation` (`migrations/0023_eia_api_source_value_fields.py`), keeping all existing bulk CSV/workbook tokens intact and adding zero new models or tables.
- Extend `_validate_observation()` in [`models/electricity.py`](../../../gridforecast/models/electricity.py) to verify `respondent` (and `fueltype` for `FUEL_*`) consistency when `source_value_field == "value"`, and extend `_validate_bilateral_source()` to recognize EIA API v2 `fromba`, `toba`, `period`, and `value` fields alongside bulk CSV and workbook shapes.

### 6. Security, credential hygiene, and network guardrails
Following [ADR-0014](../pr-phase0-design/0014-local-security.md):
- Read `EIA_API_KEY` solely from `os.environ.get("EIA_API_KEY")` when executing `fetch_eia_api`; document a placeholder in `prototype/.env.example` without adding `.env` auto-loading or `python-dotenv`.
- Strip/redact `api_key` query parameters from every persisted URL (`SourceRetrieval.source_url`, manifests, sidecars), stdout/stderr message, log entry, and exception string.
- Enforce strict HTTPS host allow-lists (`api.eia.gov`, `www.ncei.noaa.gov`, `ncei.noaa.gov`), TLS certificate verification (`verify=True`), `allow_redirects=False` on authenticated EIA requests (preventing credential leakage via cross-host redirects; bounded same-host redirects only for unauthenticated NOAA endpoints), explicit `(connect, read)` timeouts (e.g., `(10, 60)` seconds), bounded exponential backoff on HTTP `429`/`5xx` honoring `Retry-After` up to a cap, per-response and total-bundle byte limits, and gitignored `prototype/data/api_cache/`.

## Alternatives Considered

- **Stream HTTP responses directly into SQLite ORM without saving raw bundles:** Rejected because it violates [ADR-0022](../pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md)/[ADR-0023](../pr-phase1-task-b-provenance/0023-import-transformation-identity.md) raw-byte provenance, prevents offline deterministic replay, and couples network failures to partial DB state.
- **Remap EIA API v2 JSON keys to synthetic bulk CSV column headers (`"Demand (MW)"`, `"Net Generation (MW)"`) to avoid Migration `0023`:** Rejected because storing fabricated bulk CSV headers inside `SourceRecord.raw_payload` misrepresents the authentic API response shape and weakens `/trace/` auditability.
- **Use NOAA NCEI Access Data Service (`/access/services/data/v1`) JSON/CSV instead of GHCNh v1.1 by-year PSVs:** Rejected because GHCNh v1.1 PSVs already have a tested 329-column `HEADER_SHA256` contract, exact Celsius parsing, and quality-code lineage in [`noaa_psv.py`](../../../gridforecast/ingestion/noaa_psv.py).
- **Auto-select API observations on import or trigger HTTP refreshes during `review_demo` startup:** Rejected because it breaks [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md)/[ADR-0024](../pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md) explicit revision selection and [ADR-0017](../pr-phase0-design/0017-data-evidence-packaging.md)/[ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md)/[ADR-0059](../pr-phase5-review-demo/0059-persistent-review-demo-startup.md) offline clean-clone startup guarantees.

## Rationale

A two-stage fetch/import architecture preserves GridForecast's strict separation between source acquisition, offline verification/import, and explicit revision selection while avoiding new external dependencies and keeping the graded 2025 `review_demo` snapshot untouched. Extending `source_value_field` via one targeted `CheckConstraint` migration preserves authentic API JSON field names in `SourceRecord.raw_payload` without adding new tables or altering existing bulk/study records.

## Consequences

- **Benefits:** Enables selective, reproducible retrieval of post-2025 or targeted UTC windows using authentic official endpoints with full SHA-256 provenance, `api_key` redaction, and zero disruption to offline `review_demo`.
- **Limitations & risks:**
  - `fetch_eia_api` requires a developer-supplied `EIA_API_KEY` environment variable (never needed by `review_demo`, offline `import_*`, or automated tests).
  - Live EIA API v2 responses reflect current archive revisions rather than historical as-issued release times ([ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md), [ADR-0010](../pr-phase0-design/0010-feature-availability.md)).
  - Adding Migration `0023` advances the Django migration graph beyond `0022_modeling_residual_and_closer_lag_comparators`, requiring `migrate` and verification of warm `review_demo` handling on existing `db.study.sqlite3` files.
  - Downstream selection, proxy, reliability, and modeling orchestration for non-2025 API windows is intentionally out of scope for this ingestion ADR and deferred to a subsequent ADR if needed.

## Verification

- **Pre-implementation live parity probe (developer-authorized):** Run a bounded read-only probe against `api.eia.gov/v2/` for a narrow 2025 window (`2025-07-07T00:00:00Z`–`2025-07-08T00:00:00Z` plus `2025-01-01T00:00:00Z` boundary) and compare `period`, `value-units`, `fromba`/`toba` signs, and `response.total` against frozen 2025 bulk anchors before finalizing parser assumptions.
- **Offline mocked-HTTP unit and integration tests (`test_eia_api.py`, `test_noaa_http.py`, `test_electricity.py`):**
  - Pagination completeness (`response.total` mismatch, truncated page, duplicate offset/period).
  - Security and credential hygiene (`api_key` stripped from `SourceRetrieval.source_url`, manifests, sidecars, stdout/stderr, logs, and raised exceptions; non-allowlisted host rejection; `allow_redirects=False` on EIA requests; HTTP `429`/`5xx` bounded retry and failure).
  - Payload and constraint validation (`_raw_tree_valid()`, `parse_whole_mw()` missing/`None` -> `QualityIssue(MISSING)`, unexpected units, unmapped fuel codes, bilateral `fromba`/`toba` validation, Migration `0023` `CheckConstraint` acceptance/rejection).
  - Idempotency and non-selection (`0` `SelectionDecision` / `WeatherSelectionDecision` rows on import; repeat import returns `reused=True` with zero new `SourceRecord`/observation rows).
- **Regression checks:** `manage.py check`, `manage.py check --settings=config.study_settings`, `manage.py makemigrations --check --dry-run`, full `manage.py test gridforecast.tests`, and `review_demo --verify-only` / fresh-DB check.

## Concrete Scope for Approval

*(No code or schema changes are authorized until this ADR and concrete implementation scope are approved.)*

| Path | Planned Change |
|---|---|
| `prototype/gridforecast/models/electricity.py`, `prototype/gridforecast/migrations/0023_eia_api_source_value_fields.py` | Add `"value"` (`EIA_API_VALUE_FIELD`) to `CheckConstraint`s/choices and extend `_validate_observation()` / `_validate_bilateral_source()` for EIA API v2 fields. |
| `prototype/gridforecast/ingestion/http_client.py` | Shared HTTPS fetch helper using `requests==2.34.2`: host allow-list, TLS verification, `allow_redirects=False` option, timeouts, `429`/`5xx` bounded backoff, byte caps, and `api_key` redaction. |
| `prototype/gridforecast/ingestion/eia_api.py` | EIA API v2 bundle fetcher/verifier (`region-data`, `fuel-type-data`, `interchange-data`) and offline non-selecting importer with exact replay verification. |
| `prototype/gridforecast/ingestion/noaa_http.py` | Official NCEI GHCNh v1.1 PSV + HOMR HTTPS bundle fetcher/verifier and offline window-parameterized importer reusing `noaa_psv.py`. |
| `prototype/gridforecast/management/commands/{fetch_eia_api,import_eia_api,fetch_noaa_ghcnh,import_noaa_api}.py` | Thin CLI management commands for Stage 1 acquisition and Stage 2 offline import. |
| `prototype/.env.example`, `.gitignore` | Document `EIA_API_KEY` placeholder (without auto-loading `.env`) and gitignore `/prototype/data/api_cache/`. |
| `prototype/gridforecast/tests/{test_eia_api,test_noaa_http,test_electricity}.py` | Mocked-HTTP unit/integration tests, security/redaction checks, Migration `0023` tests, and idempotency tests. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Document opt-in API commands, update migration/command counts, index approved ADR-0063, and log implementation/verification. |

## Open Decisions for Developer Review

| Topic | Proposed Default | Alternative |
|---|---|---|
| Scope bundling | Implement both EIA API v2 and NOAA HTTP ingestion together in one feature PR | Implement EIA API v2 first, deferring NOAA HTTP ingestion |
| Electricity `source_value_field` contract | Migration `0023` allowing authentic `"value"` on generation/interchange models | Zero-migration adapter remapping API fields to legacy CSV column headers |
| Downstream pipeline scope | Fetch + Verify + Import + 2025 parity only in this PR; defer post-2025 selection/proxy/modeling orchestration to a follow-up ADR | Include post-2025 selection/proxy/modeling support in the same PR |
