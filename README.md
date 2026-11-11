# GridForecast — CIDM 6395

GridForecast is a planned local Django application for comparing retrospective electricity-demand forecast reliability across SPP, MISO and ERCOT using 2025 EIA records and NOAA temperature proxies. A separate lagged regression experiment will be compared honestly with a seasonal-naive baseline.

**Current stage:** Phase 0 design is approved. Application implementation has not started; there is no runnable GridForecast prototype yet.

- [Approved design and source/quality limitations](prototype/docs/PHASE0_DESIGN.md)
- [Implementation roadmap](prototype/docs/IMPLEMENTATION_PLAN.md)
- [Approved decision index](prototype/docs/decisions/README.md)
- [Next proposed runtime task](prototype/docs/PHASE1_RUNTIME_PLAN.md)
- [Final-project expectations and deadlines](prototype/docs/project_expectations.md)
- [Proposal](proposal/proposal.md), [diagram](proposal/diagram.svg), and [consultation response](proposal/consultation-response.md)
- Portfolio: [current skills inventory](portfolio/evolution-0/README.md), [Business Analytics](portfolio/BA/README.md), [Data Management](portfolio/DM/README.md), [Software Systems](portfolio/SS/README.md), and [Networking/Cybersecurity](portfolio/CN/README.md)

The final prototype will use the complete available three-authority study dataset. Small authentic slices are development/test inputs. Its source-to-database-to-analysis-to-Django path, persistent full-data startup and separate-environment verification remain implementation work.

The bio, final inventory path/appraisal consolidation and deliverables are tracked in the [design's cleanup and delivery sections](prototype/docs/PHASE0_DESIGN.md#10-repository-cleanup-and-review-boundaries); existing coursework and instructor feedback remain preserved.

## AI use

Codex (GPT-6) assisted with feasibility inspection, design/ADR drafting and revision, documentation organization, and checks. The developer reviewed and approved the decisions. No application code has been implemented in this Phase 0 work. The [AI activity log](AI_LOG.md) records sessions, developer decisions, contributions and verification limits.
