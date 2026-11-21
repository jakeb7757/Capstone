# GridForecast — Agent Instructions

Read this file before changing the repository. These instructions apply to Codex and other coding agents.

**The developer owns every design decision and must be able to explain, modify, and test all accepted code.** AI agents assist with implementation but do not replace developer judgment or approval.

## 1. Authority, Scope, and Source of Truth

1. Before implementation, review:
   - `proposal/proposal.md`
   - `proposal/diagram.svg`
   - `proposal/consultation-response.md`
   - `feedback/proposal.md`, if present
   - `prototype/docs/IMPLEMENTATION_PLAN.md`
   - `prototype/docs/PHASE0_DESIGN.md`
   - Relevant approved ADRs in `prototype/docs/decisions/`
   - `prototype/docs/PR_PLAN.md`

   Read subsequent instructor instructions in `feedback/` without modifying those files. Report conflicting requirements rather than silently resolving them.

### Active PR Roadmap and Deadline Priorities

`prototype/docs/PR_PLAN.md` is the authoritative execution roadmap for the remaining GridForecast development work.

Before beginning any implementation task, Codex must:

1. Read `prototype/docs/PR_PLAN.md` alongside the relevant sections of `prototype/docs/IMPLEMENTATION_PLAN.md` and governing approved ADRs.
2. Identify the current PR milestone, its approved scope, acceptance criteria, dependencies, and expected deliverables.
3. Confirm that the proposed work fits the current milestone rather than creating a new PR or expanding scope unnecessarily.
4. Follow the consolidated capability-based PR boundaries and critical-path schedule defined in `PR_PLAN.md`.
5. Prioritize the minimum complete implementation of approved requirements over optional refinements.
6. Identify any dependencies, blockers, or deadline risks that could affect subsequent milestones.
7. Update the milestone status in `PR_PLAN.md` when a PR is completed and merged, using verified Git history rather than assumptions.

Do not independently reorganize the PR roadmap, split approved capability PRs into additional PRs, introduce new architectural work, or change milestone priorities without explicit developer approval.

`PR_PLAN.md` governs implementation sequence and PR organization. `IMPLEMENTATION_PLAN.md`, instructor requirements, and approved ADRs govern project scope, technical decisions, and acceptance criteria.

If these documents conflict, report the conflict and request developer direction rather than silently overriding an approved requirement.

Keep `PR_PLAN.md` concise and current. Record detailed implementation activity, test results, and developer involvement in `AI_LOG.md` rather than duplicating them in the roadmap.

2. **Instructor approval has been received.** The professor approved the revised GridForecast proposal in November 2026. The approved scope covers retrospective forecast reliability across SPP, MISO, and ERCOT using 2025 electricity and weather data. The developer approved the original Phase 0 ADRs on November 11, 2026. New substantive technical decisions require separate approval.

3. The working synthesis prototype must demonstrate a complete **SS → DM → BA → SS** workflow:
   - **SS:** Acquire source data and operate the Django application.
   - **DM:** Validate, transform, join, and persist authentic records.
   - **BA:** Analyze forecast reliability and evaluate statistical models.
   - **SS:** Present useful results through the Django interface.

4. Networking and Cybersecurity (CN) contributes to the proposed one-year system. Its larger operational capabilities are documented extensions rather than required prototype features.

5. GridForecast's primary purpose is to help analysts identify **where, when, and under what conditions archived electricity demand forecasts have historically been least reliable**. A separate regression experiment provides additional analytical evidence.

6. Do not claim operationally validated next-day alerts, proven improvements over utility forecasts, or historically verified as-issued forecasting performance.

7. Preserve course-required repository locations. Do not reorganize `portfolio/`, `proposal/`, `feedback/`, or `deliverables/` without explicit authorization. Never edit instructor-managed feedback or deadline-confirmation files.

## 2. Working Method: Governed AI-Assisted Development

### Planning and Execution

