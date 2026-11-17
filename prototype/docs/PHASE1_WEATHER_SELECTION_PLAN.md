# Phase 1 W3 - Weather selection and hourly proxy plan

**Status:** Approved November 17, 2026. Developer stated "All docs are approved, get started on increment A," approving both decisions, this concrete plan and its scoped discovery-test updates. Increment A implementation and agent verification are complete; its schema migration is applied and the inspected ordinary report has been explicitly authorized and applied, creating 504 weather decisions; exact replay created none. Scoped developer explanation, practical restoration and student passing rerun are recorded in AI_LOG.md. The developer confirmed "Diff and weather review report inspected"; exact artifact equality is verified. The exact report digest, reviewer Jake Burleson and review reason are recorded in AI_LOG.md. Increment B's A-verification/developer-review gate is satisfied; increment B is next under Approved ADR-0036, while staged inspection and Git publication remain separate actions. Actual commands/results and report identity are in AI_LOG.md.

**Branch/base:** `feat/phase1-weather-selection-proxies`, renamed at the developer's request; base `d2fa146`, the local main merge of W2 PR #15. Preserve the preceding status session's AI-log entry. No remote refresh is implied.

**Increment B execution (November 17):** A is committed/pushed as `9bd3791`. The developer explicitly requested "Go ahead and begin increment b". B's six models, migration 0007, atomic build/reuse/current-run service, command and tests are implemented and agent-verified. Ordinary migration/build/reuse succeeded: one run, 504 station slots, 168 valid authority-hour proxies and 504 contributor links; every hour/contributor independently matches the saved sources. Existing source/review/electricity rows are unchanged. B's correct units answer, coached practical restoration and student passing rerun are recorded in AI_LOG.md; full B generated-diff inspection is now confirmed against the exact artifact. Full/staged B diff inspection and explicit atomic commit/push authorization are confirmed; actual publication outcomes are supplied by Git history and completion output. The exact fifteen-path B scope below governs; A's reviewed implementation is preserved. Actual commands/results and data identities belong in AI_LOG.md.

**Goal:** Complete the weather leg of the authentic SWPP slice, UTC interval starts [2025-07-07T00:00Z, 2025-07-14T00:00Z): reviewed report evidence -> 504 explicit station-hour slots -> 168 authority-hour proxy slots, with actual contributors, quality exclusions and reproducible persistence.

## Decisions and execution boundaries

- Existing Approved ADRs 0005/0007/0008/0009/0016/0029 and 0031-0034 govern schema families, UTC point handling, quality/ranking/minimums, evidence and imported candidates.
- Approved [ADR-0035](decisions/pr-phase1-weather-selection/0035-reviewed-weather-selection.md) owns the new weather review representation/workflow.
- Approved [ADR-0036](decisions/pr-phase1-weather-selection/0036-hourly-weather-proxy-lineage.md) owns mapping/derived persistence, freshness and exact composite arithmetic.
- Decision and increment A approval are recorded above. Complete A verification and developer review before beginning B; approval of B's plan does not waive this execution boundary.
- Ordinary review application is a separate evidence approval: export a real report, present its exact path/digest and summary, then obtain explicit inspection/authorization with reviewer and reason. Neither this plan nor a passing test suite supplies that authorization.
- No new acquisition, dependency, electricity refactor, source rewrite, conflict override, full-year expansion, AnalysisRun, forecast-error calculation, HTTP page or regression is in this task.

## Preflight evidence

Read-only inspection found 769 ordinary WeatherObservation candidates, three stations, four ImportRuns, 937 SourceRecords, 168 AuthorityHours and the existing 336 electricity decisions. The ordinary database remained byte-identical during inspection. Exact commands, database hash and baseline test results belong in [AI_LOG.md](../../AI_LOG.md).

An independent standard-library package probe verified the three compressed/decoded PSV hashes against their record manifests and applied existing ADR-0008 quality/ranking rules. It found 205/187/208 usable reports for KOKC/KICT/KOMA and 168 represented usable hours for each station, with no repeated/conflicting logical identities. Rejections were 168 FM12 reports plus KOMA's FM15 report at 2025-07-11T05:52Z with QC 7. These are read-only source diagnostics, not persisted W3 output, developer revision approval or annual/monthly coverage certification.

