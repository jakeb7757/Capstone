# Phase 1 - Persisted paired-error analysis plan

**Status:** Approved November 18, 2026. Developer stated "Both documents approved, you are clear to begin", approving ADR-0037 and this concrete plan, including the discovery-only model-count test update and ordinary bounded analysis preparation/reuse. Implementation, the broad application suite (310 tests), six final focused checks and ordinary source-to-analysis preparation/reuse are verified. The final focused checks cover the lookup-guard change made after the broad suite imported its code. Actual results belong in AI_LOG.md. Scoped developer answers and the edited metric exercise are recorded; the agent verified all five metric tests. The developer confirmed complete generated-diff inspection on November 18. Full/staged diff inspection and explicit commit/push authorization are confirmed November 18. Actual Git outcomes follow through history/completion output; no independent developer test run or broader comprehension is inferred.

**Branch/base:** `feat/phase1-paired-error-analysis`, based on local W3 merge `2630cac` (PR #16). Preserve the preceding advice-session AI-log entry. No remote refresh is implied.

**Goal:** Persist traceable hourly demand/archived-forecast errors, exact summary metrics and observed-temperature context for SWPP UTC starts [2025-07-07T00:00Z, 2025-07-14T00:00Z). This is the analysis step before the first Django page.

## Governing decisions and scope

Approved ADRs 0005/0006/0007/0009/0012/0016 establish the required run store, immutable selections, UTC spine, quality disclosure and first-slice metrics. ADRs 0024/0025 implement electricity revision selection/exact MW; ADRs 0035/0036 implement current reviewed weather and exact proxies. [Approved ADR-0037](decisions/pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md) settles the new run representation, samples, analytical issue policy and reuse behavior.

The recorded approval of ADR-0037 and this plan authorizes the named implementation, tests, schema-only migration and ordinary bounded analysis build/reuse after checks. It does not authorize new source/revision approvals, Git commit/push/PR, full-study expansion or code acceptance. Existing approved ADR bodies remain unchanged; append only actual approval metadata if approval occurs.

No new dependency, acquisition, source rewrite, importer/selection refactor, weather rebuild, regression, daily peak calculation, full-year packaging, route, view, template or final review_demo command is in this task.

## Actual planning preflight

Read-only SQLite inspection on November 18 found twenty application tables, 168 expected AuthorityHours, 168 candidates per D/DF family, 336 electricity decisions, 769 weather candidates, 504 weather decisions, one proxy run, 168 authority-weather rows and 504 contributors. Zero foreign-key violations were found; database bytes were unchanged. These are inventory counts, not a fresh current-selection, source-audit or analytical eligibility result.

The database anchor candidates contain D=43926 and DF=46798 at 2025-07-07T00:00Z, both linked to SourceRecord 1. Independent source verification, current selection and the calculation remain implementation acceptance work. Prior W3 tests/audits are historical evidence in AI_LOG.md; no new application test ran during planning.

## Implementation behavior

### Model and evidence

Add only AnalysisRun in `models/analysis.py`, exported through `models/__init__.py`, with generated schema-only migration 0008. Use the exact fields/constraints and immutable manifests in ADR-0037. Validate complete versioned schemas, plain integer types rather than booleans for numbers/IDs, unique chronological scope membership, typed candidate/decision/source references, result consistency and digest agreement. Historical model validation must not require old input choices to remain current.

Keep reusable analytical code in `reliability.py`. Use current_selection/evidence_snapshot and existing models without changing selection authority or calling the initial report's private snapshot function. Read one explicit verified current weather run through current_weather_proxy_run. Resolve at most one selected D, one selected DF and one run-specific AuthorityWeatherHour per expected hour; never join all raw candidates/contributors into a demand result set.

Collect complete electricity evidence and shared provenance before deriving the two sample masks. Enforce ADR-0037's selected-source/key-wide quality-issue rule, distinguish historical reviewed conflicts, and retain reasons for both families. Invalid retained model/provenance relationships stop preparation; ordinary eligibility failures become explicit row exclusions. Missing AuthorityHour rows are preparation failures, not invented database records.

Weather values remain exact numerator/denominator pairs and link to their existing contributor graph. Missing temperature within a valid graph excludes only weather-context membership. Persist both paired and weather-matched summaries, including integer sums, exact metrics, null reasons, non-additive reason counts and the annual/monthly-gates-not-evaluated flag. No numeric eligibility/count result is hard-coded from the expected 168 hours.

### Functions and command

Implement straightforward functions for pure paired-error/metric calculation, current input gathering, explicit build/reuse and current-run lookup. Proposed public service names are `build_reliability_slice` and `current_reliability_run`; ordinary helper naming within this approved behavior is routine implementation.

The thin `analyze_reliability_slice` command prepares only the fixed development scope. Optional `--weather-package-dir PATH` passes the existing complete package override to W3 validation; the default is the committed NOAA package. Do not add arbitrary authority/date/algorithm/quality-override arguments. Return JSON containing run ID, configuration/input/result digests, reused flag and counts/summaries. Domain failures become actionable CommandErrors, with no implicit import, repair, review or weather preparation.

Build inside a service-owned atomic transaction, following W3's existing local execution boundary; reject an enclosing transaction for the public build entry point. Recheck input identity before commit. A new run is complete or absent. Exact reuse verifies the saved manifests/results against the explicitly recalculated result and preserves all IDs/times. Corrupt matching records stop; they do not justify replacement. Changed reviewed identities produce a new run and preserve prior results.

Current-run lookup gathers current identity and verifies retained schemas, references and result digest without calculating metrics, writing or falling back to history. Return explicit not_built/stale/corrupt/prerequisite reasons. A later HTTP task will consume this read path; it must never invoke preparation.

### Exact implementation paths

Paths are relative to `prototype/` except the root log. This approved implementation scope governs the task; actual completion and verification are recorded in the status and AI log.

| Path | Planned change |
|---|---|
| `gridforecast/models/analysis.py` | New AnalysisRun and validation. |
| `gridforecast/models/__init__.py` | Export the one new model. |
| `gridforecast/migrations/0008_analysis_run.py` | New generated schema-only migration. |
| `gridforecast/reliability.py` | New metrics, input/evidence gathering, build/reuse and read functions. |
| `gridforecast/management/commands/analyze_reliability_slice.py` | New thin bounded command. |
| `gridforecast/tests/test_reliability.py` | New model/metric/eligibility/lifecycle/authentic-package tests. |
| `gridforecast/tests/test_authority_spine.py` | Discovery-only import/test-name/expected-set update from 20 to 21 models; preserve every existing behavior test. Explicit narrow exception requested with this plan. |
| `README.md` | Analysis preparation/reuse instructions and implemented limits. |
| `docs/DJANGO_GUIDE.md` | Explain actual run model, metric/service/command trace and common changes; keep future page labeled planned. |
| `docs/PHASE1_RELIABILITY_PLAN.md` | Actual task status and acceptance only. |
| `docs/IMPLEMENTATION_PLAN.md` | Concise current progress/next page boundary. |
| `docs/decisions/pr-phase1-paired-error-analysis/0037-persisted-paired-error-analysis.md` | Actual approval metadata only after approval; preserve approved body. |
| `docs/decisions/pr-phase1-paired-error-analysis/README.md` | Task status. |
| `docs/decisions/README.md` | Cross-PR task status. |
| root `AI_LOG.md` | Actual work, commands/results, developer review and limitations. |

The initial planning change comprised six documentation paths. Implementation now uses the fifteen approved paths above, including the actual README/guide updates; no additional scope is introduced.

## Acceptance and future verification

1. **Model/schema:** database unique/end-order/protected-FK constraints; whole-hour/scope agreement; immutable fields; invalid/dangling/mismatched references; schema/digest/type errors; historical run validation independent of current selections. Inspect migration operations/SQL and ensure no source/data migration.
2. **Arithmetic:** independently hand-calculated positive/negative/canceling errors, exact fractions, large integers without overflow in Python sums, zero-valued metrics, zero actual denominator and empty samples. Synthetic example actuals [100, 200], forecasts [110, 180] yields errors [10, -20], MAE 15 MW, bias -5 MW and WAPE 10 percent. Mixed signed actuals use sum(abs(actual)), not an accidentally canceling denominator.
3. **Eligibility/quality:** no decision; excluded/unresolved; stale equal/different candidate or new issue; unsuccessful chosen import; fresh reviewed conflict choice; source-scoped unchosen issues versus chosen/key-wide issues; no waiver of applicable anomaly/invalid evidence. Preserve all reasons without double-counting unique excluded hours.
4. **Weather/cardinality:** 168 expected hourly entries, arbitrary raw report/candidate multiplicity, one explicit proxy run, 0/1/2/3 usable station contexts through existing graph behavior, missing temperature, rational zero/negative temperature, absent/stale/corrupt graph and cross-authority/scope mismatches. Adding weather gaps changes only the explicitly weather-matched sample.
5. **Lifecycle:** atomic rollback on a late failure; input-change guard; identical reuse with unchanged IDs/times/counts; new run after valid re-review or newly prepared current weather graph; old run preserved; corrupted manifests/results rejected without repair. Verify source/review/proxy tables remain unchanged.
6. **Reads/command:** current lookup never calls metric/build/import/review/weather-build code and performs no writes. Missing/stale/corrupt state is explicit; no history fallback. Command defaults/override/errors/JSON output are tested. Use TransactionTestCase only where the service-owned transaction boundary requires it.
7. **Authentic bounded acceptance:** migrate only after schema/test checks. Build and repeat using the ordinary saved packages/selections. Independently read original EIA extract/locator evidence and verify current selected D/DF anchor, signed error, selected weather reports/weights and exact stored temperature. Recompute the complete eligible sample's aggregate integer statistics independently from saved sources/decisions, not by calling the production metric function. Compare every hourly selection/exclusion and summary; report actual counts. Record before/after identity manifests of all twenty existing tables to prove analytical preparation changed only the new run table and migration bookkeeping.

Planned commands from `prototype/`, using the existing Python 3.12 environment and a nonblank process DJANGO_SECRET_KEY (never display/save the key):

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations gridforecast --name analysis_run
.\.venv\Scripts\python.exe manage.py sqlmigrate gridforecast 0008
.\.venv\Scripts\python.exe manage.py migrate --plan
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test gridforecast.tests.test_reliability gridforecast.tests.test_selection gridforecast.tests.test_weather_proxies gridforecast.tests.test_authority_spine --verbosity 2
.\.venv\Scripts\python.exe manage.py test gridforecast --verbosity 1
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py analyze_reliability_slice
.\.venv\Scripts\python.exe manage.py analyze_reliability_slice
```

These commands are the approved verification checklist; the command, test module and migration are now implemented. Actual executed checks and results are recorded in AI_LOG.md. Run focused checks while developing, then the full application suite once the implementation stabilizes. Record actual commands, failures/corrections and results in AI_LOG.md. Broaden/repeat tests only for new changes or unresolved failures. This task does not verify HTTP output, complete annual/monthly gates, full-year three-authority coverage, a fresh-clone reviewer path or native macOS/Linux operation.

## Risks and alternatives

- Frozen JSON references require explicit service validation and are less relationally protected than extra link tables. ADR-0037 limits this choice to the bounded milestone; evaluate full-study scale separately.
- Quality flags and missing weather can change samples. Separate membership/reasons/denominators and tests make those changes reviewable; no interpolation, automatic waiver or threshold relaxation is proposed.
- Current W3 validation reads the saved weather package and verifies its graph. Keep that existing contract; do not add an unrequested cache/refactor to optimize the first week.
- Archived revisions/observed proxies limit interpretation. Persist retrospective caveats and the coverage-not-evaluated status beside results.
- A combined analysis-plus-page change would provide a browser sooner but enlarge the review. This task keeps one model/service/command review unit; the immediately following page task consumes the prepared results.

## Developer review and next boundary

After implementation, present the actual model/service/source trace and a short interactive exercise about metric sign, sample membership and a practical calculation/debugging change. Let the developer attempt it before explaining. Record actual participation and reruns; do not infer understanding or acceptance from an unanswered exercise.

Then allow full/staged diff inspection and obtain any required Git authorization separately. The next implementation scope is a small selector/view/template with HTTP tests and a manual source-to-browser trace under Approved ADRs 0012/0016. Persisted analysis alone does not complete Phase 1.