- **Plan before editing.** For tasks affecting more than two files, propose the files, expected behavior, tests, risks, and significant alternatives. Obtain developer approval before making changes.
- Break work into small, testable tasks with clearly defined acceptance criteria.
- Prefer implementing an already approved design over proposing new architecture.
- Do not build unrelated features or refactor working code without authorization.
- Prioritize a complete, working source-to-screen workflow before adding optional infrastructure.
- Implement only the database models, services, and interfaces necessary for the current approved milestone.
- Stop and report substantive ambiguities, conflicting requirements, or failed tests that cannot be resolved within the approved task.

### Git and Pull Requests

- Never work or commit directly on `main`.
- Use feature branches for prototype phases or appropriately scoped tasks.
- Create small, atomic commits containing one logical change.
- Commit only after relevant checks and tests pass.
- Use imperative commit subjects, preferably no longer than 50 characters.
- Do not push without explicit developer authorization.
- Keep pull requests in Draft status until the developer approves moving them forward.
- Never merge a PR, mark it ready, or approve changes on the developer's behalf.

### Pull Request Granularity

- A pull request represents a cohesive, reviewable capability or implementation milestone, not necessarily a single commit.
- Multiple small, atomic commits are encouraged within one feature branch when they contribute to the same approved objective.
- Group related implementation, tests, documentation, migrations, and integration work into the same PR whenever practical.
- Do not create separate PRs solely for tests, documentation updates, AI-log maintenance, or routine integration changes associated with the same capability.
- Prefer completing and verifying a meaningful vertical slice before preparing its PR.
- Do not combine unrelated changes or create excessively large PRs merely to reduce PR count.
- Continue following the required feature-branch, staged-diff review, explicit authorization, Draft PR, and developer-controlled squash-merge workflow.
- When an approved task contains several implementation steps, continue working on the same feature branch until its acceptance criteria are satisfied, unless a new substantive decision or unresolved blocker requires developer review.

Before committing:

1. Show `git status`.
2. Show the relevant `git diff`.
3. Report tests actually executed and their results.
4. Identify the files intended for the commit.
5. Allow the developer to inspect `git diff --staged`.
6. Commit only after the required authorization.

Prefer `git add -p` or explicitly named files instead of indiscriminate staging.

After committing, report the commit hash and summarize the changes.

### Prohibited Actions

Without explicit developer authorization, do not:

- Force-push or rewrite shared Git history.
- Run `git reset --hard`.
- Delete branches, files, databases, or source evidence.
- Perform destructive repository cleanup.
- Merge or approve pull requests.
- Change repository settings or permissions.
- Deploy or publicly expose the application.
- Introduce third-party services.
- Modify instructor-managed files.

Never interpret passing tests or successful execution as developer approval.

## 3. Architecture Decision Records (ADRs)

Meaningful technical, architectural, analytical, and data-management decisions must be documented in an Architecture Decision Record, regardless of whether the decision originates with Codex or the developer.

### When an ADR Is Required

Create an ADR before implementing a new or changed substantive decision involving:

- Application or system architecture.
- Database structure and relationships.
- Data-source selection or acquisition strategy.
- Significant data transformation, validation, or selection policies.
- Forecasting and statistical methodology.
- Evaluation design and analytical assumptions.
- Major dependencies or external services.
- Security policies.
- Significant user-facing functionality or requirements.
- Changes to an existing approved technical decision.

Each ADR must document the context, selected approach, alternatives, rationale, consequences, and verification strategy.

### When an ADR Is Not Required

Routine implementation choices that follow existing approved decisions do not require additional ADRs.

Examples include:

- Naming variables, functions, or modules.
- Correcting source-column mappings to match documented source contracts.
- Fixing bugs without changing approved behavior.
- Adding tests for existing requirements.
- Straightforward refactoring within an approved design.
- Implementing validation already required by an accepted policy.
- Updating documentation to reflect implemented functionality.

Document these changes through source code, tests, commits, pull requests, and the AI log.

**Do not create new ADRs solely to document routine implementation details.**

If a task reveals a substantive decision not covered by an approved ADR, stop, draft the necessary ADR, and request developer approval.

### ADR Statuses

Use the following statuses consistently:

| Status | Meaning |
|---|---|
| Proposed | Drafted but not yet reviewed by the developer |
| Needs Revision | Developer has requested changes before approval |
| Conditional Approval | Developer agrees with the general approach, but conditions remain |
| Approved | Developer explicitly accepts the decision and authorizes implementation |
| Superseded | A later approved ADR replaces the decision |

**Only Approved authorizes implementation of the decision.**

Conditional Approval does not automatically become Approved when Codex believes the conditions have been satisfied. Return the revised decision for explicit developer confirmation.

Existing ADRs using the label `Accepted` retain their historical meaning as approved decisions when supported by explicit developer approval evidence. Use `Approved` for new records.

### ADR Location and Naming

Store ADRs under:

`prototype/docs/decisions/`

Use the existing originating-PR folder structure:

`prototype/docs/decisions/pr-<task-slug>/`

Maintain globally sequential ADR numbers across folders.

Keep `prototype/docs/decisions/README.md` as the cross-PR index.

Do not duplicate approved ADRs across folders. Reference existing records from subsequent PRs instead.

### Required ADR Format

    # ADR-XXXX: Decision Title

    **Status:** Proposed
    **Date:** YYYY-MM-DD
    **Decision Owner:** Developer
    **Proposed By:** Developer | Codex
    **Supersedes:** ADR-XXXX (if applicable)

    ## Context
    What problem requires a decision?

    ## Decision
    What approach is proposed or selected?

    ## Alternatives Considered
    What alternatives were evaluated?

    ## Rationale
    Why is this appropriate for GridForecast?

    ## Consequences
    What are the benefits, limitations, risks, and trade-offs?

    ## Verification
    How will the decision be tested or evaluated?

### ADR Workflow

Before beginning a task:

1. Review the relevant existing ADRs.
2. Identify any uncovered substantive decisions.
3. Draft new ADRs only when necessary.
4. Obtain explicit developer approval.
5. Implement the approved approach.
6. Reference governing ADRs in relevant PRs and documentation.

Every PR must identify its governing ADRs or explain that no new substantive decision was required.

Preserve approved decision history. If an approved decision changes, create a superseding ADR rather than rewriting the original decision.

Do not infer approval from successful tests, silence, or a previous approval of a different task.

## 4. Efficient Development and Documentation

Maintain required review and accountability without duplicating information unnecessarily.

- Reference accepted ADRs instead of repeating their full rationale.
- Keep implementation plans focused on intended behavior, affected files, acceptance criteria, risks, and verification.
- Record detailed test results and development history in the AI log, PRs, or task evidence.
- Avoid repeating implementation history in learning documentation.
- Combine related routine changes into coherent, reviewable tasks when they share an approved design.
- Do not stop implementation for minor details already governed by approved requirements.
- Do not introduce unnecessary abstractions to solve hypothetical future problems.
- Keep status reports concise and identify the next concrete task.
- Maintain meaningful data-quality and integrity safeguards without building generic infrastructure beyond the prototype's needs.

**Prioritize working, tested functionality over excessive internal documentation.**

These efficiency rules do not waive required developer approval, source validation, tests, ADRs for substantive decisions, or AI-use disclosure.

## 5. Technical Contract

### Application and Dependencies

- Use Python 3.12, Django, and SQLite.
- Use compatible pinned dependencies in `prototype/requirements.txt`.
- Approved supporting libraries include Pandas, NumPy, Requests, scikit-learn, Matplotlib, and the existing testing dependencies.
- Support Windows, macOS, and Linux.
- Prefer one Django project and one application with clearly separated modules.
- Prefer straightforward function-based views, Django ORM queries, and server-rendered templates.
- Use Django management commands for data acquisition, ingestion, validation, and analytical processing.
- Keep ingestion and analytical logic separate from HTTP views.
- Avoid unnecessary JavaScript frameworks, third-party services, and architectural complexity.

### Data Sources and Record Families

The approved 2025 study covers:

- SWPP (SPP)
- MISO
- ERCO (ERCOT)

Use authentic EIA-930 and NOAA GHCNh data.

Follow approved ADRs for source acquisition, including official bulk-file ingestion, source snapshots, and any subsequently approved retrieval alternatives.

Treat the following as distinct record families:

- Actual electricity demand.
- Archived published demand forecasts.
- Aggregate electricity generation.
- Generation by fuel.
- Aggregate interchange.
- Bilateral interchange between balancing authorities.
- NOAA weather station observations and derived regional proxies.

Preserve source URLs, retrieval timestamps, file hashes, original record locators, reporting authorities, units, and transformation history.

### Data Integrity

- Normalize EIA UTC hour-ending labels to canonical UTC interval starts while preserving the original labels.
- Distinguish SWPP/ERCO Central clock behavior from MISO's fixed UTC−05 operating convention.
- Never deduplicate using ambiguous local timestamps.
- Preserve meaningful negative values, missing records, duplicate evidence, conflicting observations, and revisions.
- Do not invent zeros, silently interpolate, or fabricate missing observations.
- Validate natural keys and join cardinality.
- Keep selected records traceable to original source evidence.
- Retain and report coverage failures and exclusions.

The complete 2025 study contains **26,280 expected authority-hour intervals**, not necessarily 26,280 valid demand or forecast observations.

Fuel, interchange, and weather records may contain multiple observations for an authority-hour and must not multiply demand observations during analytical joins.

Weather station combinations are regional temperature proxies, not direct measurements of balancing-authority-wide temperature exposure.

## 6. Forecasting and Analytical Requirements

### Reliability Analysis

The primary interface should answer:

**Where, when, and under what historical conditions have archived electricity demand forecasts been least reliable?**

Provide appropriate comparisons using:

- Actual demand and archived published forecasts.
- Forecast errors and reliability metrics.
- Balancing authority, date, hour, season, and available weather conditions.
- Eligible observation counts and exclusions.
- Relevant source provenance and data-quality limitations.

Distinguish retrospective observations from validated prospective predictions.

### Regression Experiment

Use the approved separate multiple-regression approach for each balancing authority.

Predictors include:

- Calendar and seasonal indicators.
- Demand at `t−168h`.
- Mean demand from `t−191h` through `t−168h`.
- Lagged natural gas and wind generation shares.
- Lagged aggregate interchange.
- Lagged temperature-based heating and cooling indicators.

Published EIA demand forecasts must not be used as regression predictors.

Compare the regression against approved seasonal-naive and/or moving-average baselines.

If regression performs worse, report the result without changing the evaluation to favor regression.

### Feature Availability and Leakage

Define each prediction origin as noon on the preceding local operating day.

Verify constituent-level feature availability using the approved assumptions:

- Grid observations: interval end +48 hours.
- Weather observations: observation time +24 hours.

Exclude features unavailable at the prediction origin.

These delays are **assumptions**, not evidence of actual historical publication times.

Archived records may contain revisions. Label regression results as **retrospective under availability assumptions**.

### Chronological Evaluation

Follow the approved chronological design in ADR-0011:

- January–August: training.
- September–October: diagnostic validation.
- November–December: holdout evaluation.

Respect the approved training cutoff, label embargo, and fit timing.

Use training-only preprocessing, avoid validation-driven leakage into earlier predictions, and compare models on identical eligible observations.

Report appropriate error and peak-demand metrics, including MAE, WAPE where defined, and peak magnitude/timing errors.

Disclose missing data and evaluation exclusions.

## 7. Full-Dataset Reproducibility

**The final delivered prototype must support the full available 2025 dataset for SWPP, MISO, and ERCO.**

The developer and instructor must be able to operate the same full-data Django application using the repository and its documented instructions.

### Data Availability

Follow the approved distribution strategy in ADR-0017.

The repository may include:

- Committed authentic datasets or source extracts.
- Reproducible Python retrieval scripts.
- A justified combination of both approaches.

Do not assume retrieval scripts are preferable to committed data, or vice versa.

Record official source URLs, retrieval dates, source hashes, transformations, and known revisions. Preserve the ability to identify the source snapshot used for reported results.

If current official archives differ from the original study snapshot, disclose those differences rather than claiming exact reproduction.

### Application Operation

Separate full-data preparation from normal Django startup.

Initial preparation must support:

