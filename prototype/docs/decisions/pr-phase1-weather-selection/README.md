# Phase 1 W3 - Reviewed weather selection and hourly proxies

**Status (2026-11-17):** ADRs 0035/0036 and the concrete W3 plan are Approved. Increment A is committed and pushed at `9bd3791`; increment B is committed and pushed separately at `09c72af`. Developer full/staged diff inspections and the scoped practical exercises are recorded in AI_LOG.md. The full suite passed 283 tests; ordinary build/reuse and independent all-hour/contributor source checks passed. The developer authorized committing/pushing the remaining closeout documentation and opening one Draft PR covering both increments. The PR remains subject to developer review and merge; publication outcomes are reported through Git/GitHub and completion output.

**Branch:** `feat/phase1-weather-selection-proxies`, renamed from `docs/phase1-status-20261117`, preserving that session's uncommitted AI-log entry.

| Record | Decision | Status |
|---|---|---|
| [ADR-0035](0035-reviewed-weather-selection.md) | Weather-specific quality evidence, digest-bound review and current station-hour selection. | Approved |
| [ADR-0036](0036-hourly-weather-proxy-lineage.md) | Versioned mapping, atomic derived runs, exact rational proxies and protected contributors. | Approved |

The [W3 implementation plan](../../PHASE1_WEATHER_SELECTION_PLAN.md) owns concrete contracts, exact files, increment acceptance criteria, future commands, risks and alternatives. [AI_LOG.md](../../../../AI_LOG.md) records actual inspection, baseline tests, developer participation and approval boundaries. Existing approved policy is referenced rather than reopened: ADRs 0005/0007/0008/0009/0016/0029/0031-0034.

Next after developer review and merge: a concrete paired-error/AnalysisRun plan on a new feature branch, then Django delivery. Phase 1 remains incomplete. B's scoped units/practical exercise does not imply broader independent comprehension. Actual tests, preserved-row checks and data identities belong in AI_LOG.md.
