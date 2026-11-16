# Authentic EIA development slice — SWPP July 7–13, 2025 UTC

This is a **development input**, not the final full-study dataset. It contains 168 saved EIA BALANCE records for SWPP, targeting UTC interval starts `[2025-07-07T00:00Z, 2025-07-14T00:00Z)`. All 65 original CSV fields are retained; only reported demand and archived published demand forecasts are normalized by this task. Generation/interchange fields remain raw evidence, not implemented observation families.

Source: U.S. Energy Information Administration, Form EIA-930 BALANCE July–December 2025 data, archived October 27, 2026. [EIA's reuse policy](https://www.eia.gov/about/copyrights_reuse.php) permits redistribution of its government information products with acknowledgment; protected third-party material and logos are separate. This package includes data and provenance only.

EIA explains that data may be revised after initial dissemination and encourages users to assess source suitability in its [Information Quality Guidelines](https://www.eia.gov/about/information_quality_guidelines.php). Source accuracy/completeness and historical forecast issue time are not guaranteed by this package. A successful import verifies processing and package consistency, not physical accuracy, as-issued history, coverage of other periods or forecast performance.

## Files and source lineage

| File | Role | Bytes | SHA-256 |
|---|---|---:|---|
| [balance.csv.gz](balance.csv.gz) | Original header + selected raw parent-record byte spans, gzip level 6, mtime 0, empty stored filename | 7,962 | `f830eabd09abf5a4ba2b8ac2d86bd03b06d827203e428b507b299b2327b26345` |
| [records.json](records.json) | Scientific source/record map, hashes/sizes, fixed scope and parser contracts | 27,866 | `c6dbd3e39ac727ba8901da80ff33bbdc708df23315f0315c76e7d61ae56249dc` |
| [retrieval.json](retrieval.json) | Saved official parent acquisition, separate from transformation identity | 805 | `b3d9c70e6077d5be14c8347842f3ca6ef5aa6f2c1ad0f4781c847fc140cb3779` |

The three input files total **36,633 bytes**, before this README. The gzip expands to **39,621 exact parent bytes**. Sidecars use UTF-8/ASCII JSON with LF newlines. Do not edit/reformat them or replace the frozen package with a fresh upstream download. Hash differences are different evidence, not permission to repair an existing import.

**Checkout protection:** The dataset-local [.gitattributes](.gitattributes), explicitly approved November 14, disables Git text conversion for the three hashed inputs only. Actual Git checkout-filter checks under core.autocrlf=true, core.autocrlf=false and a CRLF eol setting preserved all three original hashes (nine comparisons). No input bytes or Git configuration changed. These checks verify Git byte preservation, not native execution on another operating system or source/vintage authenticity.

Parent: [EIA930_BALANCE_2025_Jul_Dec.csv](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2025_Jul_Dec.csv), 48,256,021 bytes, SHA-256 `1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1`. Original saved retrieval UTC is **2026-10-27T12:57:09+00:00**. Public response headers, including Last-Modified, and the saved acquisition-metadata hash are retained in retrieval.json. Accessing/building this package does not manufacture a new retrieval event. No EIA API call is part of this workflow.

The compressed extract is a **local derivation**, not the bytes returned by the parent URL. Database provenance creates a parent SourceArtifact/SourceRetrieval and a separate extract SourceArtifact; manifest/configuration and original locators connect them. An independent construction audit compared all extracted physical spans against the hash-matching parent. Offline import checks the saved package and manifests; it cannot independently reprove an unavailable parent's contents.

Header is logical CSV record 1. Locators use `eia930-balance-csv-v1:parent-record:<ordinal>`; record mappings also preserve parent physical start/end lines and extract logical ordinals. Quoted multiline CSV records still count once. This particular parent has no multiline records, so logical/physical numbers coincide here. That coincidence is not a general line-number policy.

The first retained parent record is **216567**, original UTC ending `07/07/2025 1:00:00 AM`, canonical start **2025-07-07T00:00Z**, reported D=`43926`, archived DF=`46798` MW. Last parent record **216734** ends `07/14/2025 12:00:00 AM` and targets July 13 23:00Z. Normalize UTC ending minus one hour; preserve local/date/hour labels as raw strings. They are not deduplication keys or forecast issue times.

## Import from the repository

Follow the [prototype setup](../../../README.md), including Python 3.12, pinned dependencies and the process-only secret. From `prototype/`:

```powershell
.venv/Scripts/python.exe manage.py migrate --noinput
.venv/Scripts/python.exe manage.py import_eia_slice
.venv/Scripts/python.exe manage.py import_eia_slice
```

POSIX uses `.venv/bin/python`. Default paths are based on Django BASE_DIR, not the shell's current directory. No parent file, external audit folder, API key or network is needed to import these inputs. You may specify all inputs explicitly with `--source`, `--manifest` and `--retrieval`.

First import into the verified empty ordinary database produced one authority, 168 expected AuthorityHours, two artifacts, one actual parent retrieval, one succeeded ImportRun, two series, 168 SourceRecords and 168 candidates per D/DF family. No numeric issues/conflicts/gaps were found in this saved week. **Zero SelectionDecisions** were created. The identical rerun returned `reused: true` with unchanged rows, run timestamps and stored summary. These observations do not certify physical quality. Explicit revision review is still required before analytical eligibility.

Failed/pending logical runs stop rather than reset/retry/delete. A failed load rolls back new data while retaining its run/provenance when status recording is available. Successful reuse verifies retained source/candidate evidence instead of trusting status alone; it does not repair corruption or overwrite later quality/selection history.

## Reconstruct from a matching saved parent

Construction is separate from ordinary import. Supply the original parent CSV and its saved public acquisition metadata JSON. The metadata requires URL, aware retrieval timestamp, status 200, byte size, SHA-256 and public response headers. Do not invent retrieval evidence for a current file.

```powershell
.venv/Scripts/python.exe manage.py build_eia_slice --parent-csv 'C:/path/to/EIA930_BALANCE_2025_Jul_Dec.csv' --retrieval-metadata 'C:/path/to/EIA930_BALANCE_2025_Jul_Dec.csv.metadata.json' --expected-parent-sha256 1146158b972439db7c7f4cc7d0491e07644ddbf244d03b8ecb44cb2c833d10f1 --output-dir data/development/eia-swpp-2025-07-07_2025-07-14
```

Replace example paths with actual saved files. The builder never downloads, modifies the parent or overwrites different named outputs. A matching rebuild is a no-op. Changed upstream bytes fail the expected hash. Stable gzip headers do not promise identical deflate output across all zlib implementations; both compressed and uncompressed hashes are explicit. A materially different output needs review, not silent replacement.

The final full-study package/retrieval tools remain later work under [ADR-0017](../../../docs/decisions/pr-phase0-design/0017-data-evidence-packaging.md); this development import is never an implicit fallback for review_demo. Weather, persisted analysis, HTTP output, annual/cross-authority results and regression remain unimplemented here. Regression experiments must retain their retrospective availability-assumption qualification.

[Import plan/results](../../../docs/PHASE1_EIA_IMPORT_PLAN.md) · [Django guide](../../../docs/DJANGO_GUIDE.md) · [AI contributions/log](../../../../AI_LOG.md)