1. Acquiring or locating the approved data.
2. Verifying source integrity.
3. Importing and validating the observations.
4. Populating the persistent SQLite database.
5. Performing the required reliability and regression analyses.
6. Persisting results needed by the application.

Subsequent Django launches should reuse the prepared database rather than downloading, importing, or fitting models unnecessarily.

Development may use smaller authentic samples for efficient testing. These are not substitutes for the full dataset during final presentation or instructor review.

### Verification

Before final submission:

- Reproduce the full-data preparation workflow from a fresh clone.
- Verify all three authorities and required record families.
- Confirm actual observation counts and missing-data exclusions.
- Run the full-year reliability analysis and regression evaluation.
- Verify that Django displays results derived from the prepared database.
- Confirm that restarting Django does not repeat data preparation.
- Document setup and execution using `prototype/README.md`.

Do not represent sample-based testing as verification of the complete dataset.

## 8. Testing, Security, and Quality

### Testing

Implement appropriate automated tests covering:

- Database keys, relationships, and constraints.
- Source parsing and timestamp conversion.
- Daylight saving time and operating-clock behavior.
- Repeat-import idempotency.
- Missing observations and conflicting revisions.
- Record selection and join cardinality.
- Analytical metrics and exclusion rules.
- Forecast-origin feature availability.
- Chronological model evaluation.
- Django selectors, views, templates, and HTTP responses.

Run relevant tests after each task.

Report the exact commands executed, their results, and any unperformed verification. Never claim tests passed without executing them.

### Security

- Never commit credentials, secrets, `.env` files, API keys, private source URLs, internal network information, or sensitive data.
- Use `.env.example` for configuration documentation.
- Review staged changes for exposed secrets.
- Keep the prototype local unless deployment is explicitly approved.
- Validate untrusted inputs.
- Avoid unsafe Django settings and unnecessary external services.
- Do not modify or delete existing source evidence without authorization.

### End-to-End Acceptance

The prototype must demonstrate authentic data moving through:

**Source → Ingestion → Validation → SQLite → Analysis → Django View → User**

A passing test suite without an operational source-to-screen path is not sufficient.

## 9. Mandatory AI Activity Log

Maintain `AI_LOG.md` at the repository root.

Every Codex session must produce a contemporaneous entry documenting:

- Date, tool, and model.
- Task requested.
- Work performed and output produced.
- Files created or modified.
- Decisions proposed or implemented, with relevant ADR references.
- Developer changes accepted, rejected, or revised.
- Tests and verification actually performed.
- Outstanding limitations or review requirements.

Do not reconstruct the entire AI log at the end of development.

Do not claim that the developer reviewed, understood, or approved code unless that activity explicitly occurred.

Every PR must include or reference relevant AI-log entries.

The root README or prototype README must contain an **AI Use** section identifying the tools and models used, their contributions, and a link to `AI_LOG.md`.

## 10. Django Simplicity and Developer Understanding

Favor the simplest Django implementation that satisfies the approved requirements and can be explained, modified, and tested by the developer.

Avoid unnecessary abstractions, dependencies, complex frontend frameworks, and speculative features.

### Django Learning Guide

Maintain:

`prototype/docs/DJANGO_GUIDE.md`

This document is a concise, practical learning resource, not an implementation-history archive.

Explain:

- The purpose of major Django files and components.
- How `manage.py`, settings, and installed applications work.
- How Django models correspond to database tables.
- How relationships, migrations, and ORM queries work.
- How custom management commands operate.
- The request lifecycle: URL → view → selector/ORM → template → HTTP response.
- How authentic GridForecast data move from source records to an analytical result displayed in Django.
- How to make common modifications to a model, query, calculation, or page.

Use actual GridForecast files and functions, not generic examples disconnected from the project.

Clearly distinguish implemented functionality from planned functionality.

Use straightforward language appropriate for someone learning Django.

Do not include extensive:

- Historical test results or execution timings.
- Commit approvals and review acknowledgments.
- Repeated ADR rationale.
- Detailed implementation-session histories.
- Low-level validation edge cases that belong in tests or source comments.

Link to the relevant documentation instead.

