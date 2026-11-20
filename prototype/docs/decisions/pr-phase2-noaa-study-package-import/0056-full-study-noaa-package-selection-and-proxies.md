# ADR-0056: Full-study NOAA weather packaging, selection, and multi-authority proxies

**Status:** Approved
**Date:** 2026-11-20
**Decision Owner:** Developer
**Proposed By:** Antigravity
**Supersedes:** None (extends ADRs 0008, 0017, and 0031–0036 for full-study 2024–2025 scope; preserves Phase 1 development packages, commands, and tests unchanged)

**Approval recorded:** 2026-11-20. The developer replied “Both are approved.” approving ADR-0056 (PR #38 and PR #39 scope) and authorizing the bounded 10-station official NOAA HOMR retrieval.

## Context

[ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md) specifies observed-temperature proxies across 13 GHCNh v1.1 stations: 10 primary stations — SWPP (`KOKC`, `KICT`, `KOMA`, min 2 of 3), MISO (`KMSP`, `KDTW`, `KMSY`, min 2 of 3), and ERCO (`KDFW`, `KIAH`, `KSAT`, `KMAF`, min 3 of 4) — plus 3 backups (`KAMA`, `KIND`, `KAUS`) retained for separate sensitivity diagnostics. Under [ADR-0010](../pr-phase0-design/0010-feature-availability.md) and [ADR-0050](../pr-phase2-full-study-eia-sources/0050-full-study-eia-source-package.md), early-January 2025 lagged features (`t−168h` to `t−191h`) require December 2024 warm-up observations alongside full-year 2025 (`[2024-12-01T00:00Z, 2026-01-01T00:00Z)`).

Read-only verification of the developer-supplied local caches established exact baseline facts before any code or network retrieval:

1. **All 26 annual PSV files exist locally** in `capstonePrelim/verification/data/weather/` (`USW*_2024.psv` and `USW*_2025.psv`) with matching `.metadata.json` retrieval records (`2026-10-27` NCEI HTTP 200 hashes and byte sizes verified verbatim). All 26 files share the exact 329-column `HEADER_SHA256` (`39333e797266413db505f2b61f5ef025da90fe7600e05bfb8f24ce5ebccd7910`), and the 3 SWPP 2025 files match [ADR-0030](../pr-phase1-noaa-import/0030-fresh-noaa-source-acquisition.md) / [ADR-0034](../pr-phase1-noaa-import/0034-windows-source-recovery.md) byte for byte.
2. **Exact in-window row and compressed-size measurements:** `[2024-12-01T00:00Z, 2026-01-01T00:00Z)` contains **`15,342`** December 2024 rows plus **`169,465`** 2025 rows = **`184,807`** raw reports. Extracting the full original 329-column header and in-window bytes produces `163,909,438` raw bytes (`156.32 MiB`), which compress with gzip (`compresslevel=6, mtime=0`) to **`13,765,766` bytes (`13.13 MiB`)** across 26 `.psv.gz` files (largest single `.psv.gz`: `KDTW 2025` at `1,100,017` bytes).
3. **10 missing official HOMR responses:** Official HOMR station-identity JSON responses and acquisition sidecars exist locally from ADR-0034 for `KOKC`, `KICT`, and `KOMA`, but are absent for the remaining 10 stations (`KAMA`, `KMSP`, `KDTW`, `KMSY`, `KIND`, `KDFW`, `KIAH`, `KSAT`, `KMAF`, `KAUS`).
4. **Scale and schema constraints in existing Phase 1 weather modules:** Storing all 329 columns in `SourceRecord.raw_payload` for `184,807` rows, storing full 504-hour-style verbose JSON blobs on `123,552` annual station-hour `WeatherSelectionDecision` rows and `WeatherProxyRun.input_evidence`, and running single-row `save()` loops would inflate SQLite and slow unattended `review_demo` startup ([ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md)). Furthermore, [AuthorityWeatherHour](../../../gridforecast/models/weather_proxies.py) currently hardcodes DB constraints `contributor_count <= 3` and `>= 2`, which blocks ERCO's approved 4-primary / minimum-3 policy.

## Decision

Adopt a unified full-study NOAA pipeline spanning **PR #38** (acquisition, frozen package, and 13-field import) and **PR #39** (ERCO schema constraint update, compact streaming selection, and 3-authority proxies):

1. **Bounded 10-Station Official HOMR Acquisition (PR #38):**
   - Acquire only the 10 missing official NOAA HOMR responses (`https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:<ICAO>`) into an external cache directory under [ADR-0034](../pr-phase1-noaa-import/0034-windows-source-recovery.md) controls: official `ncei.noaa.gov` / `www.ncei.noaa.gov` HTTPS only, TLS verification, bounded redirects/timeouts, exclusive output creation, exact UTC request/completion sidecars (`gridforecast-noaa-acquisition-v1`), and single-station `ICAO`/`GHCNH` identity verification.
   - Reuse the 3 existing Nov 17 SWPP HOMR responses and all 26 verified Oct 27 PSV files without re-downloading PSVs or fabricating historical timestamps.

2. **Frozen Offline Full-Study NOAA Package (`prototype/data/study/noaa-2025/`, PR #38):**
   - Commit `manifest.json` (`gridforecast-noaa-study-2025-v1`), 26 compressed full-329-column `.psv.gz` extracts (preserving 100% original raw row bytes across Dec 2024 warm-up and 2025), 26 compact `.locators.csv.gz` tables (`extract_record,parent_record,physical_start,physical_end`), 13 `.homr.json.gz` files, `.gitattributes` (`-text`), and `README.md`.
   - Reuse [noaa_psv.py](../../../gridforecast/ingestion/noaa_psv.py) validation primitives (`HEADER_SHA256`, `psv_records`, `mapping_identity`, `acquisition`), widening UTC year acceptance from `{2025}` to `{2024, 2025}` strictly inside explicit study scope (`[2024-12-01T00:00Z, 2026-01-01T00:00Z)`). Provide thin CLI commands `build_noaa_study` (offline deterministic rebuild from verified local PSVs + HOMRs) and `verify_noaa_study`.

3. **13-Field Projected Annual NOAA Import (`import_noaa_study`, PR #38):**
   - Add parser `noaa-ghcnh-study-2025` (`v1`) for `config.study_settings` (rejecting databases containing `noaa-ghcnh-station-slice` runs, analogous to [eia_study_demand.py](../../../gridforecast/ingestion/eia_study_demand.py)).
   - Project `SourceRecord.raw_payload` to the exact **13 fields** validated by [WeatherObservation.clean()](../../../gridforecast/models/weather.py): `STATION`, `DATE`, `Year`, `Month`, `Day`, `Hour`, `Minute`, `temperature`, `temperature_Measurement_Code`, `temperature_Quality_Code`, `temperature_Report_Type`, `temperature_Source_Code`, and `temperature_Source_Station_ID`.
   - Store full byte traceability in `SourceRecord.original_locator` (`parent_sha256`, `parent_record`, `physical_start`, `physical_end`, `extract_record`, and `raw_sha256` of the exact 329-column raw PSV row bytes from the verified `.psv.gz` extract). Update `WeatherObservation.clean()` and importer checks only if needed to permit `select_related`-friendly verification of the 13 required fields, leaving existing Phase 1 329-column payloads intact and valid.
   - Batch `SourceRecord` and `WeatherObservation` inserts (`bulk_create(batch_size=2000)`) after full validation of every row, remaining strictly non-selecting (`0` `WeatherSelectionDecision` rows on import) with verified idempotent replay.

4. **ERCO Proxy Constraint Update, Compact Annual Weather Selection, and 3-Authority Proxies (PR #39):**
   - **Migration `0017`:** Update `AuthorityWeatherHour` database constraints (`proxy_contributor_count_max` raised from `<= 3` to `<= 4`; `authority_weather_value_shape` relaxed to require `contributor_count >= 2` for valid numeric proxy or `<= 3` for `insufficient_primaries`, while `AuthorityWeatherHour.clean()` and service construction strictly enforce `>= run.definition.minimum_stations`, so SWPP/MISO require `>= 2` of `3` and ERCO requires `>= 3` of `4`).
   - **Compact Annual Weather Selection:** Extend `apply_noaa_study_selection` / `weather_selection.py` (preserving Phase 1 `review_weather_selection` unchanged) to reuse `quality_diagnostics()` and `ranked_proposal()`, compute a deterministic DB-independent streaming SHA-256 digest per scope/cohort in sorted `(station, utc_hour)` order over dispositions (`selected`, `excluded`, `blocked`), persist valid compact `WeatherSelectionDecision` rows (`valid_weather_evidence()` compliant, `bulk_create(batch_size=5000)`), and record developer-approved NOAA digest entries in `prototype/data/study/review_approvals.json` only after inspecting actual computed digests and counts.
   - **Three-Authority Study Weather Proxies (`build_study_weather_proxies`):** Build versioned `WeatherProxyDefinition`, `WeatherProxyMembership`, `WeatherProxyRun`, `StationHour`, `AuthorityWeatherHour`, and `WeatherContributor` graphs for SWPP (3 primaries / min 2), MISO (3 primaries / min 2), and ERCO (4 primaries / min 3) using exact `Fraction` arithmetic, compact digest-bound `WeatherProxyRun.input_evidence` (referencing station decision digests instead of duplicating `123,552` nested review objects), and batched `bulk_create`. Keep backup stations (`KAMA`, `KIND`, `KAUS`) distinct as imported/selected station series without silent substitution into authority composites.

## Alternatives Considered

- **Store all 329 PSV columns and verbose per-slot JSON blobs in SQLite:** Rejected because `184,807` full rows plus duplicated `123,552` station-hour evidence objects (`13` stations across `9,504` Dec 2024 + 2025 hours) would inflate SQLite unnecessarily and slow cold `review_demo` startup ([ADR-0055](../pr-phase2-eia-study-selection-interchange/0055-frozen-study-selection-and-interchange.md) rationale).
- **Drop backup stations (`KAMA`, `KIND`, `KAUS`) from the frozen package:** Rejected because [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md) requires retaining them separately for coverage and sensitivity diagnostics, and compressing all 13 stations takes only `13.13 MiB`.
- **Use existing 114 MB export-then-apply pattern for annual weather:** Rejected because exporting `123,552` station-hours in memory would embed DB PKs and timestamps, breaking fresh-clone unattended `review_demo`.

## Rationale

Retaining compressed full-329-column `.psv.gz` extracts (`13.13 MiB`) preserves every source field offline, while projecting SQLite `SourceRecord.raw_payload` to the 13 temperature-contract fields plus `raw_sha256` mirrors ADR-0055's verified TI pattern. Lifting `AuthorityWeatherHour` to support `<= 4` primaries cleanly aligns the schema with ERCO's approved 4-station proxy rule without duplicating models. Compact streaming digests and batched ORM writes enable reproducible unattended selection and proxy builds under [ADR-0021](../pr-phase0-design/0021-persistent-reviewer-startup.md).

## Consequences

- SQLite database growth, peak RSS memory, and import/selection/proxy build timings for the full 13-station NOAA cohort remain **unbenchmarked estimates until measured on disposable SQLite** during PR #38 and PR #39 verification.
- Requires one approved network step in PR #38 to retrieve only the 10 missing official HOMR JSON responses.
- Preserves existing Phase 1 `import_noaa_slice`, `review_weather_selection`, `build_weather_proxies`, and existing tests unchanged.

## Verification

- **PR #38:** Unit tests for 13-station / 2024–2025 PSV validation, 13-field projection + exact `raw_sha256` against compressed `.psv.gz` bytes, 13-station HOMR verification, import/replay idempotency, malformed/conflicting failure rollback, and dev-DB guard; plus offline `verify_noaa_study` and disposable full-study SQLite import + replay benchmark recording actual timing, DB size, RSS, `PRAGMA integrity_check`, and `PRAGMA foreign_key_check`.
- **PR #39:** Tests for migration `0017` (`ERCO` 4/min-3 acceptance vs. `2`-of-`4` `insufficient_primaries` `NULL` vs. `SWPP`/`MISO` 2/3 acceptance), streaming weather digest determinism across shifted PKs, blocking on `conflicting_raw_identity` / incomplete imports, batched `WeatherSelectionDecision` and `WeatherProxyRun` creation/replay, and updated `current_weather_proxy_run()` / `WeatherObservation` tests; plus full disposable SQLite end-to-end EIA+NOAA build & benchmark prior to developer digest approval.

## Concrete Scope for Approval

### PR #38 (`feat/phase2-noaa-study-package-import`)

| Path | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/noaa_psv.py` | Refactor/parameterize shared helpers and add `build_noaa_study` / `verify_noaa_study` / `read_noaa_study` for 13 stations across Dec 2024 warm-up and 2025 with compact `.locators.csv.gz` and 13-column projection + `raw_sha256`. |
| `prototype/gridforecast/ingestion/noaa_study.py` *(or extension in `noaa_import.py`)* | Annual batched importer & exact replay verifier (`import_noaa_study` / `verify_noaa_study_import`, parser `noaa-ghcnh-study-2025`). |
| `prototype/gridforecast/management/commands/{build_noaa_study,verify_noaa_study,import_noaa_study}.py` | Thin CLI commands for building, verifying, and importing the full-study NOAA package. |
| `prototype/data/study/noaa-2025/*` | Committed frozen package (`manifest.json`, 26 `.psv.gz`, 26 `.locators.csv.gz`, 13 `.homr.json.gz`, `.gitattributes`, `README.md`). |
| `prototype/gridforecast/tests/test_noaa_study.py` | Comprehensive unit + authentic clean-package tests for PR #38. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/decisions/README.md`, `prototype/docs/decisions/pr-phase2-noaa-study-package-import/0056-*.md`, `AI_LOG.md` | Document ADR-0056 approval, NOAA study commands/source terms, verification, and measured disposable benchmark. |

### PR #39 (`feat/phase2-noaa-study-selection-proxies`)

| Path | Expected change |
|---|---|
| `prototype/gridforecast/models/weather_proxies.py`, `migrations/0017_*.py` | Lift `AuthorityWeatherHour` DB check constraints to 4-primary/min-3 ERCO support and validate exact `>= definition.minimum_stations` in `clean()`. |
| `prototype/gridforecast/weather_selection.py`, `prototype/gridforecast/weather_proxies.py` | Add streaming compact weather selection/approval verifier and 3-authority `build_study_weather_proxies` (preserving Phase 1 bounded helpers/tests). |
| `prototype/gridforecast/management/commands/{apply_noaa_study_selection,build_study_weather_proxies}.py` | Thin CLI wrappers for annual weather approval application and 3-authority proxy builds. |
| `prototype/data/study/review_approvals.json` | Add developer-approved NOAA weather digest entry/counts after inspecting disposable benchmark output. |
| `prototype/gridforecast/tests/test_weather_study_selection_proxies.py` | Tests for ERCO 4/min-3 constraints, 13-station digest determinism, blocking rules, compact replay, and 3-authority proxies. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md`, `prototype/docs/PR_PLAN.md`, `AI_LOG.md` | Sync CLI guide, proxy trace, PR status, and measured PR #39 benchmark. |

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [PR roadmap](../../PR_PLAN.md), [AGENTS.md](../../../../AGENTS.md), and [AI_LOG.md](../../../../AI_LOG.md).
