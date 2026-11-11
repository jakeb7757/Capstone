# Phase 0 design PR

**Branch:** docs/phase0-design

**Pull request:** [Draft PR #7 — Close out GridForecast Phase 0 design](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/7)

**Decision approval:** Developer explicitly approved all 21 ADRs on November 11, 2026.

**Current decisions:** 20 Approved; ADR-0015 Superseded by ADR-0021.

Approval/supersession headers govern current status. Proposal-era statements inside the records remain preserved as historical decision context; their presence does not reopen completed approval conditions. Source, data-quality and historical availability limitations remain in effect.

| ADR | Current status | Decision |
|---|---|---|
| [ADR-0001](0001-django-framework.md) | Approved | Use one Django application |
| [ADR-0002](0002-sqlite-database.md) | Approved | Retain SQLite for the local prototype |
| [ADR-0003](0003-eia-data-ingestion.md) | Approved | Use official bulk EIA files with bounded workbook supplements |
| [ADR-0004](0004-forecasting-methodology.md) | Approved | Use separate per-authority multiple linear regression |
| [ADR-0005](0005-relational-record-families.md) | Approved | Keep distinct record families and an independent hour spine |
| [ADR-0006](0006-revisions-idempotency.md) | Approved | Preserve immutable candidates with explicit selection |
| [ADR-0007](0007-time-conventions.md) | Approved | Use UTC interval-start identity and explicit operating clocks |
| [ADR-0008](0008-noaa-weather-proxies.md) | Approved | Retain fixed primary-station temperature proxies |
| [ADR-0009](0009-quality-gates.md) | Approved | Retain declared coverage gates and disclose exclusions |
| [ADR-0010](0010-feature-availability.md) | Approved | Enforce a constituent-level assumed-availability ledger |
| [ADR-0011](0011-chronological-evaluation.md) | Approved | Use chronological common-sample evaluation |
| [ADR-0012](0012-reliability-interface.md) | Approved | Center the interface on retrospective forecast reliability |
| [ADR-0013](0013-python-dependencies.md) | Approved | Retain the Python 3.12 dependency contract |
| [ADR-0014](0014-local-security.md) | Approved | Keep the prototype local with controlled inputs |
| [ADR-0015](0015-reviewer-startup.md) | Superseded by ADR-0021 | Provide one management command for reviewer startup |
| [ADR-0016](0016-first-vertical-slice.md) | Approved | Complete a meaningful data-to-page slice before expansion |
| [ADR-0017](0017-data-evidence-packaging.md) | Approved | Distribute a frozen full-study snapshot with source rebuild tools |
| [ADR-0018](0018-review-governance.md) | Approved | Record technical approval and human comprehension separately |
| [ADR-0019](0019-seasonal-naive-baseline.md) | Approved | Use an elapsed-168-hour seasonal-naive baseline |
| [ADR-0020](0020-documentation-locations.md) | Approved | Organize ADRs by their originating pull request |
| [ADR-0021](0021-persistent-reviewer-startup.md) | Approved | Prepare full study once and reuse reviewer results |

The PR includes prior branch commits introducing the planning files/AI log, removing the Excel lock file, and relocating coursework into portfolio/. The closeout does not rewrite those commits, modify coursework contents, or certify the portfolio's outstanding privacy/final-path cleanup.

[Approved design](../../PHASE0_DESIGN.md) · [Implementation plan](../../IMPLEMENTATION_PLAN.md) · [Next proposed runtime task](../../PHASE1_RUNTIME_PLAN.md) · [Cross-PR index](../README.md) · [AI activity log](../../../../AI_LOG.md)
