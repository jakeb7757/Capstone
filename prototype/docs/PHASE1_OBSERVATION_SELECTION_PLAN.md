# Phase 1 Task C — Demand, archived forecasts and selection

**Status:** Approved for implementation on November 13, 2026. The developer explicitly stated **"ADRs and Plan are approved."** This approves ADRs 0024/0025 and the exact implementation/files/tests below, including the discovery-only change to Task A's test. Generated-code acceptance, student comprehension, staging/commit/push and PR publication remain separate. Earlier documentation drafting was separately authorized; the proposal text below is retained as the execution contract.

**Prepared:** November 13, 2026, on `feat/phase1-task-c-observation-selection`, created from clean Task B HEAD `6a4c594`. Task B's models and publication records are inherited prerequisites. Local `main`/`origin/main` still point to Task A `0ac84e2`; no remote refresh or Task B merge verification was performed. This is a dependent branch until the student's Task B review/merge establishes the eventual PR base. Do not merge or rewrite either branch automatically.

## Objective and boundaries

Persist separate immutable demand and archived published-forecast candidates, then expose at most one explicitly reviewed revision for each family-specific key. Preserve source evidence, invalid inputs and conflicts; exclude unresolved or stale selections. This is the remaining electricity schema/selection task, using synthetic tests, before a separately planned real EIA importer.

The authentic SWPP slice remains UTC starts `[2025-07-07T00:00Z, 2025-07-14T00:00Z)`: 168 expected intervals. Task C does not import that slice, create weather/AnalysisRun models, calculate forecast errors or render a page. The complete SS → DM → BA → SS path remains unfinished.

## Governing decisions and recorded approval

Approved ADRs [0005](decisions/pr-phase0-design/0005-relational-record-families.md), [0006](decisions/pr-phase0-design/0006-revisions-idempotency.md), [0007](decisions/pr-phase0-design/0007-time-conventions.md), [0009](decisions/pr-phase0-design/0009-quality-gates.md), [0016](decisions/pr-phase0-design/0016-first-vertical-slice.md), and Task B's [0022](decisions/pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md)/[0023](decisions/pr-phase1-task-b-provenance/0023-import-transformation-identity.md) govern the existing identities, evidence and review policy. Framework, SQLite, security and documentation decisions also remain in force; see the [decision folder](decisions/pr-phase1-task-c-observation-selection/README.md).

Two new decisions were explicitly approved with this plan on November 13, with one authoritative record each:

1. [ADR-0024](decisions/pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md): derive current selection from an append-only, numbered decision ledger and its exact reviewed evidence set. No separate mutable current pointer or candidate `is_selected` flag.
2. [ADR-0025](decisions/pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md): store these two source families as signed integer MW, supported by inspected saved-source precision. Retain original strings, reject unsupported fractional precision without rounding, and make no numeric-storage decision for other families.

The developer's "ADRs and Plan are approved" statement covers both records and this exact file/behavior/test plan. Documentation drafting approval, prior ADR approval and automated checks were not used as substitutes. If implementation exposes another substantive decision, stop and propose it.

## Concrete models

Use the existing app-default BigAutoField identities and PROTECT on all foreign keys. No schema migration creates source data, authorities, series, hours or decisions.

