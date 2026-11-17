# ADR-0029: Keep weather report candidates separate from electricity

**Status:** Approved
**Date:** 2026-11-16
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-16 — The developer explicitly stated "ADR approved, you're clear to get started" after receiving this record and its concrete W1 plan. This approves W1's twelve-file scope, including the discovery-only existing-test update. Earlier proposal/drafting language below is retained as history; this header governs. W2/W3 and Git publication remain separate.

**Source-column erratum (2026-11-17):** The authentic GHCNh v1.1 parents inspected under Approved ADR-0030 use `STATION`, not the historical `Station_ID` spelling below. Developer approval of ADRs 0031-0033 and B1 authorizes correcting only this raw station-field mapping and its tests. Preserve the original source field; no alias or raw rewrite is introduced. All other W1 schema/time/lineage requirements and this Approved status remain unchanged. B1 also implements the separately approved numeric extension in [ADR-0032](../pr-phase1-noaa-import/0032-temperature-storage.md).

This record includes the Phase 1 weather task sequence and the concrete first task below. The student authorized drafting and renaming the current branch, not acceptance of this decision or implementation. No weather code, migration, source package or database rows have been created.

## Context

The first authentic slice needs NOAA temperature reports for SWPP's fixed primary stations, KOKC/KICT/KOMA, during UTC observation times **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**. The independent electricity spine contains 168 expected intervals. Weather can have several reports per station/hour, rejected reports and missing hours; its report count is not another authority-hour denominator.

Approved [ADR-0005](../pr-phase0-design/0005-relational-record-families.md) requires separate station/report, mapping and derived hourly groups. [ADR-0007](../pr-phase0-design/0007-time-conventions.md) preserves weather observation instants as UTC points. [ADR-0008](../pr-phase0-design/0008-noaa-weather-proxies.md) already governs the primary stations, QC, hourly ranking and minimum-station composites. Those policies remain approved.

The implemented SeriesDefinition, QualityIssue and SelectionDecision are specifically D/DF models. Their constraints and typed pointers cannot represent station reports. Extending them implicitly would change the reviewed electricity contract. The next small prerequisite is a weather report candidate schema that reuses source provenance while leaving hourly selection and numeric/QC policy execution to subsequent tasks.

## Decision

Propose two weather-specific models in `gridforecast/models/weather.py`, using existing BigAutoField identities and explicit model validation:

| Model | Proposed fields and constraints |
|---|---|
| WeatherStation | Unique `ghcnh_id` CharField(max_length=32), nonblank and without surrounding whitespace. This is the exact GHCNh station identifier, not an invented airport-to-GHCNh mapping. |
| WeatherObservation | `station` ForeignKey(PROTECT); `source_record` OneToOneField(PROTECT); `observed_at_utc` DateTimeField; `report_type` CharField(max_length=64), `source_code` CharField(max_length=64), `source_station_id` CharField(max_length=128), all allowing the source's empty string. |

Each WeatherObservation identifies the **temperature report component** of one retained source row. The SourceRecord retains every original field, including temperature text, measurement/QC codes, other variables, station metadata and time fields. This first schema task stores no separately converted numeric temperature and makes no claim that a report is usable. Missing/flagged/non-numeric temperature text can still have a report candidate when its station/time identity is structurally interpretable. A structurally uninterpretable row remains raw source evidence for the later import task; no timestamp is fabricated for it.

The logical temperature report identity is `(GHCNh station, observation UTC instant, temperature report type, temperature source code, temperature source-station ID)`. Candidate identity additionally includes SourceRecord. Do not enforce uniqueness on the logical identity across different source records: that would erase revisions or make conflicting raw evidence impossible to retain. The one-to-one source-record constraint prevents registering the same row's temperature component twice. It does not deduplicate equal-valued reports from different rows or imports.

`full_clean()` must check the station relationship and timestamp/identity fields against the retained raw report, using `Station_ID`, `Year`, `Month`, `Day`, `Hour`, `Minute`, `temperature_Report_Type`, `temperature_Source_Code` and `temperature_Source_Station_ID`. Require those named fields and the `temperature`, `temperature_Measurement_Code` and `temperature_Quality_Code` fields as strings; empty value/code strings remain empty. Parse date parts explicitly as UTC, reject invalid components and naive supplied instants, and require agreement with `observed_at_utc`. Do not subtract EIA's hour-ending offset or require a weather point to fall exactly on an hour. Preserve source spelling in raw_payload and the identity strings; do not trim away identity differences.

