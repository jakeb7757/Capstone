# ADR-0048: Import reported bilateral interchange for the SWPP development week

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR approved” to the request for approval of this decision and its implementation scope.

## Context

[ADR-0047](../pr-phase2-bilateral-interchange/0047-bilateral-interchange-storage.md) adds signed bilateral candidates keyed by reporting authority, counterparty code, UTC hour, and source record. EIA publishes bilateral reports in the six-month INTERCHANGE CSV. The existing BALANCE development package carries reported total interchange. The Phase 2 roadmap calls for a bounded bilateral import before reviewed selection and full-study ingestion. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

A read-only probe verified the saved EIA July–December 2025 INTERCHANGE parent against its acquisition metadata. The parent is 104,382,552 bytes, SHA-256 `6e9a627d9266975a65cf6a14f39a532332288d06c0ec1c228200585beecf13be`, retrieved October 27, 2026 at 12:57:13 UTC. The original header and 1,848 SWPP rows total 148,828 bytes and compressed to 13,333 bytes in memory. All 11 counterparties had 168 distinct hours. The source includes 583 negative, 200 zero, and 1,065 positive values. At `2025-07-07T00:00Z`, SWPP reported `-157` MW with MISO at parent record 1085892. MISO's `157` MW report with SWPP appears at parent record 610930.

## Decision

Extend the [ADR-0026](../pr-phase1-eia-import/0026-eia-balance-csv-contract.md) raw-byte package pattern to the official July–December INTERCHANGE CSV. Use a development package at `prototype/data/development/eia-interchange-swpp-2025-07-07_2025-07-14/` with `interchange.csv.gz`, `records.json`, and `retrieval.json`. Preserve the exact header and all SWPP rows with canonical UTC start in `[2025-07-07T00:00Z, 2025-07-14T00:00Z)` in parent order, including blank, invalid, repeated, and conflicting MW cells. Keep the full payload and map each extract record to its original logical ordinal and physical line span. The header is record 1. Reuse the strict UTF-8 CSV parser and UTC hour-ending conversion. Use the distinct record namespace `eia930-interchange-csv-v1`. Validate the official public source URL, the parent/extract identities, and saved retrieval evidence. Make a deterministic local builder that requires the original parent, expected SHA-256, and saved metadata.

Declare the expected development counterparties in the versioned scope as AECI, EPE, ERCO, MISO, PNM, PSCO, SIKE, SPA, SPC, WACM, and WAUW. This roster comes from the saved development week. Validate reporter, counterparty, and hour on every row, including rows with rejected numeric text. Refuse undeclared counterparties and out-of-scope reporters or hours. The denominator is 168 SWPP authority-hours and 1,848 expected counterparty-hour keys. Show each declared series even if its input is entirely absent. Annual neighbor rosters, workbook columns, and the use of workbook supplements remain decisions for full-study ingestion.

Add `import_eia_bilateral_interchange_slice` with the committed package as its default and explicit `--source`, `--manifest`, and `--retrieval` overrides. Require the four reported source fields by their exact names: `Balancing Authority`, `Directly Interconnected Balancing Authority`, `UTC Time at End of Hour`, and `Interchange (MW)`. Preserve additional source columns. Verify the declared and actual headers before database writes. Use parser `eia930-interchange-bi-slice`, version `1`, with the package and parent hashes, declared scope, CSV/locator/time contracts, product `BI`, and exact whole-MW rule in its transformation configuration. Signed values preserve the SWPP reporting perspective. The SWPP-to-MISO row stays on the SWPP spine, with no MISO-to-SWPP candidate inferred from it. Total interchange continues to come from the reported total field in BALANCE.

Reuse the [ADR-0027](../pr-phase1-eia-import/0027-eia-import-execution.md) run lifecycle and provenance registration. Reuse the existing SWPP authority and 168-hour spine. Use a stable definition per declared counterparty and save a raw record for each source row. Register whole-MW candidates and field diagnostics on the affected counterparty-hour using the existing numeric, conflict, and validation rules. A blank source cell produces a missing-value issue. An absent counterparty-hour has no raw row for that key and appears explicitly in the per-counterparty gap list. Report source rows, represented hours, expected and represented counterparty-hours, candidate counts, and numeric issue counts overall and by counterparty, plus original load conflict count. Counts of candidate rows can exceed represented keys when multiple source rows report the same key.