| Model | Proposed fields | Identity and constraints |
|---|---|---|
| SeriesDefinition | `authority`: FK Authority; `family`: CharField(20), demand/published_forecast; `product`: CharField(16), D/DF; `units`: CharField(8), MW; `description`: TextField | Unique authority + family + product. Database checks permit only demand/D/MW and published_forecast/DF/MW in this task. No speculative fuel/neighbor/weather columns. |
| DemandObservation | `series`: FK SeriesDefinition; `authority_hour`: FK AuthorityHour; `source_record`: FK SourceRecord; `source_value_field`: CharField(128); `value_mw`: BigIntegerField | Unique series + authority_hour + source_record. Family must be demand; reporter must match the hour's authority. Source field identifies the original string in the SourceRecord object's raw payload. |
| PublishedForecastObservation | Same fields as DemandObservation | Separate table; family must be published_forecast. Series product identifies the archived DF product; authority_hour is the target interval, not issue time. No invented issue timestamp. Same family-specific candidate key. |
| QualityIssue | `series`: FK SeriesDefinition; `authority_hour`: FK AuthorityHour; `source_record`: nullable FK SourceRecord; `code`: CharField(24), missing/invalid_numeric/unsupported_precision/conflict/anomaly; `message`: TextField; `created_at`: DateTimeField | Append-only evidence scoped to a series/hour, with optional raw-record evidence even when no numeric candidate exists. No automatic coverage exception or general quality-gate waiver. |
| SelectionDecision | `series`: FK SeriesDefinition; `authority_hour`: FK AuthorityHour; `sequence`: PositiveIntegerField; `outcome`: CharField(12), selected/excluded/unresolved; `demand_candidate`: nullable FK DemandObservation; `forecast_candidate`: nullable FK PublishedForecastObservation; `reviewed_evidence`: JSONField; `reason`: TextField; `reviewer`: CharField(120); `decided_at`: DateTimeField | Unique series + authority_hour + sequence; database check sequence > 0 and outcome vocabulary. Selected requires exactly one typed candidate; other outcomes require neither. Cross-family/key coherence is validated explicitly. |

Explicit `full_clean()` validates family/reporter relationships, nonblank evidence/reasons/reviewer, aware evidence timestamps, source-field/value agreement and persisted-evidence immutability. Reuse the existing validation approach without a generic repository/model framework or save override. Database constraints enforce keys, valid fixed choices and the selected-pointer shape; they do not enforce cross-table family relationships, evidence immutability or arbitrary JSON contents. Document/test these boundaries rather than claiming direct SQL/bulk updates are safe.

Series definitions and candidates are immutable through the supported workflow. A parser correction creates a different ImportRun/SourceRecord under ADR-0023, rather than replacing a candidate. This first SeriesDefinition contract supports D/DF only; other products/families and eligibility-date semantics receive their later concrete plans/decisions.

## Numeric validation and candidate registration

Implement a small integer-MW conversion function, not an EIA file parser. Accept a string with surrounding whitespace, optional ASCII sign, digits and an optional decimal fraction. Preserve the original string unchanged in SourceRecord. A fractional part containing only zeros is numerically integral; `12`, `12.0` and `+0012.000` therefore normalize to 12. Blank/null means missing. Reject nonnumeric text, NaN/infinity, grouping separators, scientific notation, a nonzero fractional part and values outside signed 64-bit range. Distinguish missing, invalid numeric and unsupported precision in issue evidence. Do not convert through float, truncate, interpolate or substitute zero. A real zero and a negative integer remain numeric candidates; storage validity does not certify physical validity.

Each candidate's `source_value_field` must identify an existing string in a dictionary-valued SourceRecord.raw_payload. Validation rederives its exact integer and checks agreement with `value_mw`; no second copy of the raw token is necessary. SourceRecord continues to retain original timestamp labels and locator evidence. This contract deliberately supports named-column electricity records; it does not change the broader SourceRecord JSON contract.

Provide a bounded registration function accepting an existing series/hour/SourceRecord/field. It normalizes, validates and writes within `transaction.atomic()`. The same candidate identity returns the existing candidate only if every identity/value/field agrees; a contradictory reuse raises an error. Missing/invalid/unsupported values retain the SourceRecord and record a key-scoped issue without creating a numeric candidate. Repeating that registration must reuse its matching issue, not multiply issues. A newly retained different integer for an existing key records conflict evidence. Equivalent numeric values from different source records remain separate candidates without becoming extra hours. Registration never selects a candidate or marks an import successful.

Selection requires the chosen candidate's ImportRun to be succeeded; pending/failed imports cannot contribute a currently selected observation. Import execution, exact raw-column mapping, row locators, retries and source-specific rejection policy remain the real importer's future plan. Task C's helper does not certify that supplied source fields/time normalization are scientifically correct.

## Selection workflow and read contract