Use the existing immutable-evidence validation approach: reject changes to persisted station identity and every persisted candidate field through `full_clean()`. Do not override save, add signals or introduce a generic persistence abstraction. Foreign keys and one-to-one uniqueness are database constraints; cross-row/raw-payload agreement, awareness and immutable-evidence checks remain application validation. Direct ORM/SQL writes can bypass those checks, as with existing provenance models.

Give WeatherObservation an index on `(station, observed_at_utc)` for the later bounded station-hour query. Export both models through models/__init__.py. Generate a schema-only migration after 0003; seed no stations, mappings, observations or expected hours. Do not constrain the tables to the development week, so later warm-up/full-study records remain possible.

Station display names, coordinates, airport aliases and inventory provenance remain in raw source evidence until the separately approved versioned mapping task gives their interpretation a concrete representation. In particular, do not guess the three GHCNh IDs from ICAO labels or treat current station metadata as immutable historical geography.

## Alternatives Considered

- Reuse D/DF series, issue and decision tables: rejected because electricity authority/hour keys and typed MW pointers do not represent station/time/report identity.
- Store only one weather value on AuthorityHour: rejected because it loses report multiplicity, rejected evidence, station contributors and source revisions.
- Enforce station/time or logical-report uniqueness across all imports: rejected because immutable revisions need distinct candidate identities. Conflict detection and reviewed eligibility belong in the later import/selection workflow.
- Add all weather models, numeric storage, source acquisition and selection in one task: deferred to smaller tasks so the student can review keys before parser and aggregation behavior.
- Copy station labels, coordinates and every raw measurement into mutable station/candidate columns now: rejected as redundant interpretation before the source/mapping contract is inspected.

## Rationale

Two source-linked models establish explainable weather identities without changing the accepted electricity implementation. Preserving the complete source record keeps temperature, flags and metadata available for the later parser and source-to-screen trace. Candidate registration does not grant review approval or quality eligibility.

## Consequences

This prerequisite is intentionally not a working weather importer or a complete weather schema. It does not finish the first SS → DM → BA → SS slice. Numeric decoding/storage, weather-specific quality evidence, revision review, versioned station mapping and hourly derived lineage still need separately documented implementation decisions and concrete plans.

The application must never use all WeatherObservation rows directly in an analytical hour join. Later selection must resolve candidate evidence before applying ADR-0008's within-hour ranking. Equal-value extra evidence is still extra evidence; successful imports and deterministic ranking do not fabricate human revision approval.

Raw source fields remain the authority for station descriptions and temperatures at this stage. Schema tests use clearly synthetic reports and do not establish actual SWPP station identities, source quality, weather coverage or historical publication times.

## Verification

The proposed first task below covers Django model discovery, uniqueness, protected relationships, UTC point handling, raw-field agreement, retained revision multiplicity and validation boundaries. No application tests or migration execution have been performed for this proposal. Documentation checks are recorded separately at the end of this record and in [AI_LOG.md](../../../../AI_LOG.md).

## Phase 1 weather sequence

The approved scope remains the complete weather leg for the fixed SWPP week. Implement it through the following separately reviewed tasks; approval of the first task does not authorize the others.

| Task | Objective and acceptance boundary | Reproducible verification after implementation |
|---|---|---|
| W1 — Report candidate schema | The two models above, schema-only migration and synthetic identity tests. Existing electricity behavior/data stay intact. | `python manage.py test gridforecast.tests.test_weather gridforecast.tests.test_authority_spine --verbosity 2`, plus the complete existing suite. |
| W2 — Bounded NOAA source package and import | Inspect the actual frozen station-year parents/acquisition evidence; establish verified GHCNh IDs, exact headers, units, null tokens, raw locators and hashes. Draft separate source/locator, numeric-storage and import-lifecycle ADRs as needed, then approve the concrete files/tests. Build a raw-byte development package retaining all in-window rows, including rejected/duplicate evidence. Import/reimport preserves evidence, failure state and prior electricity selections; no automatic revision approval. | Planned `python manage.py test gridforecast.tests.test_noaa_import gridforecast.tests.test_weather --verbosity 2`; real package/hash/locator audit and explicitly scoped import/reimport with actual counts. |
| W3 — Reviewed weather selection and hourly proxies | Approve a weather-specific quality/revision workflow and versioned mapping/derived-lineage representation before implementation. Produce station-hour choices and authority-hour temperature context under ADR-0008, retaining complete evidence, contributors, exclusions and stale-input detection. No backup substitution. | Expanded `python manage.py test gridforecast.tests.test_weather --verbosity 2`; tests for QC/ranking, conflicts/review, coverage, minimum primaries, contributor weights and join cardinality; independent real-hour contributor trace. |

