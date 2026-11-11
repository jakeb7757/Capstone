# GridForecast — Agent Instructions

Read this file before changing the repository. These instructions apply to Codex and other coding agents. The student owns every design decision and must be able to explain and modify all accepted code.

## Authority, scope, and source of truth

1. Read `proposal/proposal.md`, `proposal/diagram.svg`, `proposal/consultation-response.md`, `feedback/proposal.md` (if present), and `prototype/docs/IMPLEMENTATION_PLAN.md` before implementation. Read any later instructor addenda in `feedback/` (without modifying them). The latest instructor decision or conditions override this plan; report conflicts rather than silently resolving them.
2. **Approval gate satisfied:** full instructor greenlight is recorded in `feedback/proposal-addendum-2026-11-07.md` on `origin/main` and in the matching message supplied by the developer as November 9. The developer explicitly approved all 21 Phase 0 ADRs on November 11. Begin implementation only under an approved concrete task plan and its governing decisions; new substantive choices still need an approved ADR. See `prototype/docs/PHASE0_DESIGN.md` for source-date provenance and the Phase 0 closeout.
3. The prototype must have a complete, runnable **SS → DM → BA → SS** path: official electricity/weather records → validated relational data → useful analysis → Django decision-support output. The full-year **CN** extensions are *described*, not implemented this term.
4. The revised prototype emphasizes **retrospective forecast reliability across SWPP, MISO, and ERCO**, with a separate, clearly qualified multiple-regression experiment. Do not assert operationally proven next-day alerts, forecast improvements, or as-issued historical backtesting.
5. Keep deliverables in their course-required locations. Do not reorganize `portfolio/`, `proposal/`, `feedback/`, or `deliverables/` without explicit authorization. `feedback/` is instructor-managed; never modify it.

## Working method: governed AI-assisted development

- **Plan before editing.** For anything touching more than two files, propose the files, intended behavior, tests, risks, and rejected alternatives first. Wait for student approval before editing.
- Decompose work into small, testable tasks. Each task needs an objective, acceptance criteria, and a reproducible verification command. Do not build the entire app in one task.
- Use small, **atomic commits** containing one logical change. Commit only after relevant tests pass; describe the change in an imperative subject (ideally ≤50 characters). Keep short ADRs in originating-PR folders under `prototype/docs/decisions/` for substantive choices and explain rejected alternatives.
- **Never work or commit directly on `main`.** Use one feature branch per prototype phase or well-scoped task; draft PRs are the review boundary. **Do not merge, mark a PR ready, or approve on the student's behalf.** Do not push unless explicitly directed.
- Before any staging/commit, show `git status`, relevant `git diff`, test results, and proposed commit contents. Prefer `git add -p` or named files over indiscriminate staging. The student must inspect `git diff --staged`; after committing provide commit hashes and summary. For PRs, include purpose, tests actually run, risks, and AI contributions.
- **Forbidden without explicit human authorization:** force-push; `git reset --hard`; destructive cleanup; rewriting shared history; deleting branches/data; changing repository settings; merging PRs; publishing/deploying the app; adding third-party services; modifying instructor files.
- Do not accept unreviewed changes simply because automated checks pass. Explain any unexpected files or scope expansion. Stop on ambiguity, failed tests, or conflicting requirements.

## Architecture Decision Records (ADRs)

All meaningful technical, architectural, analytical, and data-management decisions must be documented in an Architecture Decision Record (ADR), regardless of whether the decision originates with the developer or Codex.

### Requirements

1. **Document decisions before implementation.** Create an ADR before implementing any decision affecting architecture, database design, data sources, data transformations, forecasting methods, evaluation procedures, dependencies, security, or application behavior.
2. **One decision per ADR.** Each ADR must address one specific decision, including the problem, alternatives considered, rationale, and consequences.
3. **Human approval required.** Codex may propose and draft ADRs but must not mark them accepted or implement their decisions until I have reviewed and explicitly approved them.
4. **No undocumented decisions.** If a task requires a decision not covered by an accepted ADR, stop and propose an ADR before proceeding. Never silently make significant design choices.
5. **Preserve decision history.** Accepted ADRs must not be deleted or rewritten when a decision changes. Create a new ADR that supersedes the previous one.
6. **Link decisions to implementation.** Reference relevant ADRs in commits, pull requests, documentation, and tests where applicable.
7. **Review ADRs during pull requests.** Every PR must identify the ADRs governing its changes or explicitly state that no new architectural decisions were required.