Load new data atomically and retain failed run status and provenance on a catchable load failure. Refuse reuse of pending and failed runs. Verify exact raw record and locator membership, candidate membership and values, required numeric rejection evidence, and consistency of the saved summary before reusing a succeeded import. Check that the BI run owns only BI candidates. Existing BALANCE command contracts, summaries, and reviewed decisions keep their current behavior. The importer ends at candidate and diagnostic registration. Reviewed selection is a later task.

## Alternatives Considered

- Use a direct import of the national archive for development. It would require each developer to supply the large parent and its matching metadata. The small frozen slice supports the current offline development workflow.
- Reuse the BALANCE artifact or derive bilateral values from reported totals and reverse reports. Neither can supply the original SWPP neighbor rows, their locators, or their independently reported values.
- Use counterparties observed in each incoming file as the denominator. An entirely missing series would disappear from coverage reporting.
- Introduce a standalone importer with its own run lifecycle. That would duplicate the transaction and verified-reuse behavior already exercised by the BALANCE imports.

## Rationale

A named INTERCHANGE package retains the original evidence and works offline after project setup. Sharing the CSV and run-lifecycle code limits the change. A declared development roster exposes missing series and keeps row counts distinct from coverage counts. The reporter and signed value stay attached to each original row.

## Consequences

The package adds a small authentic development fixture and locators. A later official archive revision can prevent exact reconstruction if the stored parent hash no longer matches. The 11-counterparty scope applies to this specific week. The importer records source coverage and numeric validity, while full-year quality gates, cross-reporter consistency, and analytical eligibility require later work under [ADR-0009](../pr-phase0-design/0009-quality-gates.md). A partial or failed recorded run requires inspection under ADR-0027.

## Verification

- Build from the hash-verified archived parent and check the gzip, manifest, retrieval sidecar, and parent locators. Test invalid headers, altered hashes or locator maps, wrong reporter, undeclared/self counterparty, out-of-range hour, and refusal to overwrite differing outputs.
- Import the authentic package into disposable SQLite. Reconcile 168 SWPP hours, 1,848 represented counterparty-hours and candidates, all 11 counts, signed totals, and the `-157` MW source trace. Test reported zeros, blanks, malformed and fractional values, absent pair-hours and wholly absent series, and equal or conflicting repeated keys.
- Exercise failed-run rollback, pending/failed refusal, exact successful replay, and reuse refusal after corrupt evidence or unexpected candidate membership. Compare prior BALANCE run and reviewed selection identities and the prepared reliability response on a disposable copy. Check SQLite integrity, foreign keys, and the ordinary database digest.
- Run `manage.py check`, `manage.py makemigrations --check --dry-run`, and the EIA package/import, electricity, authority-spine, selection, and slice tests, including the new bilateral import tests. Inspect the package, documentation links, and `git diff --check`.

## Implementation scope for approval

| Files | Expected change |
|---|---|
| `prototype/gridforecast/ingestion/eia_csv.py` | Extend the existing package reader and builder with the distinct INTERCHANGE contract and byte-preserving locator map. |
| `prototype/gridforecast/ingestion/eia_import.py`, `prototype/gridforecast/ingestion/electricity.py` | Reuse provenance and the run lifecycle. Register BI candidates and check exact replay and counterparty-hour coverage. |
| `prototype/gridforecast/management/commands/build_eia_bilateral_interchange_slice.py`, `prototype/gridforecast/management/commands/import_eia_bilateral_interchange_slice.py` | Expose the local builder and database importer. |
| `prototype/data/development/eia-interchange-swpp-2025-07-07_2025-07-14/{.gitattributes,README.md,interchange.csv.gz,records.json,retrieval.json}` | Add the attributed and verified offline development package and preserve manifest bytes across checkouts. |
| `prototype/gridforecast/tests/test_eia_bilateral_import.py` | Verify the package, candidate registration, coverage, failure behavior, and exact replay. |
| `prototype/README.md`, `prototype/docs/DJANGO_GUIDE.md` | Document the bounded importer and source-to-candidate trace. |
| This ADR, `prototype/docs/decisions/README.md`, `AI_LOG.md` | Record the decision, approval, and verification. |