W2 and W3 must supply exact file lists before implementation; this table is their roadmap, not blanket approval. Allocate new ADR IDs from the actual global sequence when drafting. No ADR-0030 or later record is created or accepted by mentioning an uncovered decision here.

Weather completion requires all three tasks and the actual source-to-ORM-to-proxy trace. Then a separate Phase 1 analysis task persists paired-error results and weather context in AnalysisRun, followed by a selector/view/template task. The existing source anchor remains D=43,926 MW and DF=46,798 MW at 2025-07-07T00:00Z; its weather value/contributors must be measured, never invented.

### W2/W3 constraints already settled by approved decisions

- Preserve observation UTC points. The station hour is the containing half-open UTC interval `[h, h+1h)`; a point exactly at h+1h belongs to the next interval. No EIA minus-one-hour conversion or rounding future points backward.
- Execute ADR-0008's FM15/FM16, QC blank/1/5, temperature range −90..60°C and excluded measurement codes 1/5/6/7/8/E. Blank QC is unflagged, not fully validated. Raw Celsius must not be divided by ten a second time. The forthcoming numeric ADR must define exact representation and unsupported precision behavior from inspected source evidence.
- Select the latest accepted point inside each UTC hour; ties follow FM16, lexical source code, then source row. Inspect the saved audit's precise row-order convention before implementing it. A conflicting logical raw identity must stop selection and remain attributable; never hide it with a tie-break.
- Use only the three fixed SWPP primaries with equal fixed weights and at least two usable stations. With two contributors, renormalize equally across those two; with fewer than two, retain missingness rather than a numeric proxy. Keep actual contributor timestamps and report/selection identities. Version mapping, QC and transformation inputs.
- There are **504 expected station-hour slots** (3 × 168) and **168 expected authority-hour proxy slots**. Neither number promises valid observations. Report raw/candidate/usable/rejected/missing counts separately. At most one selected station point per station/hour and one proxy per definition/authority-hour may enter analytical joins.
- Preserve ADR-0009's annual/monthly station and composite coverage gates. A one-week diagnostic cannot certify an annual/monthly pass. Do not interpolate, invent zeros, silently substitute backups or lower thresholds. Retain gaps and exclusion reasons even where other metrics have usable data.
- Snapshot construction must preserve original PSV headers/selected row bytes, parent hashes, real retrieval evidence, exact parent-row mappings and dataset citation under ADR-0017. An extract build time is not an official retrieval time. Use dataset-local byte-preservation rules for hashed sidecars when that package's exact file plan is reviewed.
- Existing provenance identity is reusable; ADR-0027's EIA executor is not implicitly a generic NOAA executor. Approve the NOAA lifecycle, transaction/reuse verification and pending/failed-state policy before code. Do not refactor the accepted electricity pipeline simply to share code.
- Historical observed temperature is retrospective context, not a historical weather forecast or BA-wide load exposure. Later regression uses contributor-level +24h **assumed** availability against prediction origin; W3 must retain observation instants needed for that future check, without claiming it ran here.

### Evidence available and still required

Local Git inspection on November 16 found main's EIA and initial-selection merges at `04843ac` and `b750157`. The prior log records 153-test agent/student passes and 336 electricity decisions/168 selected pairs. Those are historical results; no application suite or ordinary database was inspected in this planning session. The current URL configuration is empty.

The historical source cache documented in Phase 0 is a Windows path outside this macOS checkout. A filename search under the local Documents directory found no matching GHCNh parents or saved audit manifest. This is a search result, not proof that no copy exists elsewhere. The repository contains no committed NOAA package. Before W2 can be finalized, inspect the saved station-year bytes, original retrieval metadata and mapping/audit evidence at a supplied/discovered location, or propose an explicit official-source retrieval with its actual new vintage. Do not silently replace the approved frozen snapshot or invent historical acquisition metadata. W1 does not depend on obtaining those files.