### ADR Location and Naming

Store each ADR once in `prototype/docs/decisions/pr-<task-slug>/`, using globally sequential numbering across folders. Keep `prototype/docs/decisions/README.md` as the cross-PR index. The Phase 0 folder is `pr-phase0-design/`; record the actual PR URL in its README and link governing ADRs from later PRs rather than copying or moving approved records.

Existing developer-reviewed records use **Approved** as the label for an accepted decision. Preserve that label and explicit approval evidence; **Superseded** marks a decision replaced by another approved ADR. Historical proposal/conditional language inside approved records is retained as decision history; headers and supersession metadata govern current status. The format below uses Accepted with the same human-approval meaning.

Example filenames:

- `0001-django-framework.md`
- `0002-sqlite-database.md`
- `0003-eia-data-ingestion.md`
- `0004-forecasting-methodology.md`

### Required ADR Format

Each ADR must use the following structure:

    # ADR-XXXX: Decision Title

    **Status:** Proposed | Accepted | Superseded
    **Date:** YYYY-MM-DD
    **Decision Owner:** Developer
    **Proposed By:** Developer | Codex
    **Supersedes:** ADR-XXXX (if applicable)

    ## Context
    What problem or requirement requires a decision?

    ## Decision
    What approach was selected?

    ## Alternatives Considered
    What other approaches were evaluated, and why were they rejected?

    ## Rationale
    Why is this the best choice for GridForecast?

    ## Consequences
    What are the benefits, drawbacks, risks, and trade-offs?

    ## Verification
    How will the decision be tested or evaluated?

### Codex Workflow

Before starting a task, Codex must:

1. Review existing ADRs relevant to the task.
2. Identify any new decisions the task requires.
3. Draft proposed ADRs for decisions not already documented.
4. Request my approval before implementing those decisions.
5. Implement only the accepted approach.
6. Report any additional decisions discovered during implementation and obtain approval before proceeding.

**An accepted ADR records my approval of a decision, not merely Codex's recommendation. Codex must never infer approval from a passing test, successful build, or lack of objection.**

## Technical contract

- Python 3.12; Django; SQLite; Pandas, NumPy, Requests, scikit-learn, Matplotlib, pytest, using compatible pinned versions in `prototype/requirements.txt`. Target Windows, macOS, and Linux. Prefer Django management commands for ingestion and analysis; separate data/analytics logic from Django views.
- Use the approved frozen full-study source snapshot and official-source rebuild strategy in ADRs 0003/0017. The bulk EIA-930/workbook construction path preserves the existing audit lineage; a verified API is a viable alternative, not intrinsically inferior. The October audit did **not** authenticate the API; the developer reports later feasibility, which this session did not independently reproduce. Never claim an API test was run when it was not. NOAA GHCNh observations are historical **regional temperature proxies**, not BA-wide exposure or historical weather forecasts.
- Preserve raw source provenance: source URLs, retrieval time, source file hashes, original interval conventions, reporting authority, series type, and transformation history. Normalize EIA *UTC hour-ending* labels to UTC interval starts, while preserving the original labels. Be precise about MISO fixed EST versus SWPP/ERCO Central clock behavior and DST. Never deduplicate on naive local time.
- Treat **demand, published forecasts, aggregate generation, fuel-specific generation, total interchange, neighboring bilateral interchange, and weather station observations as distinct record families**. Normalize with appropriate natural keys, validate joins, and preserve gaps, negative values when meaningful, conflicting records, and revisions. No invented zeros, silent interpolation, or fabricated observations.
- The three-authority 2025 spine is **26,280 expected authority-hour intervals**, not 26,280 necessarily valid rows. Additional series observations are not extra hours. Weather airport combinations are only proxies; disclose representation and missingness limits.
- Regression inputs: calendar indicators, demand at `t-168h`, mean demand over `t-191h..t-168h`, lagged gas and wind generation shares, lagged aggregate net interchange, and lagged temperature-derived heating/cooling terms. Implement a transparent seasonal-naive or moving-average baseline. Published EIA day-ahead forecasts are **not predictors**.
- Define each target's prediction origin as **noon on the preceding local operating day**, record an availability ledger, and exclude any feature whose **assumed** availability is later than the origin (grid interval end +48h, weather observation +24h). These delays are **assumptions**, not historical release/vintage evidence. Archived values may have been revised: label resulting tests *retrospective under availability assumptions*, never fully verified as-issued day-ahead forecasts.
- Follow approved ADR-0011: nominal Jan–Aug training, Sep–Oct diagnostic validation, Nov–Dec holdout; one fixed per-authority fit as of August 31 local noon with the declared label embargo, training-only preprocessing, no validation-driven tuning/refit, and identical eligible comparator rows/days. Report MAE, suitable scale-normalized metrics, and peak magnitude/timing errors without asserting regression beats the baseline.
- The initial interface should answer: **where/when have archived forecasts been least reliable, compared across three authorities?** Show supporting actuals/archived forecasts, conditions, source provenance, quality caveats, and qualified regression benchmarks. No unsupported prospective alerting.