The anchor hour's independently inspected points are KOKC 27.8 C at 00:52Z (parent record 7026), KICT 22.8 C at 00:53Z (6869) and KOMA 27.8 C at 00:52Z (6616), all on July 7. The proposed equal-weight result is 784/30 C. Verify this anew through the implemented database path; do not substitute this probe for that acceptance check.

## Increment A - Review weather quality and station-hour choices

### Behavior and evidence contract

Implement `weather_selection.py` with explicit functions for quality diagnostics, complete station-hour evidence, ranked proposal, decision append/current selection, bounded report export and digest-bound apply. Keep ordinary reads side-effect free. The thin `review_weather_selection` command exposes mutually exclusive `--export PATH` / `--apply PATH`, with `--reviewed-sha256`, `--reviewer` and `--reason` required only for apply. Use the existing local export/apply pattern without changing its electricity implementation.

The versioned report is `gridforecast-weather-review-v1`, exactly the fixed three stations and 504 ordered UTC station-hour entries. It includes the verified package/mapping identities and all currently retained in-window candidates across imports, including extra/failed/pending evidence. Do not restrict evidence gathering to the original three run IDs and hide later candidates. Validate the saved package and its corresponding succeeded database import records without invoking the writing importer. Missing required station/import/spine or malformed provenance blocks application. File parsing rejects duplicate JSON keys, non-finite values, wrong keys/types/scope and unexpected report versions.

Each entry contains station/hour, complete candidate IDs and candidate field values, SourceRecord raw payload/locator fingerprints, relevant ImportRun identity/configuration/status, parent/mapping hashes, per-candidate diagnostics, logical-identity groups/conflicts, proposed outcome/candidate and prior decision identity/history count. Canonical evidence uses the existing `configuration_identity` helper; reviewed file SHA-256 covers the exact file bytes. Include raw retained codes verbatim, not stripped/coerced aliases. Export contains no invocation timestamp and refuses conflicting overwrite; identical export reuse is unchanged. Raw candidate registration/full_clean and import-membership validation remain required rather than trusting a digest alone.

Diagnostics retain all applicable reasons: missing/invalid/unsupported-precision/storage-overflow numeric categories from the existing helper; unsupported report type; rejected QC; excluded measurement code; physical range failure. Numeric storage overflow and ADR-0008 physical range failure are distinct. Accept only FM15/FM16, QC empty/1/5, temperature tenths within [-900, 600], and measurement codes outside 1/5/6/7/8/E. Zero is numeric; unknown QC/report codes are rejected. Blank QC is visibly unflagged.

Detect raw logical-identity conflicts before quality filtering. Equal raw temperature/measurement/QC triples may have multiple retained candidates; retain all and select a deterministic equivalent representative. Conflicts or unsupported provenance/import status block the whole apply batch without decisions. For usable reports use the greatest tuple of observation UTC point, FM16 preference, source code and parent-record integer. Finish otherwise tied candidates using parent hash, configuration digest, locator and finally ID only for evidence-equivalent copies. Parent ordinals come from validated original locators, never lexical string sorting or extract numbering. No fallback treats a newer import as a reviewed revision.

When evidence is conflict-free, each slot proposes either selected or excluded (no reports / no quality-eligible reports). An excluded decision has no candidate and retains the reasons. The ledger also supports an explicitly requested unresolved event through its service for honest history, but the bounded apply command offers no arbitrary candidate override or conflict-resolution interface. Unresolved events cannot enter proxy derivation.

Apply rechecks exact report schema/bytes, current evidence, proposed choices and exported prior history inside a single transaction. Append all 504 events or none; source candidates, quality codes and electricity rows remain untouched. Exact full replay must match all previously applied report digests, reviewer/reason, snapshots and latest decisions and preserve IDs/timestamps/counts. Partial/mixed replay or changed evidence stops. Re-export/re-review is required for later evidence; never overwrite an old event. Ordinary current-selection checks use the latest sequence, full evidence equality and succeeded imports; new equal evidence is stale too.

### New model