For format context, consulted NOAA's [GHCNh product page](https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly), [dataset metadata](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc%3AC01688) and indexed [v1.1 documentation](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh_DOCUMENTATION.pdf) on November 16. They describe station-indexed PSV reports, UTC timestamps and temperature in Celsius. The direct PDF open failed on its served content type; indexed documentation excerpts were available. No full PDF inspection, station-year source retrieval or saved-audit reproduction is claimed. Official documentation does not authenticate the old frozen parents.

## Concrete W1 implementation plan for approval

**Objective:** Add source-linked weather station and temperature report candidates with explicit keys, raw agreement and synthetic ORM tests, preserving existing electricity import and selection behavior.

**Branch/base:** `docs/phase1-weather-plan`, renamed from `docs/phase1-status-20261116` at the student's request, based on local `b750157`. Preserve the prior uncommitted status-check AI-log entry. No fetch/remote verification was performed. A later approved implementation can continue here unless the student chooses another feature-branch name; no work occurs on main.

**Drafting scope now:** Only this Proposed ADR/embedded plan and root AI_LOG.md. A later approved W1 implementation includes the exact twelve paths below. No new indexes or roadmap files have been edited during drafting.

| File | Intended W1 change |
|---|---|
| `prototype/gridforecast/models/weather.py` | Add WeatherStation and WeatherObservation, raw-field validation, evidence-change checks, protected relationships and station/time index. |
| `prototype/gridforecast/models/__init__.py` | Export exactly the two new models. |
| `prototype/gridforecast/migrations/0004_weather_reports.py` | Generated/reviewed schema-only migration depending on 0003. |
| `prototype/gridforecast/tests/test_weather.py` | New synthetic schema/identity/raw-agreement tests; no downloaded fixture or approval impersonation. |
| `prototype/gridforecast/tests/test_authority_spine.py` | Only update the discovery test name/imports/expected model set from eleven to thirteen. Preserve every existing behavior fixture/assertion. This narrow exception needs explicit approval with the plan. |
| `prototype/README.md` | Describe actual schema/test status and remaining source/selection/proxy work; retain setup and limitations. |
| `prototype/docs/DJANGO_GUIDE.md` | Explain actual weather keys, source relationships, UTC points, validation boundaries and migration with a code-grounded query. |
| `prototype/docs/IMPLEMENTATION_PLAN.md` | Link this task and record actual weather progress without changing approved phase scope or erasing history. |
| `prototype/docs/decisions/README.md` | Index ADR-0029 with its actual review status. |
| `prototype/docs/decisions/pr-phase1-weather-schema/README.md` | Originating-task index and governing ADR links; actual PR URL only after separately authorized publication. |
| `prototype/docs/decisions/pr-phase1-weather-schema/0029-weather-report-schema.md` | Record explicit approval, actual checks and scoped review evidence; preserve decision history. |
| `AI_LOG.md` | Contemporaneous work, files, decisions, actual verification and student review. |

No source package, numeric-temperature column, weather quality/selection/proxy model, importer/command, settings, URL, dependency, existing migration, electricity service, prior behavior test or instructor file is part of W1. A discovered need to change the proposed schema or expand files returns for review before implementation.

### W1 acceptance criteria

1. Django discovers exactly thirteen models. The migration contains only the two declared tables, relationships, unique identity and station/time index, with no seed data. Inspect operations/SQL and forward migration plan; no migration drift afterward.
2. Duplicate GHCNh IDs and a second temperature candidate for the same SourceRecord fail database uniqueness. Protected relationships reject deleting a referenced station or SourceRecord through the ORM. Different source records with equal or conflicting logical identities can coexist as candidates without implying selection.
3. Aware minute-level weather instants round-trip as UTC points. Equivalent offset representations resolve to the same instant; naive datetimes fail validation. Midnight/year-boundary and repeated Central local-hour fixtures remain distinct UTC points. Weather validation never subtracts an hour or fabricates an AuthorityHour.
4. Missing/wrong raw keys, non-string raw values, station/identity mismatch, invalid UTC date components and disagreement between supplied and raw time fail `full_clean()`. Blank temperature/measurement/QC/source attributes remain inspectable source values; temperature eligibility is not asserted. Raw source text and source-record lineage remain unchanged.
5. Existing persisted candidate/station evidence cannot be changed through supported validation. Demonstrate the actual boundary between application checks and database constraints without claiming protection against arbitrary SQL.
6. All existing 153 tests, plus new weather tests, pass in the isolated Django database. The discovery-only edit is inspected separately. No existing electricity behavior/assertion is weakened to obtain a pass.
7. Before ordinary forward migration, inspect existing migration state and read-only model counts. Apply only the approved schema migration; verify all existing model counts and electricity decision records remain unchanged and both new weather tables contain zero rows. Do not reset/rebuild the database to manufacture that result. If no local ordinary database exists, report that honestly and verify a fresh local migration without implying the historical Windows data was present.
8. Supply full diff, exact commands/results and scoped unanswered review questions/practical exercise after implementation. Do not infer student understanding or generated-code acceptance from tests. Staging, commit, push and draft publication require the repository's separate review/authorization process.