## Quality, security, and demonstration

- Build the smallest end-to-end slice first. No standalone notebook-only deliverable and no dashboard detached from the data layer.
- Add tests for data keys/joins, hour-ending conversion, DST, duplicate imports, missingness, feature cutoffs, chronological splits, regression evaluation, and Django response paths. Run appropriate tests locally and record exact commands/results. Do not claim tests were run if they were not.
- Never commit secrets, `.env`, private URLs, real internal scan outputs, credentials, raw sensitive data, large accidental downloads, or undocumented third-party datasets. Use `.env.example`; review staged diffs for secrets and unsafe Django settings. Do not use production `DEBUG=True` or expose untrusted inputs unsafely.
- Keep `prototype/README.md` usable from a clean clone, including Python version, installation, official data retrieval or a legal committed snapshot, migration/import/analysis/run commands, limitations, and an **AI use** section naming tools/models and their contributions.
- Preserve evidence of human comprehension: ADRs, reviewed diffs, tests rerun by the student, user-authored modifications, and a trace from one raw source record through ORM queries, forecasting, view, and template. Be ready to explain Django URLs, request handling, models, migrations, queries, settings, and templates.
- End each task with: changes, touched files, verification performed versus not performed, data/model caveats, any AI assistance, and the next small decision for the student. Never silently represent incomplete work as finished.

## Repository/documentation notes

- Use `prototype/docs/IMPLEMENTATION_PLAN.md` as the task roadmap and keep `PHASE0_DESIGN.md` beside it. Do not move or consolidate these files without explicit authorization.
- Keep proposal and consultation texts intact unless the student explicitly asks for edits. Cite exact instructor feedback when changing scope.
- The course's required final artifacts include a runnable prototype, portfolio/bio, 5–10 page synthesis paper, slides, 5–15 minute video/link, and debrief preparation. Do not let prototype polishing consume those delivery tasks.

## Mandatory AI Activity Log

Maintain `AI_LOG.md` at the repository root. Every Codex session must produce an entry documenting:

- Date, tool, and model used.
- Task requested and work performed.
- Files created or modified.
- Decisions proposed or implemented, with links to relevant ADRs.
- Changes accepted, rejected, or modified by the developer.
- Tests performed and verification results.

Update the log throughout development, not retroactively at project completion. Do not claim human review or approval until the developer explicitly confirms it.

Every pull request must include its relevant AI log entries. Do not merge changes without documented human review and verification.

## Django Simplicity and Understanding

Favor the simplest Django implementation that satisfies the approved requirements and can be explained, modified, and tested by the developer. Avoid unnecessary abstractions, dependencies, and frontend complexity.

Maintain `prototype/docs/DJANGO_GUIDE.md` with explanations grounded in the actual application code. Update it whenever Django models, migrations, URLs, views, templates, settings, or management commands change.

After each implementation phase, conduct an interactive code-review quiz covering the affected components and at least one practical modification or debugging task. Do not provide answers before the developer attempts the questions.

Record quiz sessions and verification activities in `AI_LOG.md`. Do not claim developer understanding or approval based solely on generated documentation, automated test results, or unanswered questions.