`WeatherSelectionDecision` in `models/weather_review.py`: protected station FK; aware exactly-hour UTC interval_start_utc; positive sequence; selected/excluded/unresolved outcome; protected nullable WeatherObservation FK; versioned reviewed_evidence JSON and its SHA-256; review_report_sha256 (blank only for an individually requested service event); nonblank reviewer/reason; aware decided_at. Unique station/hour/sequence; database checks for positive sequence, allowed outcome and candidate pointer shape. Model validation checks candidate station/time, evidence membership, digest agreement and immutable fields. Service validation enforces complete/current evidence, QC/ranking and import status. No save override, signals or implicit data migration.

### Exact increment A paths

Paths are under `prototype/` except the root log. New files are marked **new**.

| Path | Change |
|---|---|
| `gridforecast/models/weather_review.py` | **New:** review event model and explicit validation. |
| `gridforecast/models/__init__.py` | Export the one new model. |
| `gridforecast/migrations/0006_weather_selection.py` | **New:** generated schema-only review migration. |
| `gridforecast/weather_selection.py` | **New:** quality/evidence/ranking/review/export/apply functions. |
| `gridforecast/management/commands/review_weather_selection.py` | **New:** thin local review command. |
| `gridforecast/tests/test_weather_selection.py` | **New:** model, policy, review lifecycle and authentic-package tests. |
| `gridforecast/tests/test_authority_spine.py` | Discovery-only imports/name/expected-set update from 13 to 14; preserve existing behavior tests. Explicit narrow exception requested with this plan. |
| `README.md` | Review command instructions and actual implemented limits. |
| `docs/DJANGO_GUIDE.md` | Explain actual review model, quality/ranking and command trace. |
| `docs/PHASE1_WEATHER_SELECTION_PLAN.md` | Actual increment/review status only. |
| `docs/IMPLEMENTATION_PLAN.md` | Actual W3 progress only. |
| `docs/decisions/pr-phase1-weather-selection/0035-reviewed-weather-selection.md` | Decision status/actual approval metadata only; preserve approved body. |
| `docs/decisions/pr-phase1-weather-selection/README.md` | Task status. |
| `docs/decisions/README.md` | Cross-PR status. |
| root `AI_LOG.md` | Actual work, tests, source findings and developer participation. |

### Increment A acceptance and future verification

1. Test database constraints/protection; raw identity and exact-hour validation; complete immutable snapshots; invalid evidence digests; selected/excluded/unresolved pointer shapes.
2. Test all numeric/QC/report/measurement/range boundaries, multiple rejection reasons, blank QC, zero, missing slots, actual minute points, next-hour boundaries, FM16/lexical/numeric-row ties, duplicate evidence and conflicts before filtering.
3. Test current/missing/excluded/unresolved/stale decisions, new equal candidates, relevant failed/pending imports, foreign candidates, altered source evidence, source membership and no multiplied hour results.
4. Test deterministic export/no database writes, invalid/tampered/foreign report, changed prior history, rollback on a later slot failure, exact replay, partial replay refusal and unchanged electricity history. Use explicit synthetic reviewer metadata only in tests.
5. Future commands from prototype/: `.venv/Scripts/python.exe manage.py test gridforecast.tests.test_weather_selection --verbosity 2`; then `manage.py test gridforecast.tests --verbosity 1`; `manage.py check`; `manage.py sqlmigrate gridforecast 0006`; `manage.py migrate --plan`; after inspection, `manage.py migrate --noinput`; `manage.py makemigrations --check --dry-run`. POSIX uses `.venv/bin/python`. Set DJANGO_SECRET_KEY in the child process; do not write an env file or commit a key.
6. Before ordinary migration, record existing database/migration state, counts and electricity evidence; verify only the intended schema changes and unchanged existing rows after it. Export the ordinary review file to a native temporary location, record hash and diagnostic counts, and hand off for actual developer inspection. Stop before ordinary apply until that exact report is authorized. Exercise restored tests and full-diff review before B; record participation without inferring general comprehension.

## Increment B - Version mappings and persist hourly proxies

### Model and derivation contract

Implement six models in `models/weather_proxies.py`. Foreign keys use PROTECT. Persisted configuration/evidence and derived rows are immutable through explicit validation, consistent with existing models. Local serialized transactions remain the concurrency assumption.