1. For one series/hour, obtain all retained candidate IDs from its typed family and all QualityIssue IDs for that key. A decision stores `reviewed_evidence` as exactly `{"candidate_ids": [...], "quality_issue_ids": [...]}`, with sorted, unique, positive integer IDs matching those complete sets.
2. An explicit decision function takes the requested outcome, typed candidate if selected, reason and reviewer. Within one transaction it checks the supplied reviewed sets against the database, validates all relationships, and appends sequence 1 or previous maximum + 1. It does not update or delete prior evidence. A uniqueness/SQLite locking failure is an error, not permission to retry silently or overwrite history. The supported prototype workflow is serialized local writes; concurrent multi-user operation is outside scope.
3. The read function considers only the greatest sequence for the key. If there is no event, its outcome is unresolved/excluded, its reviewed IDs differ from current evidence, or the chosen candidate's import is no longer succeeded, return no selected observation and an explicit reason. Never fall back to an older selected event.
4. A new candidate **or issue**, even equivalent-valued evidence, makes an older selected event stale until another explicit review. This conservative rule prevents new evidence from silently inheriting approval. A different numeric value also retains conflict evidence. Prior decisions remain inspectable as statements about the evidence reviewed at that time.
5. Resolving a conflict requires choosing one candidate and documenting why; the reviewed set includes every alternative and issue. This resolves revision choice only. It does not waive ADR-0009 coverage/physical-quality gates or claim source vintage truth. Missing/invalid candidates cannot be selected; an anomaly's effect on a future analytical sample must follow its separately approved policy.
6. The selected-row API returns zero or one candidate per key. Separate demand/DF selections can be paired on AuthorityHour without a Cartesian join over candidate revisions. Tests demonstrate this pairing; no reliability metric or view is added.

This history-derived approach is deliberately small. No mutable selected cache, administrative resolution UI, generic foreign key, M2M evidence framework or analysis-run model is added. Future AnalysisRun must freeze actual candidate/decision IDs under ADR-0006; Task C does not claim to implement that persistence.

## Exact implementation file proposal

Paths are under `prototype/` unless identified as root. Earlier documentation drafting approval covered only six paths; the later explicit ADR/plan approval covers the complete 18-path implementation list below.

| File | Intended change |
|---|---|
| gridforecast/models/electricity.py | SeriesDefinition and two immutable typed observation models |
| gridforecast/models/revisions.py | QualityIssue and SelectionDecision with explicit validation/constraints |
| gridforecast/models/__init__.py | Export exactly the five new models |
| gridforecast/migrations/0003_electricity_selection.py | Generated/reviewed schema-only migration; existing migrations unchanged |
| gridforecast/ingestion/electricity.py | Exact integer conversion and bounded idempotent candidate/issue registration |
| gridforecast/selection.py | Append decision and resolve current selection; no generic service framework |
| gridforecast/tests/test_electricity.py | Synthetic numeric, model, key, lineage and registration contracts |
| gridforecast/tests/test_selection.py | Synthetic evidence freshness, conflict/history, exclusion and join contracts |
| gridforecast/tests/test_authority_spine.py | Only model-discovery imports/assertion/name updated from six to eleven; authority/time tests unchanged |
| README.md | Actual commands/schema status and limitations; AI-use disclosure |
| docs/DJANGO_GUIDE.md | Explain actual fields, keys, validation, migrations, selection examples and direct-write limits |
| docs/IMPLEMENTATION_PLAN.md | Link Task C and record actual outcomes without changing phase scope |
| docs/PHASE1_OBSERVATION_SELECTION_PLAN.md | Record actual approvals, execution, checks and review outcomes |
| docs/decisions/pr-phase1-task-c-observation-selection/0024-revision-selection-ledger.md | Record approval only if explicitly granted; preserve proposal history |
| docs/decisions/pr-phase1-task-c-observation-selection/0025-whole-mw-storage.md | Record approval only if explicitly granted; preserve evidence/decision history |
| docs/decisions/pr-phase1-task-c-observation-selection/README.md | Originating-task decisions, real PR URL only when one exists |
| docs/decisions/README.md | Global index/status links |
| Root AI_LOG.md | Contemporaneous work, exact tests, decisions and actual human-review evidence |

