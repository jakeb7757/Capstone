# ADR-0017: Distribute a frozen full-study snapshot with source rebuild tools

**Status:** Approved
**Date:** 2026-11-11
**Decision Owner:** Developer
**Proposed By:** Codex
**Approval recorded:** 2026-11-11 — Developer explicitly approved all 21 ADRs. Historical drafting/conditional language below is retained as decision history; the current header and supersession record govern.

The developer's review status is preserved. This revision answers the Response below and awaits any further explicit approval; drafting an answer does not satisfy the condition automatically. No application implementation is authorized by this edit.

## Context

The developer requires the final application, presentation, and professor's review to use the **same complete available 2025 data** for SWPP, MISO, and ERCO, with all required electricity record families and NOAA weather. A bounded development slice remains useful but cannot be the final dataset. Persistent SQLite and analytical results must survive routine launches. This record stays **Needs Revision** until the developer explicitly approves its revised decision.

### Evidence measured November 11

Read-only inspection of the cached official-source plan found 33 original source files: 7 EIA files totaling **585,167,844 bytes** and 26 station-year NOAA files totaling **309,939,667 bytes**; total **895,107,511 bytes (853.64 MiB)**. These include national EIA data and full 2024 station files beyond the required study period. Metadata, normalized outputs and duplicated representations were excluded from that source-file total.

SWPP.xlsx alone is **107,995,624 bytes (about 103 MiB)**. GitHub warns above 50 MiB and blocks regular Git files above 100 MiB; small repositories are preferred. See [GitHub large-file documentation](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github). Existing portfolio file payloads total about 8.72 MiB; this is not a measurement of repository Git-history size.

An in-memory gzip-level-6 sizing probe retained all CSV rows reported by the three authorities, all cached three-BA workbook extracts, and all 13 stations' raw 2025 reports plus December 2024 reports. It measured **202,074,247 uncompressed bytes** and **22,666,993 compressed bytes (21.62 MiB)** across 33 logical files. No extracts/archives were written, no sources downloaded, and no normalization audit rerun. This is a feasibility size, **not** a completed deliverable: final exact UTC cropping, record-locator sidecars, manifests, deterministic archive headers, and packaged row/count/hash verification remain to implement and measure after approval. Existing workbook extracts already convert date cells and need their documented extraction/serial-cell lineage; they must not be labeled original workbook bytes.

### Redistribution evidence

[EIA Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) permits use/distribution of EIA data products with source acknowledgment; privately licensed materials/logos are separately restricted. Package data and required metadata, not unrelated imagery. The [official GHCNh metadata](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01688) specifies CC0-1.0 and requests dataset/subset citation with access date. Retain the dataset citation and source accuracy/completeness disclaimers. These terms support the proposed data redistribution; they do not establish data quality or historical availability.

## Decision

**Recommend a hybrid:** commit a versioned, compressed, full-study source extract and its provenance/selection manifest under prototype/data/, together with reproducible official-source retrieval/extraction tools. Rebuild an untracked local SQLite database and analytical runs from that snapshot during initial preparation; reuse them on subsequent launches. Do not commit the working database, replace the final dataset with a demo sample, or copy the unrelated preliminary project.

1. Include all available 2025 reported demand, archived published forecasts, aggregate/fuel generation, total/bilateral interchange from the three reporting authorities, plus the fixed NOAA primary/backup station reports needed for the documented core/sensitivity analysis. Retain December 2024 warm-up and required year-boundary source records separately. The target spine remains 26,280 expected authority-hours, not a claim of complete observed coverage.
2. Preserve original CSV/PSV headers and selected row bytes, including missing, negative, conflicting and flagged observations; retain row locators and eligibility rules so extraction does not hide failed gates or filter on model outcomes. Workbook-derived records retain sheet/cell/row references, original UTC serials and extraction transformations. Full-study means the three-authority/declared-station scope, not every other authority or all prior years in source containers.
3. Commit individually compressed source extracts, compact source/record manifests, terms/citations and deterministic rebuild instructions. Prefer a total committed study-data budget **below 50 MiB**, supported by the 21.62 MiB probe; verify actual package size before staging. Do not silently remove required rows to meet the budget. If the finished package exceeds it materially, return for review of partitioning or distribution rather than adopting LFS/releases/services without authorization.
4. Keep upstream parent downloads out of ordinary Git. Source-rebuild tooling retrieves the recorded official URLs and checks saved hashes before extracting. Record source URL, retrieval UTC, hash/size, product/version, original timestamp convention, parser/extraction version, locator mapping and resulting artifact hashes. Default startup uses the frozen committed snapshot and needs no key, network download or external local folder after dependency setup.
5. Use proposed ADR-0021 for initial full preparation and persistent startup; approved ADR-0015 is preserved as history, not silently rewritten. After preparation, fingerprint source manifest, transformations, schema and analysis configuration. Store quality reports, reliability results, frozen model/preprocessing metadata and predictions in SQLite. A matching warm launch reads these results without reimport or refit.
6. Use the same snapshot identifier, source hashes and preparation/configuration fingerprint for the student's presentation and reviewer path. Samples live in explicitly named development/test fixtures and are never selected implicitly by the final startup command.

## Alternatives Considered