| Model | Key fields, constraints and purpose |
|---|---|
| WeatherProxyDefinition | Authority FK, version string, aware exactly-hour start/end, primary_count=3, minimum_stations=2, configuration JSON/digest (unique). Config records fixed mapping and quality/ranking/numeric/derivation versions. End > start, positive counts, minimum <= primary count. Cross-row membership completeness is a service check. |
| WeatherProxyMembership | Definition/station/original HOMR artifact FKs; ICAO, ordinal, fixed_weight_units=1, exact mapping evidence JSON. Unique definition/station, definition/ICAO and definition/ordinal; positive ordinal/weight, fixed equal-weight contract validated. Include the package manifest's selected NCDC identity and original/stored HOMR hashes. Verify the saved complete HOMR response's explicit ICAO/GHCNh mapping; do not infer geography. |
| WeatherProxyRun | Definition FK, input_evidence JSON/digest, algorithm version, aware created_at, summary JSON. Unique definition/input digest; includes scope and all current decision identities/evidence. A committed row represents a completed atomic graph, verified by the service. |
| StationHour | Run/station/AuthorityHour/review-decision FKs; nullable candidate FK, selected/excluded outcome and exclusion reasons JSON. Unique run/station/hour. Require matching definition membership, current reviewed station/hour and pointer/outcome; retain explicit missing slots. Candidate gives exact value and observation instant. |
| AuthorityWeatherHour | Run/AuthorityHour FKs; contributor_count, nullable temperature_numerator/temperature_denominator, exclusion reason. Unique run/hour. Positive denominator for valid proxy; paired NULL below minimum. Service verifies numerator=sum(tenths), denominator=10*count, count/definition/authority/scope agreement and exclusion reason. |
| WeatherContributor | AuthorityWeatherHour/StationHour FKs; nullable effective_weight_numerator/denominator. Unique result/station-hour. Service enforces distinct stations, same run/hour, chosen candidate and 1/count for valid proxies; paired NULL weights when below minimum. Keep available constituent lineage even when proxy is missing. |

`weather_proxies.py` supplies `build_weather_proxies()` and `current_weather_proxy_run()`. The thin `build_weather_proxies` command defaults to the committed development package and accepts an explicit package directory plus the same strict validation. It does not import or approve records. The builder verifies package/database correspondence, exact three mapped stations, succeeded imports, full 168-hour existing electricity spine and current reviewed decisions for every station/hour. Missing/stale/unresolved review or conflicting evidence stops; reviewed exclusions are legitimate missing station values.

Inside one transaction, compare/register the immutable mapping definition/memberships, compute the full input snapshot, verify any identical completed graph, or persist a new complete run with exactly 504 StationHours and 168 AuthorityWeatherHours. No pending run, partial graph, repair, implicit retry or destruction. A failed transaction preserves all prior source/electricity/review data. Reject an enclosing transaction so reported success corresponds to this command's commit. Derivation creates no new electricity spine.

For each hour, use selected points from only the three primaries. Two or three usable stations produce exact numerator=sum(tenths), denominator=10*n and weights 1/n. Fewer than two produce NULL temperature and `insufficient_primaries`; available contributors remain traceable with NULL effective weights. Report selected/rejected/raw counts, expected/usable/missing station and authority slots, renormalized hours, gaps and QC reasons separately. Weekly diagnostics carry `annual_monthly_gates_not_evaluated`; do not relabel week completeness as a passed annual/monthly gate.

Reuse independently rederives and compares every definition/member/run field, station slot, result, contributor and summary, including exact membership/counts. Stale-input lookup rechecks the latest review/evidence/configuration and graph integrity and returns an explicit reason rather than an old usable-looking run. Historical snapshots remain intact; no current flag or global latest-created fallback. Queries restrict to that explicit run, returning at most one authority-hour row. Retain each selected observation time for later constituent-level availability checks.

### Exact increment B paths