No existing provenance/authority model or migration, dependency, settings, URL, instructor file or source artifact is changed. No source data is copied or downloaded. No weather/full-study scaffolding, new third-party service, production data or issue-resolution interface is included. Unexpected scope must be reported before editing.

## Acceptance criteria and reproducible verification

1. Django discovers eleven models. Inspect generated operations/SQL: only five declared new tables, their constraints/indexes and protected relationships; no seed/import/data migration. Fresh migration plan/application and no-drift check pass.
2. Database tests cover duplicate series/candidate/decision keys, legal separate authorities/families/products, valid pointer shapes, protected lineage and invalid choice checks. Validation tests cover cross-authority/family/key mismatches, wrong source fields/value text, immutable evidence and aware timestamps. Deliberate bypass tests distinguish application validation from database enforcement.
3. Integer tests cover genuine zero, meaningful negative retention, signed-64-bit endpoints, out-of-range input, whitespace/leading zeros/integral fractions, nonzero fractions, missing/null, malformed/non-finite/exponent/grouped input and the original source token surviving unchanged. Assert no float conversion/rounding or fabricated numeric row. Every rejected input retains raw evidence and the right issue category.
4. Re-registering the same source identity is idempotent; different source/transform revisions remain separate candidates; contradictory reuse fails without overwriting. Repeated missing/invalid registration does not multiply matching issues.
5. No event/unresolved/excluded/stale state returns a candidate. The latest sequence controls selection. Wrong-family/hour pointers and incomplete/foreign evidence snapshots fail. New candidate/issue invalidates an older selection, including equal-valued evidence. Pending/failed imports cannot be selected. Explicit conflict review can select one valid succeeded-import candidate; old events/alternatives/issues remain.
6. A transaction failure leaves no partial decision/registration evidence. Demonstrate uniqueness failure behavior; do not claim concurrent production guarantees. Selected demand/DF joins return at most one paired row per AuthorityHour, preserve gaps, and do not manufacture rows for empty spine hours. Distinct UTC instants at a repeated Central hour remain distinct; reuse the existing clock tests without altering them.
7. Prior 48 tests plus the two new modules pass. Ordinary application tables remain empty after isolated tests, assuming the preflight confirms the currently empty local database. Do not delete or reset a populated database to make this assertion pass.

Proposed commands from `prototype/`, after the README's existing Python 3.12/venv/process-only secret setup (Windows shown):

```powershell
.venv/Scripts/python.exe --version
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations gridforecast --name electricity_selection
.venv/Scripts/python.exe manage.py sqlmigrate gridforecast 0003
.venv/Scripts/python.exe manage.py migrate --plan
.venv/Scripts/python.exe manage.py migrate --noinput
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
git diff --check
```

POSIX uses `.venv/bin/python` for the same commands. Inspect migration SQL before applying it. Check normal ORM counts read-only before/after tests, and verify links, exact file scope and ignored generated files. These are **planned application checks, not executed results**. Native Windows verification cannot establish macOS/Linux execution; HTTP, authentic imports, annual preparation, weather, regression and source-to-screen verification remain outside this task.

## Risks, rejected alternatives and review

- Whole-MW storage is source/family-specific. Fractional or out-of-range future values remain preserved as raw evidence with explicit issues; accepting them requires a reviewed storage change. No statement that all EIA families are integers.
- History-derived reads inspect evidence sets and may require more queries than a mutable pointer. The bounded slice favors explainability; optimize only with a later reviewed need.
- All new evidence requires explicit review, including equal values. This costs review effort but prevents silent approval inheritance. The later importer must plan a concrete reviewed initial-selection workflow; this task adds no automatic human approval.
- Model `full_clean()` and supported functions cannot prevent arbitrary SQL/ORM updates/deletes. Do not advertise tamper-proof append-only storage. Local serialized transactions and database uniqueness have limited concurrency scope.
- QualityIssue is minimal evidence, not the full coverage engine. A selected archived revision is neither physically certified nor proven as-issued. Forecast issue time remains unknown; NOAA weather remains a separate later proxy task.

