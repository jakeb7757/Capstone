# ADR-0041: Store reported generation by fuel as exact whole MW

**Status:** Approved

**Date:** 2026-11-19

**Decision Owner:** Developer

**Proposed By:** Codex

**Approval recorded:** 2026-11-19. The developer replied “ADR Approved, you're good to go,” approving this decision and its implementation scope.

## Context

[ADR-0005](../pr-phase0-design/0005-relational-record-families.md) requires a separate generation-by-fuel record family. [ADR-0003](../pr-phase0-design/0003-eia-data-ingestion.md) uses official EIA-930 BALANCE CSVs and workbook supplements. [ADR-0038](../pr-phase2-aggregate-generation/0038-aggregate-generation-storage.md) approves whole-MW storage for aggregate net generation. Fuel generation needs its own precision and identity decision because a source row can report several fuels, and the EIA code `NG` means natural gas within the fuel family. [EIA-930 data documentation](https://www.eia.gov/electricity/930-content/about.html)

A read-only profile verified the two cached 2025 BALANCE CSVs against their retrieval hashes and the three cached authority workbook extracts against their original workbook and extract hashes. All populated reported fuel cells passed exact signed whole-MW validation. Values ranged from −6,115 to 54,902 MW. Among the 16 reported fuel categories, the two formats agreed at every overlapping 2025 authority-hour, including blank fields. Counting the BALANCE rows plus workbook-only boundary rows reproduced the feasibility audit's total of 217,641 populated 2025 fuel cells.

| Authority | Populated 2025 fuel cells | Categories with a reported value in 2025 | Workbook-only 2025 authority-hours | Negative 2025 fuel cells |
|---|---:|---:|---:|---:|
| SWPP | 70,080 | 8 | 6 | 0 |
| MISO | 69,555 | 8 | 5 | 4,659 |
| ERCO | 78,006 | 9 | 6 | 8,702 |

The committed SWPP development extract has 168 authority-hours, 1,344 populated fuel cells across eight categories, and 204 reported zeros. At parent record `216567`, with UTC interval start `2025-07-07T00:00Z`, natural gas is 17,636 MW and wind without integrated battery storage is 5,766 MW. Wind with integrated battery storage is blank at that hour.

## Decision

Add a `fuel_generation` family to `SeriesDefinition` with one product per EIA code, using `FUEL_<code>` as the internal product. `FUEL_NG` identifies natural gas and `NG` continues to identify aggregate net generation. Use the existing unique series key of authority, family, and product and require MW units. Accept the following reported field pairs. Preserve the exact field name and raw payload in the lineage.

| EIA code | Reported BALANCE field suffix after `Net Generation (MW) from ` | Reported workbook field |
|---|---|---|
| COL | Coal | `NG: COL` |
| NG | Natural Gas | `NG: NG` |
| NUC | Nuclear | `NG: NUC` |
| OIL | All Petroleum Products | `NG: OIL` |
| WAT | Hydropower Excluding Pumped Storage | `NG: WAT` |
| PS | Pumped Storage | `NG: PS` |
| SUN | Solar without Integrated Battery Storage | `NG: SUN` |
| SNB | Solar with Integrated Battery Storage | `NG: SNB` |
| WND | Wind without Integrated Battery Storage | `NG: WND` |
| WNB | Wind with Integrated Battery Storage | `NG: WNB` |
| BAT | Battery Storage | `NG: BAT` |
| OES | Other Energy Storage | `NG: OES` |
| UES | Unknown Energy Storage | `NG: UES` |
| GEO | Geothermal | `NG: GEO` |
| OTH | Other Fuel Sources | `NG: OTH` |
| UNK | Unknown Fuel Sources | `NG: UNK` |

Use a distinct `FuelGenerationObservation` model with protected references to the series, authority-hour, and source record. The candidate key is series, authority-hour, and source record. This permits multiple fuels from one retained row and distinct revisions for the same fuel at the same hour. Require matching series and hour authorities, an exact reported field for the series' fuel, and numerical agreement with the retained raw value. Use the existing observation validation and immutability rules. Enforce allowed series products, supported field names, and candidate uniqueness in SQLite. Check the field-to-product match during model validation because it uses the related series.

Store normalized MW as a Django `BigIntegerField` using `parse_whole_mw()`. Preserve reported negatives and zeros exactly. Blanks, malformed values, values outside signed 64-bit range, and fractional MW are ineligible for numeric candidates. Preserve those tokens in the raw evidence for future import diagnostics. Adjusted and imputed fields stay in the raw payload. Keep categories distinct, including the paired solar and wind categories.

## Alternatives Considered

- Store bare EIA codes in `product`. The family would make the composite key unique, but both aggregate generation and natural gas would carry the product label `NG` in code and audit output.
- Add a separate fuel table or a nullable fuel field on every series. Either design introduces another representation of the fuel code or requires changing the series key. The reported categories fit the existing series key directly.
- Use a fixed-scale decimal or a float. The cached source provides no basis for choosing a fractional scale, and a float cannot guarantee exact representation.

## Rationale

One series per reported category preserves the source distinctions and allows several candidate records to share the existing authority-hour and source record. Signed integers preserve the observed precision and reuse a validator already exercised for other electricity families. The selected family can later be queried by authority, interval, and fuel before joining to the expected-hour spine.

## Consequences

The scope covers candidate storage and validation. Import execution, reviewed candidate selection, authority-specific coverage eligibility, and analytical reduction each remain future work under their governing decisions. A blank column by itself establishes neither zero generation nor eligibility for a coverage denominator. [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) · [ADR-0009](../pr-phase0-design/0009-quality-gates.md)

SQLite may rebuild the series table when its check constraint changes. A future archive with fractional reported MW would need a precision decision before those values can become numeric candidates.

## Verification

After approval, test that several fuels from one raw row share one hour, equal and conflicting revisions keep distinct source links, and duplicate candidate keys fail. Test exact reported source-field matching for both formats, rejection of adjusted and imputed fields, family and authority validation, source agreement and immutability, signed zeros and negatives, and blank and fractional rejection. Use the two authentic SWPP values above for a model-level trace against the original reported columns.

Run the electricity, authority-spine, and selection tests, then `test_eia_import` and `test_slice` for the existing source-to-HTTP path. Run Django's system check and migration-drift check. Apply the migration to a disposable copy of a prepared database and verify that existing records, foreign keys, and the reliability response are preserved.

## Implementation scope

- `prototype/gridforecast/models/electricity.py` and `prototype/gridforecast/models/__init__.py` for the fuel series and candidate model.
- `prototype/gridforecast/migrations/0011_fuel_generation.py` for the candidate table and series constraints.
- `prototype/gridforecast/tests/test_electricity.py` and `prototype/gridforecast/tests/test_authority_spine.py` for model behavior, the authentic values, and discovery.
- This ADR, `prototype/docs/decisions/README.md`, and `AI_LOG.md` for the approval, index, and verification.