| Path under prototype/ unless root stated | Change |
|---|---|
| `gridforecast/models/weather_proxies.py` | **New:** six mapping/derived models and validation. |
| `gridforecast/models/__init__.py` | Export six additional models. |
| `gridforecast/migrations/0007_weather_proxies.py` | **New:** generated schema-only six-model migration. |
| `gridforecast/weather_proxies.py` | **New:** mapping registration, exact build/reuse and freshness lookup. Reuse A functions without modifying A's reviewed contract. |
| `gridforecast/management/commands/build_weather_proxies.py` | **New:** thin atomic build command and summaries. |
| `gridforecast/tests/test_weather_proxies.py` | **New:** schema/units/contributor/lifecycle and authentic trace tests. |
| `gridforecast/tests/test_authority_spine.py` | Discovery-only 14-to-20 model imports/name/set change. Preserve prior behavior assertions. |
| `README.md` | Actual build/reuse/inspection instructions and caveats. |
| `docs/DJANGO_GUIDE.md` | Source -> review -> station hour -> proxy/contributors ORM trace and modification example. |
| `docs/PHASE1_WEATHER_SELECTION_PLAN.md` | Actual progress/review boundary. |
| `docs/IMPLEMENTATION_PLAN.md` | Actual completion and remaining analysis/page work. |
| `docs/decisions/pr-phase1-weather-selection/0036-hourly-weather-proxy-lineage.md` | Status/actual approval metadata only; preserve approved body. |
| `docs/decisions/pr-phase1-weather-selection/README.md` | Task status. |
| `docs/decisions/README.md` | Cross-PR status. |
| root `AI_LOG.md` | Actual verification and developer participation. |

### Increment B acceptance and future verification

1. Test database uniqueness, protected references, model validation and immutable history for all six models; invalid scope/authority, mismatched station/decision/hour, missing mapping evidence and corrupt configuration.
2. Test exact zero/negative temperatures; 0/1/2/3 usable stations; 1/2 versus 1/3 weights; rational thirds; no interpolation/backup substitution; insufficient primaries with retained lineage; observation times preserved across UTC/DST boundaries.
3. Test stale/missing/unresolved review, changed mapping/decision identities, equal new evidence, failed/pending imports, exact no-op reuse, missing/extra/corrupt derived rows, wrong summaries, atomic failure and no repair. Existing electricity/source/review rows must be unchanged.
4. Test expected 504/168 cardinality including missing slots and no multiplied authority-hour join. Reject incomplete spine rather than synthesize it. Verify current-run lookup cannot return stale historical context.
5. Future commands: `manage.py test gridforecast.tests.test_weather_proxies gridforecast.tests.test_weather_selection --verbosity 2`; full suite `manage.py test gridforecast.tests --verbosity 1`; check/sqlmigrate/migration-plan/forward-migration/no-drift as in A, using 0007. Record counts and protected prior data before/after ordinary migration. Neither a synthetic fixture nor a same-machine test establishes full-study/cross-platform delivery.
6. After A's real review/application and B's checks, run `manage.py build_weather_proxies` and repeat it. Verify unchanged run/row IDs/timestamps/summary on reuse. Independently inspect the real anchor's three SourceRecords, original parent rows, raw temperatures/QC, latest decisions, station slots, contributor times/weights and exact result 784/30 C. Verify the other 167 hours and exclusions against an independent source-package reduction, rather than asserting only total counts. Ordinary result counts are measured, not promised by this plan.
7. Update the practical guide and conduct a scoped developer explanation/record trace plus a developer-performed modification/debugging exercise, allowing an attempt before explanations. Record actual responses/reruns. Full generated-diff and staged inspection precede any separately authorized commit; no push/PR/merge authority is implied.

## Risks and significant alternatives

The principal risks are treating imported candidates as approved revisions; filtering away conflicting evidence; silently reversing tie direction; scaling Celsius twice; rounding thirds; staling reviews only for unequal values; joining several runs or reports into one demand hour; and claiming annual gates from a development week. The tests above directly exercise those failures.

Seven total models are proposed because the approved first tier requires reviewed history, versioned membership, station-hour selection, authority-hour results and individual protected contributors. A single mutable hour value or a JSON-only aggregate is smaller but weakens those relationships. A separate issue model and general resolution UI would add lifecycle/code beyond the bounded need; immutable review diagnostics suffice. Exact rational storage avoids choosing a lossy decimal precision. Atomic completed proxy runs avoid another pending/retry framework for a small local calculation.

If a real logical-identity conflict, unsupported provenance profile or uncovered substantive choice appears, stop with attributable evidence and return for review. Preserve failed coverage and source history. B implementation/agent verification, ordinary source-to-proxy execution and the scoped developer practical are complete; full B generated-diff inspection is confirmed; full/staged B inspection and explicit atomic publication authorization are confirmed; actual outcomes are supplied by Git history/completion output. Phase 1 still needs persisted paired-error analysis/AnalysisRun and Django delivery.