Rejected alternatives are explained in the approved ADRs: candidate selection flags or a duplicated mutable pointer/history; last-write-wins; automatic newest-source/equal-value selection; floating MW with binary approximation; arbitrary fixed decimal scale; implementing all families/importers/views now. These decisions preserve the approved Phase 1 boundary.

After approved implementation and passing checks, supply status, full diff, actual tests and named proposed commit contents. The student must review generated code and the staged diff before a separately authorized commit, provisionally `Add electricity revisions and selection`. Push/draft PR remain separately authorized. Do not stage, commit, push, merge, mark ready or approve from drafting approval.

Ask scoped review questions and one practical changed-fixture/debugging task after implementation, without supplying answers first. Record actual attempts/reruns separately from agent checks. The complete Phase 1 quiz/source-to-browser trace remains due when that phase exists.

## Drafting verification — November 13, 2026

Reviewed the governing proposal/consultation, diagram structure, instructor feedback/addendum, roadmap/design, relevant ADRs, current models/tests and Task B review/publication history. Inspected saved D/DF text precision and computed five file hashes read-only; details are in ADR-0025. This is a new bounded source-precision probe, not an importer rerun, fresh download, source-quality certification or API test. No application code or tests have been changed/run. Documentation checks and their actual results are recorded in the root log after drafting.

[Task A plan](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) · [Task B plan](PHASE1_PROVENANCE_PLAN.md) · [AI activity log](../../AI_LOG.md)

## Implementation and checks — November 13, 2026

The developer explicitly approved both ADRs/this plan, and separately edited their status headers to Approved. Recorded that evidence before implementation. Implemented exactly the declared five models, one schema migration, registration/selection helpers, two synthetic test modules and discovery-only adjustment. No additional architectural choice or file-scope expansion was needed. All prior authority/hour behavior tests, provenance code/tests/migrations, requirements, settings, URLs and instructor/source files remain unchanged.

`parse_whole_mw` uses a strict ASCII number-text grammar and exact integer operations with explicit bounds; it strips leading zeros before conversion and never uses float. Registration reloads persisted inputs, validates them, reuses matching identity/issue evidence and rolls back on failure. It returns a candidate or None; issue evidence remains queryable by key/source. Selection snapshots are exactly candidate_ids/quality_issue_ids, and current reads return `(candidate_or_none, reason)` from the highest sequence only. Caller-provided reviewer text is attribution, not authentication or proof of human review. The local serialized-write and direct-ORM-bypass limits remain explicit.

All commands below ran from prototype/, using the existing `.venv/Scripts/python.exe` and generated process-only DJANGO_SECRET_KEY via Python subprocess launchers. No key was printed/saved.

| Actual command/check | Result |
|---|---|
| Python/SQLite probe; -m pip check | Python 3.12.14; SQLite 3.53.1; no broken requirements |
| Preflight read-only ORM counts | Zero rows in all six existing models |
| manage.py check | No issues |
| manage.py makemigrations gridforecast --name electricity_selection | Generated 0003: five CreateModel, two AddField, nine AddConstraint operations |
| manage.py sqlmigrate gridforecast 0003; migration file inspection | Only declared schema/keys/checks/indexes/PROTECT relationships; bigint values; no RunPython/RunSQL/seed/source operation. Generated SQLite table rebuild/copy SQL is ordinary schema construction. |
| manage.py migrate --plan | Only 0003 pending, with declared operations |
| manage.py migrate --noinput | 0003 applied successfully |
| manage.py makemigrations --check --dry-run | No changes detected |
| manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2 | **92 passed in 1.305s**, OK; isolated in-memory database built 0001–0003 and was destroyed by Django |
| Post-test ordinary ORM counts | Zero rows in all eleven models |