| Alternative | Size/setup/reproducibility trade-off | Disposition |
|---|---|---|
| Commit every original national CSV, historical workbook and full 2024/2025 station file | ~854 MiB before metadata; includes irrelevant history/authorities; one workbook exceeds GitHub's regular file limit; repeated snapshots enlarge history | Reject for this repository, despite straightforward offline provenance |
| Commit full-study compressed extracts **and** original-source rebuild tools | Probe ~21.6 MiB; reviewer works offline after prerequisites; source lineage and frozen data match the presentation; original-parent reconstruction remains possible | **Recommend**, subject to approved packaging and actual manifest/hash/size checks |
| Retrieval script only (bulk or authenticated API) | Minimal repository size and original-source acquisition; cold run depends on upstream availability, bandwidth, and possibly keys; live revisions can defeat old hashes | Feasible alternative, less reliable for an identical scheduled review unless exact upstream vintages remain retrievable |
| Commit full normalized tables only | Smaller than raw containers and easy import; may omit rejected candidate reports, original fields and extraction decisions | Do not use as the sole evidence; any derived convenience files must retain full source/selection lineage |
| Git LFS, release assets, remote storage or prebuilt SQLite only | Can distribute large artifacts, but introduces pointer/tool/access/retention concerns or hides reconstruction; adds dependencies not needed at measured extract size | Defer; no service/publication/LFS decision is authorized here |

## Rationale

The measured complete-study extract is small enough to make committed data a practical choice. Hybrid distribution combines an offline, identical reviewer/presentation path with official-source accountability. This conclusion follows size and terms evidence; it does not assume retrieval scripts are always preferable. Retain the bulk construction recommendation in conditional ADR-0003 while recognizing a verified API can construct an equivalent frozen snapshot.

## Consequences

Compressed data is less readable in ordinary diffs; the manifest must expose per-family counts, dates, hashes, coverage and changed-vintage summaries for review. New snapshots create Git-history cost, so update deliberately. Current-source retrieval can fail if a file moves or changes; a **hash mismatch must stop exact rebuild**, retain the downloaded candidate separately, and explain that this is a new vintage. Never label it a recreation of the frozen archive. The committed extract remains sufficient for importing the frozen study while parent-byte reconstruction may become unavailable upstream.

This is exact reproduction of a **retrieved, possibly revised archive**, not recovery of as-issued forecasts or historical release timing. Existing gaps, QC failures, accounting anomalies and availability assumptions remain visible. The 21.62 MiB measurement does not prove import/analysis runtime, final package correctness or cross-platform startup.

## Verification

Future acceptance, mandatory before final delivery: clone to a fresh folder on a **separate environment**, install only documented Python 3.12 dependencies, and run the final one-command workflow using no capstonePrelim files or private credentials. Verify all three authorities and required families, station mapping/warm-up separation, 26,280 expected target intervals, source-to-screen trace, all declared exclusions, model/metric outputs and matching presentation snapshot fingerprint.

Then stop/relaunch: show identical import/analysis run identities and result counts, with **no reimport or training** on the warm launch. Test missing/hash-mismatched snapshots, incomplete initial preparation, stale configuration and source revision drift. Run the core/full-data tests plus the documented manual browser trace; record exact commands, environment, duration and results. A same-machine clone is useful development evidence but does not satisfy the requested separate-environment verification. None of these application or full-clone checks occurred in this documentation task.

Governing context: [Phase 0 design](../../PHASE0_DESIGN.md), [agent instructions](../../../../AGENTS.md), and [session AI log](../../../../AI_LOG.md). Related proposals: [persistent startup, ADR-0021](0021-persistent-reviewer-startup.md), [source choice, ADR-0003](0003-eia-data-ingestion.md).

## Response

I want the final GridForecast prototype to operate on the full available 2025 dataset for SPP, MISO, and ERCOT, rather than relying on a limited demonstration dataset.

The professor's availability requirement states that the repository must contain either the data or a script that retrieves it from the original source. I am open to both approaches and want Codex to evaluate which is most appropriate for GridForecast.

Please revise this ADR to address the following:

Full dataset: The final application, my presentation, and the professor's review should use the complete available 2025 dataset, including demand, published forecasts, generation by fuel, interchange, and NOAA weather.

Data distribution: Evaluate committing the full dataset to the repository versus providing a reproducible retrieval script. Consider dataset size, GitHub limitations, redistribution terms, retrieval reliability, reproducibility, and ease of setup. A hybrid approach is also acceptable if justified.

Consistent experience: My professor should be able to run the same full-data application I use for my presentation, without depending on files stored elsewhere on my computer.

Persistent database: Initial preparation should populate SQLite with the full dataset and analytical results. Subsequent application launches should reuse those results rather than automatically repeating ingestion and model training.

Development samples: Smaller authentic samples are acceptable for development and automated testing, but should not replace full-dataset functionality in the final deliverable.

Data provenance: Preserve official source URLs, retrieval dates, hashes, transformations, and documented data-quality exclusions. Address how source revisions might affect exact reproducibility.

Verification: Test the complete full-dataset workflow from a fresh clone on a separate environment using only the repository and its documented instructions.

Codex should investigate and recommend a data distribution strategy, documenting the alternatives, trade-offs, and justification in the revised ADR. Do not assume that a retrieval script is preferable to committing the dataset.

Update the implementation plan and related documentation to reflect the proposed approach. Keep ADR-0017 in Needs Revision status until I explicitly approve the revised decision. Do not implement it before that approval.