### W1 reproducible verification commands (future, not run)

From `prototype/`, after the existing README's Python 3.12 environment and process-only secret setup, on POSIX:

```sh
.venv/bin/python -m pip check
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations gridforecast --name weather_reports
.venv/bin/python manage.py sqlmigrate gridforecast 0004
.venv/bin/python manage.py migrate --plan
.venv/bin/python manage.py test gridforecast.tests.test_weather gridforecast.tests.test_initial_selection gridforecast.tests.test_eia_import gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py makemigrations --check --dry-run
```

Generate the migration once and inspect it before forward application; ordinary migration follows the read-only preflight in criterion 7. On Windows use `.venv/Scripts/python.exe`. At repository root run `git diff --check`. The future W2/W3 test modules named above do not exist yet. No command listed here is evidence of execution.

### Risks and review boundary

The largest near-term risks are conflating an airport alias with a verified GHCNh identity, losing within-hour reports, treating report registration as approval, and interpreting raw values before the source contract is checked. The two-model boundary avoids those shortcuts while preserving the approved path toward the complete weather leg.

The student can approve or revise **ADR-0029 and the concrete W1 plan**, including the discovery-only existing-test edit. Approval applies to W1 only; W2/W3 require their own exact plans and newly needed ADR approvals. This keeps source-vintage and selection decisions visible rather than deriving them from successful schema tests.

## Drafting verification — November 16, 2026

Documentation checks passed: Proposed status and required ADR sections, globally unique sequential ADRs 0001–0029, eight relative file links, the twelve-path future W1 scope, exact two-file drafting scope, terminal newlines/whitespace and an empty staging index. Tracked and new-file Git whitespace checks emitted no errors; the no-index comparison returned its ordinary added-file difference status. No application test, migration, source import or database verification was performed. The decision and implementation plan await student review.