There were no failed application tests. The new 44 tests cover the approved criteria alongside the prior 48; forced errors inside rollback/bypass tests are synthetic expected behavior. The new suite does not implement/test a real EIA raw-label parser or as-issued forecast history. No source import, source download, actual analytical result, HTTP/browser test, weather/regression, annual study preparation or native macOS/Linux Task C run occurred. This does not complete Phase 1.

README, Django guide, roadmap, decision indexes and AI log now explain the actual code/results. Documentation/scope/links and the full review patch are checked separately with results recorded in the log/completion handoff. No code acceptance, student rerun/practical attempt or full/staged review is inferred. Nothing staged, committed, pushed or published; next is student code/diff inspection and scoped questions/practical debugging, followed by any separately authorized Git action. The full Phase 1 source-to-browser review remains required later.

## Student review progress — November 13, 2026

The student's first answer identified selection review as applying to a specific evidence set; the second identified application checks involving relationships between records. Feedback confirms these scoped principles: equal numeric values do not transfer approval to new source evidence. SQLite still enforces the declared foreign keys, uniqueness and row checks; full_clean validates family/authority/source-value agreement, and supported selection services validate complete current evidence and import eligibility. These answers are not blanket code acceptance or proof of complete Phase 1 understanding.

For the practical task, the student supplied a one-test run ending in QualityIssue.DoesNotExist at the conflict-issue lookup, with `Ran 1 test in 0.037s`, and explained that first/second values match, so they are not conflicting. This correctly explains the deliberate changed-fixture failure: equal-valued candidates create no conflict issue. The earlier stale-evidence assertion was reached successfully; the additional candidate still changes the reviewed ID set. This is student-supplied execution/debugging evidence, not an agent test failure or a production defect.

Read-only inspection confirms the second value is restored to `"101"`. The agent did not edit or run the student's exercise. At that review boundary, no restored full-suite result had been supplied, and no prediction before execution was inferred. The student-restored combined run and full-diff/code/staged reviews were still pending then. No source/model claim or decision changed; the prior agent 92-test pass remains separate evidence.

The student then supplied `Ran 92 tests in 1.256s` / `OK` in response to the restored five-module rerun command. Record a student-reported restored **92-test pass in 1.256s**, separately from the agent's prior 1.305s pass. This resolves the deliberate exercise failure and completes the scoped changed-fixture/explanation/restored-run exercise. No full-diff/code acceptance, staged inspection, Git authorization or broader understanding is inferred. Refresh the complete unstaged review patch after status reconciliation; next is student inspection of that full diff.

The student subsequently stated **"Review complete"** in response to the refreshed full-diff handoff. Before acknowledgment edits, the complete working package exactly matched the supplied 18-file patch, SHA-256 `40f3a40ea329b8bd5bae6cd750fd4c9960581feef2ccc2c98218bfbacd574e69`. Record full-diff review, not commit/push authorization or blanket comprehension. Reconcile only existing review-status documentation; code/tests/migration remain unchanged. Prepare the 18 named paths for staged inspection, with provisional subject `Add electricity revisions and selection`. The student must inspect the staged diff and explicitly authorize committing; no push or PR is authorized.

The student then explicitly stated **"Staged diff inspected; commit, push, and draft PR authorized."** Before acknowledgment edits, the staged package exactly matched the supplied 18-file staged patch, SHA-256 `8c44af25128d1206d6c387e31c307fb48a95daed1621eeabe53cdc0b15e1eca0`, with no unstaged/untracked files. This authorizes the named commit, normal feature-branch push and a draft PR, not PR-ready/approval/merge or broader comprehension.

Read-only remote preflight/fetch and GitHub API inspection now confirm Task B was squash-merged into remote main as `ea7d92b498d7ddae8c212b09bdbc919475753f4c`; its file tree is identical to inherited Task B `6a4c594`. No existing Task C remote branch/PR was found. After the authorized commit, align only the unpublished Task C commit onto this identical merged base before normal push. This does not rewrite shared history or modify local main. Git/PR history and completion readback supply actual final hashes and publication outcomes. The prior agent/student tests remain applicable to unchanged code; no application rerun for these audit-only edits.