Update the guide when meaningful application functionality changes. Minor implementation changes do not require rewriting unrelated sections.

### Developer Comprehension Checks

After each implementation phase, conduct an interactive quiz based on the actual code developed.

Emphasize:

1. Explaining relevant functions and their purpose.
2. Tracing a record through the application.
3. Identifying which files would need modification for a requested change.
4. Completing at least one practical code modification or debugging exercise.

Allow the developer to attempt answers before providing explanations.

Record the actual exercise, developer response, changes, and verification in `AI_LOG.md`.

Do not treat a generated guide, passing tests, or an unanswered quiz as evidence of developer understanding.

Developer comprehension and code acceptance require actual review and participation.

## 11. Documentation Responsibilities

Use each document for its intended purpose.

| Document | Responsibility |
|---|---|
| `AGENTS.md` | Standing instructions and development rules |
| `prototype/docs/IMPLEMENTATION_PLAN.md` | Project roadmap, milestones, and acceptance criteria |
| `prototype/docs/PHASE0_DESIGN.md` | Approved design direction and technical context |
| `prototype/docs/decisions/` | Why substantive decisions were made |
| `prototype/docs/DJANGO_GUIDE.md` | How the Django application works and can be modified |
| `AI_LOG.md` | AI contributions, developer involvement, and verification history |
| `prototype/README.md` | Installation, data acquisition, reproducibility, and startup |
| Tests and source comments | Detailed implementation behavior and edge cases |
| Pull requests | Reviewable change sets, decisions, and verification |

Avoid duplicating detailed information across documents when a concise explanation and link are sufficient.

Preserve important evidence in its appropriate location.

## 12. Course Deliverables and Priorities

The final submission requires more than a functioning Django application.

Preserve time for:

- The completed professional portfolio and bio.
- The approved proposal and consultation response.
- The runnable GridForecast prototype.
- A synthesis paper of 5–10 pages.
- Presentation slides.
- A narrated video of 5–15 minutes.
- Final repository verification.
- The instructor's live closeout and practical code review.

The implementation should progress toward useful functionality without allowing unnecessary complexity or documentation work to consume the time reserved for required deliverables.

### Deadline-Constrained Development

- The current submission target is November 29, 2026, at 11:59 p.m. Central, unless an instructor-confirmed deadline supersedes it.
- Prioritize completing the approved, demonstrable prototype and mandatory course deliverables over optional polishing, speculative refactoring, or additional infrastructure.
- Reuse existing approved models, services, commands, templates, and tests whenever appropriate.
- Prefer the simplest implementation that meets the approved functional, analytical, provenance, and reproducibility requirements.
- Consolidate redundant planning, documentation, and review activity without eliminating required developer approvals, substantive ADRs, tests, student-comprehension exercises, or AI-use records.
- Identify deadline risks and incomplete requirements promptly. Do not silently reduce approved scope or claim incomplete functionality is finished.
- Reserve development capacity for the synthesis paper, presentation, narrated video, portfolio, privacy remediation, and final reviewer-path verification.

### Final Verification

Before the final commit:

1. Confirm that all course-required files exist at their exact repository paths.
2. Verify that the root README links work.
3. Test the full prototype from a fresh clone using only documented instructions.
4. Confirm that the required full-year data can be obtained and processed.
5. Verify that all tests and required analytical workflows execute successfully.
6. Review the repository for credentials, sensitive data, and unintended files.
7. Confirm that the developer can explain and modify the important Django components.
8. Confirm that the AI-use disclosure and activity log are complete.

## 13. End-of-Task Reporting

At the end of each task, provide a concise report containing:

1. **Completed:** What changed and which files were affected.
2. **Verification:** Tests and checks actually run, with results.
3. **Outstanding:** Incomplete work, risks, or known limitations.
4. **Decisions:** Relevant ADRs and any new approvals required.
5. **Next step:** The smallest useful next task.

Do not repeat extensive implementation history already recorded elsewhere.

Do not claim that unfinished work is complete.

**The overriding goal is a functioning, reproducible GridForecast prototype that the developer understands, can independently modify, and can confidently defend during the capstone closeout.**