[Phase 1 roadmap](../../IMPLEMENTATION_PLAN.md#phase-1--first-complete-authentic-slice) · [Phase 0 design](../../PHASE0_DESIGN.md) · [Agent instructions](../../../../AGENTS.md) · [AI activity log](../../../../AI_LOG.md)

## W1 implementation and actual verification — November 16, 2026

The explicit approval above preceded application edits. Implemented the two declared models, exports, generated migration 0004, 24 new synthetic tests, exactly the discovery imports/name/expected-set update in test_authority_spine, and the approved documentation/index paths. Existing electricity behavior, provenance helpers, prior migrations, dependencies, source bytes, settings and URLs are unchanged. The test date validator accepts ASCII digit date parts and reports invalid/out-of-range components, including integer overflow, as validation errors; it does not parse temperature values or infer hourly eligibility.

| Command/check actually executed | Result |
|---|---|
| Existing `.venv/bin/python`, dependency-pin inspection, `-m pip check` | macOS, Python 3.12.16, SQLite 3.54.1; all 32 applicable pins match, no broken requirements. Pip's unwritable-cache warning disabled its cache; no installation/configuration change. |
| Read-only SQLite preflight | Only 0001 was applied; Authority=0 and AuthorityHour=0. No Windows electricity rows/decisions are present in this local database. |
| `manage.py makemigrations gridforecast --name weather_reports` | Generated only 0004 with two CreateModel operations. |
| `manage.py test gridforecast.tests.test_weather --verbosity 2` | **24 passed in 0.071s**, isolated in-memory database migrated through 0004 and destroyed. |
| Exact eight-module W1 test command above, `--verbosity 2` | **177 passed in 16.323s**, OK; includes prior 153 and all 24 weather tests, isolated database migrated from empty and destroyed. |
| `manage.py check` | No issues. |
| `manage.py sqlmigrate gridforecast 0004`, `manage.py migrate --plan` | Inspected two new tables, station ID/source-record uniqueness, protected relationships and station/time index. The plan also showed the existing approved 0002/0003 still pending locally. No data migration. |
| `manage.py migrate --noinput` | Applied pending approved 0002/0003 then new 0004 successfully; did not reapply 0001. No reset, import, selection or data deletion. |
| `manage.py makemigrations --check --dry-run` | No changes detected. |
| Read-only post-migration counts / foreign-key check | All thirteen model counts zero, including the original two and both new weather models; no foreign-key violations. |

Commands ran from prototype/ using a clearly labeled process-only verification key via `DJANGO_SECRET_KEY=...`; no env file/settings were changed and no private key was printed or stored. No application/test code changed after the full-suite pass. Documentation-only status edits do not require a redundant application rerun.

No failed application tests occurred. An initial documentation patch failed because one expected guide line was part of a longer paragraph; the atomic patch changed no files and was reapplied with exact context. No application change or verification result was affected.

No NOAA source acquisition, authentic weather report import, real station mapping, numeric/QC/hourly proxy calculation, analysis metric, model evaluation, HTTP/browser or full-study execution occurred. The ordinary database remains empty; authentic EIA tests ran only in the isolated test database. Historical Windows ordinary-data findings remain historical and separate from this macOS check.

### Student review handoff — not yet attempted

Provide the full unstaged twelve-file review patch with its actual path/hash after scope/links/whitespace and unchanged-input/prior-test audits. Nothing is staged, and no commit/push/PR is authorized. The student has not supplied weather answers, a test rerun, generated-diff acceptance or a practical attempt.

Scoped questions: (1) Why may separate WeatherObservation candidates share the same station/time/report/source identity, while a second candidate for the same SourceRecord is blocked? (2) Which weather checks are enforced by SQLite, and which require `full_clean()`?

Practical task, only after the student attempts the questions: in `test_minute_point_and_equivalent_offset_round_trip_without_hour_ending_shift`, temporarily supply `utc_point - timedelta(hours=1)` as the observation instant. Predict the outcome before running that one test, then explain the failure, restore the original expression and rerun the full eight-module suite. The agent must not edit/run that deliberate exercise or supply its answer before the attempt. This is a scoped W1 review, not proof of full Phase 1 understanding.

Final package checks passed: exact twelve-file scope, 199 relative links across the seven task documents, Python AST/text whitespace, sequential unique ADRs 0001–0029 and an empty index. Prior authority/time test behavior is AST-identical after removing only the approved discovery update. All five committed development data/metadata files are byte-identical to HEAD; the SQLite file and environment remain ignored. The complete unstaged review artifact's actual path/hash and reverse-check result are supplied in the completion handoff rather than a trailing uncommitted audit edit.

### Student review progress — November 16

The student correctly identified that the one-to-one relationship permits one temperature candidate per SourceRecord. Their answer did not independently supply the other half of the identity rationale. Feedback explains that different rows/imports retain duplicate/revised/conflicting evidence rather than silently collapsing it or choosing a report.

The student correctly distinguished SQLite uniqueness/foreign-key relationships from full_clean's required raw-string, station/report identity, ASCII date/valid UTC minute, awareness and persisted-evidence checks. Feedback adds that observed_at_utc must equal the instant built from raw UTC components. This records two scoped attempts and specific feedback, not broader understanding or code/diff acceptance.

Next is the practical task above: request the prediction before execution, followed by the single-test output/explanation, restored original expression and full eight-module rerun. None has yet been supplied or performed by the agent. Only this review appendix and the root log changed; no application test rerun for these documentation acknowledgments. Full generated-diff review remains pending, and the earlier review patch predates these edits. Nothing is staged, committed, pushed or published.

The student subsequently predicted a failure "because of a lack of timezone correction." Record the prediction without confirming its cause; no specific failure location or execution output was supplied. Read-only inspection confirms the student-owned subtract-one-hour expression is now in the fixture. The agent leaves it intact and has not run the exercise. Next request the single-test output and the student's interpretation, then restoration/full-suite evidence. The prior 177-test agent pass does not verify this modified fixture. Only this appendix and the root log changed in response; no new decision or Git publication.

The student then supplied "Ran 1 test in 0.004s" and a traceback showing save_valid → observation.full_clean → ValidationError on observed_at_utc, with "Observation instant must agree with retained UTC fields." This records student execution and rejection before save. No causal explanation accompanied the output. Ask the student to distinguish timezone awareness from changing the instant through timedelta subtraction and relate that to the raw fields. The modified fixture remains intact; the agent has neither executed nor restored it. Corrected explanation, restoration, full-suite pass and generated-diff review remain pending. Only review documentation/log changed; no new tests, decisions, database writes or publication.

The student subsequently explained that subtraction changes the represented instant so it no longer agrees with utc_point. Confirmed that it remains UTC-aware and clarified that the model compares it with the instant reconstructed from retained raw UTC fields. The corrected explanation is now recorded separately from the original prediction. Next request restoration of the original astimezone expression and the full eight-module test result. The agent does not restore or rerun the student's exercise. Restoration/student pass and generated-diff acceptance are still pending; only this appendix and the log changed, with no new application checks or Git publication.

### Restored student suite and generated-diff handoff — November 16

The student supplied "Ran 177 tests in 16.311s" / "OK" in response to the restored eight-module command. Record the student-reported pass separately from the agent's 177-test pass in 16.323s. Read-only inspection confirms the original astimezone expression is restored; exact diff comparison confirms all five code/test/migration files match the original agent-tested review patch. The agent did not restore or rerun the student's exercise.

The scoped practical sequence now includes a pre-run prediction, reported changed-fixture error, corrected explanation, restoration and restored student suite. This completes that requested exercise; it does not establish full Phase 1 comprehension or generated-code acceptance. Reconcile the existing seven documentation paths and refresh the complete twelve-file unstaged patch for generated-diff inspection. No application/test/source change or new agent suite run for these documentation acknowledgments. Full generated-diff review and later staged inspection/publication remain pending; nothing is staged, committed, pushed or published.

### Full generated-diff review and Git authorization — November 16

The student explicitly stated "Review complete, commit and push approved" after receiving the refreshed twelve-file patch. Before acknowledgment edits, reconstructed the complete working diff and verified exact byte equality with that artifact, SHA-256 `3e0e0a4ff9979ec4ea183d92472a3c41bffc39b4c8a0fdfc554a0f3b660c9eb8`. Full generated-diff review and commit/push authority are confirmed. AGENTS.md separately requires student inspection of the staged diff; no such inspection is inferred from the earlier unstaged review.

Update only the existing seven status documents, preserving all tested code/data and approved decision bodies. Proposed commit: `Add weather report candidate schema`, governed by ADR-0029. Prior agent/student 177-test passes (16.323s/16.311s) and migration/check/no-drift results remain separate evidence; no application rerun for these status-only edits. Verify exact twelve-path scope, unchanged code/inputs and documentation checks, stage only the named approved paths, and provide the complete staged patch for inspection. Commit/push authority persists after that inspection; no need to request it again. No PR, ready action, approval, merge or new source work is authorized, and no commit/push outcome is claimed yet.

### Staged inspection confirmed and authorized Git execution — November 16

The student explicitly stated "Staged diff inspected" for the twelve-file patch SHA-256 `8fb923bedebfa9e489256a90c656c15b0e7fa61395478660456b66cb510e81e0`. Reverified exact staged bytes and no unstaged/untracked changes before acknowledgment edits. Required staged inspection is satisfied; commit/push authority remains the preceding explicit approval.

Remote preflight, after a sandbox DNS failure and approved retry, found main at b750157dc0c8d65946f440a7877887d98e2637d4 and no remote weather-plan branch. This matches the local task base; no history alignment or main edit is needed. Update/restage only the seven existing acknowledgment documents, preserve all five reviewed/tested code diffs and source bytes, check the exact scope/whitespace/links and commit `Add weather report candidate schema`. Push the current feature branch normally with upstream tracking; verify clean local/index state and matching local/upstream/remote head. No PR is requested or authorized. Actual commit/push/check outcomes are supplied through Git/completion output rather than a trailing log edit. No application test rerun for these status-only edits; the agent/student 177-test passes remain distinct evidence.
