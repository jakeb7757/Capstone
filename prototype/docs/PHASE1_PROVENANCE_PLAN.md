# Phase 1 Task B — Source provenance and import identities

**Status:** Approved for implementation on November 13, 2026: the developer explicitly stated "ADRs and plan approved," accepting ADRs 0022/0023 and this concrete scope. Generated code acceptance, student comprehension, staging/commit/push and PR publication remain separate. The original proposal below is retained as the execution contract, subject to the explicit scope exception recorded next.

**Scope exception approved:** The developer selected "Approve discovery-test update" on November 13. Update only the model imports, discovery-test name and expected-model set in `gridforecast/tests/test_authority_spine.py` from two to six models. Its authority/hour behavior tests remain unchanged. This supersedes this plan's original instruction to leave that test file wholly untouched; no new architectural decision is required.

**Prepared:** November 13, 2026, on `feat/phase1-task-b-provenance`, from local main `0ac84e2`, the merged Task A PR [#9](https://github.com/WTAMU-CIDM6395/CIDM6395-Fall2026-Jake-Burleson/pull/9). The working tree/index were initially clean. No remote refresh or Task B publication was performed.

## Objective and acceptance boundary

Implement the smallest provenance foundation needed before demand/archived-forecast observations: persist exact content identity, every recorded retrieval, logical parser/configuration identity and retained source-record evidence. Identical content plus transformation must not acquire a new record identity solely because a URL or invocation time changes.

This is a schema/identity task using synthetic fixtures. It does not import electricity/weather, create observations, select revisions, compute metrics or render a page. Task C still needs its own observation-number storage and revision-selection ADRs. The complete authentic SWPP slice remains **[2025-07-07T00:00Z, 2025-07-14T00:00Z)**, with 168 expected intervals; Task B cannot demonstrate that slice or the final full-study workflow.

## Governing decisions and explicit approvals needed

Approved Phase 0 ADRs 0001/0002/0003/0005/0006/0014/0016/0017/0018/0020 govern the framework, database, source strategy, lineage, revision policy, security, small slice and review process; see the [Task B decision index](decisions/pr-phase1-task-b-provenance/README.md) for links. Preserve their accepted text.

Two uncovered decisions require explicit approval before code:

1. **ADR-0022:** separate content from retrieval evidence. This adds a fourth model, SourceRetrieval, to the three broad provenance groups originally listed for B. One content hash can then retain multiple source URLs/retrieval times without duplicating logical imports.
2. **ADR-0023:** define logical import/record identities and a reproducible parser/configuration digest. Persist full configuration; require all behavior-changing inputs, including consumed sidecar hashes. Retrieval/execution times do not define scientific identity.

Approval of this concrete plan and both ADRs authorizes only the implementation/files/checks below. New substantive choices discovered during implementation must return for approval. No new dependency, data source, service or change to the accepted authority/hour schema is proposed.

## Concrete model and identity proposal

Use the existing model package, app-default BigAutoField identities, Django's built-in validation and SQLite. All foreign keys below use PROTECT. No seed records or source retrieval occurs in migrations.

| Model | Exact proposed fields | Database identity/constraints |
|---|---|---|
| SourceArtifact | `sha256`: CharField(64), unique; `byte_size`: PositiveBigIntegerField; `storage_path`: TextField(blank=True), default empty string | One row per exact stored-file hash; nonnegative byte size |
| SourceRetrieval | `artifact`: FK SourceArtifact; `source_url`: URLField(2048); `retrieved_at`: DateTimeField; `product`: CharField(120); `timestamp_convention`: TextField; `evidence`: JSONField(default=dict, blank=True) | Unique artifact + source_url + retrieved_at |
| ImportRun | `artifact`: FK SourceArtifact; `parser_name`: CharField(120); `parser_version`: CharField(64); `configuration`: JSONField(default=dict, blank=True); `configuration_sha256`: CharField(64); `status`: CharField(12), choices pending/succeeded/failed, default pending; `started_at`: DateTimeField; `finished_at`: nullable/blank DateTimeField; `record_count`: PositiveBigIntegerField(default=0); `validation_summary`: JSONField(default=dict, blank=True) | Unique artifact + parser_name + parser_version + configuration_sha256; database check for declared status values and nonnegative record count |
| SourceRecord | `import_run`: FK ImportRun; `locator`: CharField(512); `raw_payload`: JSONField; `original_locator`: JSONField(default=dict, blank=True) | Unique import_run + locator |

SourceArtifact describes bytes; retrieval product/time semantics live in SourceRetrieval. ImportRun links directly to content, so retrieval metadata cannot multiply import identities. SourceRecord reaches content through its run; it has no redundant artifact FK or authority/hour FK. Every retrieval remains reachable through the artifact. No retrieval is automatically designated a preferred vintage.

Model validation must:

- Require lowercase 64-character hexadecimal hashes; validate SHA/configuration agreement using the one identity helper, without automatically replacing a supplied mismatched digest.
- Require aware acquisition/execution times. A pending run has no finish time; terminal status requires a finish time no earlier than start. These cross-field/time checks are application validation, not a claimed SQL lifecycle state machine.
- Require nonempty parser identifiers, product, timestamp convention and locator; reject surrounding whitespace in identifiers/locator instead of silently changing identity.
- Validate storage paths lexically as specified in ADR-0022. No filesystem access, file existence or source hash verification is performed by model construction/validation.
- Require configuration/evidence/validation-summary/original-locator top-level objects; raw payload is an object or array whose nested leaf values are strings/null. Apply the same string/null rule to original-locator evidence. Preserve the distinction between an empty string, null, a missing field and a literal source value `"0"`.
- Reject edits to persisted artifact hash/size, complete retrieval evidence, ImportRun identity fields, and SourceRecord evidence. Storage-path relocation and run bookkeeping remain mutable. Supported future reuse must compare retained evidence and refuse inconsistent metadata.

Call full_clean explicitly in future ingestion before persistence. Keep the existing Task A convention: no save overrides, generic model superclass, triggers or custom managers. The database enforces unique keys, declared numeric/status constraints and relationships; arbitrary SQL/direct writes can bypass application validation/immutability/hash agreement. Test and explain this honestly. Neither this schema nor a hash proves an authentic source, correct observations or historical release timing.

The standard-library helper in `gridforecast/ingestion/identity.py` implements ADR-0023's strict recursive configuration validation, canonical JSON and domain-prefixed SHA-256. It returns the canonical representation/digest for explicit use; it downloads nothing and is not an ingestion runner. Use clear functions rather than a plugin/adapter registry.

### Source/execution details intentionally outside this task

The later approved parser/packaging plans must specify real CSV/report/cell locator formats, row-counting rules, original byte/serial preservation, parent/extract manifests, all consumed configuration inputs and source-specific normalization. Do not fabricate the source-to-screen anchor's locator or paired forecast/weather values.

ImportRun is a logical identity with status/count bookkeeping, not an immutable invocation-attempt ledger. No retry/resume controller, automatic partial-state repair or incomplete-run reuse is implemented or certified. Before implementing an executor, specify its transaction/failure/recovery behavior in that task's plan and draft any additional substantive ADR it needs. Do not invent a parser version merely to evade a failed-run identity.

## Approved drafting scope and proposed implementation files

The current **documentation-only package** is exactly seven paths:

| Path from repository root | Current drafting purpose |
|---|---|
| prototype/docs/decisions/pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md | Proposed content/retrieval decision |
| prototype/docs/decisions/pr-phase1-task-b-provenance/0023-import-transformation-identity.md | Proposed transformation/record identity decision |
| prototype/docs/decisions/pr-phase1-task-b-provenance/README.md | Decision review boundary; no invented PR URL |
| prototype/docs/decisions/README.md | Index the two new Proposed records |
| prototype/docs/PHASE1_PROVENANCE_PLAN.md | This concrete field/file/test proposal and actual review status |
| prototype/docs/IMPLEMENTATION_PLAN.md | Reconcile current Task A merge status and identify Task B's next gate |
| AI_LOG.md | Contemporaneous request, authorization, evidence, changes and checks |

**Only after explicit approval**, implementation proposes the following additional paths and updates to the named drafting documents for actual approval/execution evidence:

| Path under prototype/ unless stated | Intended change |
|---|---|
| gridforecast/models/provenance.py | Four concrete models, named constraints, readable string representations and specified validation |
| gridforecast/models/__init__.py | Export all four new models alongside Authority/AuthorityHour |
| gridforecast/ingestion/__init__.py | Normal package, no import-time behavior |
| gridforecast/ingestion/identity.py | Pure configuration identity helper under ADR-0023 |
| gridforecast/migrations/0002_source_provenance.py | Generate/review schema-only migration depending on 0001_initial; four CreateModel operations and declared constraints, no data operations |
| gridforecast/tests/test_provenance.py | Synthetic ORM/evidence/key/protection/validation-boundary tests |
| gridforecast/tests/test_import_identity.py | Deterministic helper and import-key contract tests |
| README.md | Actual schema/commands/test status, identity example and limitations |
| docs/DJANGO_GUIDE.md | Actual fields, relationship/query trace, constraints versus validation and migration explanation |

Updating the seven drafting documents during implementation is limited to approval/implementation/test/review evidence and current status; do not rewrite approved decision history. No other files are in scope without reporting why first. Settings, URLs, pins, Task A models/migration/tests, proposal, feedback, portfolio and data remain untouched. Generated DB/venv/caches remain ignored. If Django generates a different migration filename, report it before expanding the path list.

## Acceptance criteria and meaningful checks

1. Django discovers four additional models; check passes. Inspect migration operations/SQLite SQL, apply forward, and verify no drift or seeded source records. Existing authority/hour behavior stays covered by its 15-test suite.
2. One synthetic byte sequence/hash supports two URLs/retrieval times and one logical import. Re-presenting the saved retrieval/import/locator identity cannot create duplicates at the database boundary. A new byte sequence/hash, parser version or material configuration yields a distinct logical identity; each retrieval remains visible through ORM queries.
3. Freeze a canonical JSON/digest test vector independently of the function under test. Reordered nested object keys agree; array order, integer versus string and material values differ. Reject floats (including NaN/infinity), unsupported types and non-string keys rather than silently coercing them. Recompute and compare a supplied digest with the persisted configuration.
4. Database tests distinguish same locator in one run (duplicate rejected) from the same locator under a different transformation (allowed). Source payload strings, missing/null/empty distinctions, original labels and locator evidence round-trip without normalized-number conversion. These are synthetic source-like examples, not official observations.
5. Protect the source → run → record and source → retrieval chains from ORM deletion. Validate negative sizes/counts, undeclared statuses, naive/inconsistent timestamps, unsafe lexical paths, malformed hashes/configuration, whitespace identifiers and altered persisted evidence at the appropriate boundary.
6. Explicitly demonstrate that a direct ORM update can bypass model validation while database uniqueness still holds. Do not call that test proof of universal immutability or a complete import pipeline. Demonstration uses only the isolated test database.
7. Ordinary migrated tables remain empty unless preexisting user data is present; inspect counts without modifying/deleting it. Document exact checks/results and platform. No human review/comprehension or fresh-clone/full-study claim without actual evidence.

### Reproducible verification commands — planned, not run

From prototype/, use the existing Python 3.12 environment and README's process-only DJANGO_SECRET_KEY setup. Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations gridforecast --name source_provenance
.\.venv\Scripts\python.exe manage.py sqlmigrate gridforecast 0002
.\.venv\Scripts\python.exe manage.py migrate --plan
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
git diff --check
```

POSIX uses `.venv/bin/python` for the identical arguments. Review installed versions against requirements without changing approved pins. If prerequisites/tests fail, stop and report; do not silently substitute dependencies or relax criteria. No rollback/deletion of a populated working DB is part of verification. No runserver/HTTP check is needed for unchanged URLs/settings; the authentic slice later requires a database-backed response check.

## Risks and rejected alternatives

- **A fourth model adds scope:** separate retrieval evidence avoids lost attribution and duplicated scientific identities; approve it explicitly rather than implementing it under Task A's three-name outline.
- **A logical run can be mistaken for attempt history:** status fields alone do not implement retries or recovery. Resolve those behaviors when implementing ingestion, before claiming repeat-import robustness.
- **Configuration identity can omit a real input:** the helper guarantees serialization only; parser review must verify bounds, conventions and consumed sidecar hashes are included. Fractional parameters require documented strings.
- **Evidence JSON is not the original file:** retained artifacts/manifests remain necessary, and copied filenames/JSON do not prove byte fidelity or exact parent reconstruction.
- **Validation is bypassable:** PROTECT and unique/check constraints cover the stated database rules; supported import paths must validate evidence explicitly. No trigger-based or adversarial tamper-proof guarantee is proposed.
- **Provenance can look like scientific completion:** source quality, current-archive revisions, unverified issue times and weather proxy limits remain unresolved. No source import or analytical result exists in this task.

Rejected alternatives are documented separately in ADRs 0022/0023: URL-only/hash-with-one-URL identity, duplicate-content artifacts, mutable retrieval-history JSON, wall-clock/run-based scientific identity, hash-only configuration, arbitrary serialization and speculative attempt/adapter registries. Also reject adding observation/selection/weather/analytics tables to Task B or changing dependency pins to make planning easier.

## Student review and Git boundary

After implementation, explain the actual relationships and one ORM source-record-to-retrieval query in DJANGO_GUIDE.md. Have the student rerun checks and attempt a small identity/constraint debugging exercise before supplying its answer. The full Phase 1 quiz and authentic source-to-browser trace remain required once the phase is implemented. No quiz attempt or code acceptance is recorded now.

Show status, relevant full diffs, actual test results and named proposed commit contents before staging. Student inspection of `git diff --staged` and explicit commit authorization remain necessary. Possible implementation subject: `Add source provenance identities`. Push and a draft PR titled **Phase 1 Task B: Add source provenance identities** need separate explicit direction. No merge, approval or ready action on the student's behalf.

## Execution results — November 13, 2026

Implemented the approved models, identity helper, migration, two new test modules and named documentation. The only scope exception is the explicitly approved discovery-test update. `raw_payload` permits empty JSON containers (`blank=True`); clean() still requires an object/array and string/null leaves. No new substantive decision, dependency, source acquisition, observation or service was added. The actual Django guide describes the code and a read-only relational query.

Host/environment: Windows, existing isolated Python **3.12.14** venv, SQLite **3.53.1**, Django **5.2.19**. All **33 applicable installed pins** match requirements; no install or pin change. Used a Python subprocess launcher with a generated process-only DJANGO_SECRET_KEY that was not printed or saved. Commands below ran from prototype/ using `.venv/Scripts/python.exe`; Django command rows include the `manage.py` prefix.

| Check/command actually performed | Result |
|---|---|
| --version/environment/version comparison | Python 3.12.14; isolated environment; all 33 pins match |
| -m pip check | No broken requirements |
| manage.py check | No issues |
| manage.py makemigrations gridforecast --name source_provenance | Generated exactly 0002_source_provenance.py |
| Migration/SQL inspection; manage.py sqlmigrate gridforecast 0002 | Four CreateModel/four AddConstraint operations, dependent on 0001; expected keys, JSON/numeric/status checks and SQLite constraint table rebuilds; no seed/data operations |
| manage.py migrate --plan | Existing ordinary DB had no application tables; plan contained 0001 and 0002 only |
| manage.py migrate --noinput | Both migrations applied successfully |
| manage.py makemigrations --check --dry-run | No changes detected |
| First combined test invocation | Discovered 48; six ImportIdentityTests passed, then runner stopped with TypeError because a ProvenanceTests fixture named `run` shadowed unittest.TestCase.run; reported before correction |
| Corrected combined test invocation | Renamed only that new fixture to `import_run`; **48 passed**, 0.253 seconds, isolated in-memory SQLite test DB created/destroyed by Django |
| Ordinary ORM counts after tests | Authority/AuthorityHour/SourceArtifact/SourceRetrieval/ImportRun/SourceRecord each **0**; no synthetic fixtures leaked into ordinary SQLite |

The exact combined command was:

```powershell
.\.venv\Scripts\python.exe manage.py test gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2
```

The 33 new tests cover the approved provenance/configuration contracts, including a literal digest vector independently calculated with .NET SHA256, material identity changes, protected relationships, raw-value retention and deliberate validation bypass. The original 15 authority/hour tests also pass on this Windows environment. This is agent verification, not a student rerun or source-quality result.

No real file read/hash verification, EIA/NOAA import or locator mapping, retry/recovery, observation/revision selection, regression, HTTP/server check, macOS/Linux Task B execution or separate-environment full-study startup was performed. Declared retrieval timestamps still do not prove historical publication/issue times. Existing source revision, coverage and regional-temperature-proxy limits remain unchanged.

Documentation scope/link/numbering/whitespace and exact Task A exception checks are recorded in [AI_LOG.md](../../AI_LOG.md). Generated DB/venv/caches remain ignored. No staging, commit, push or PR publication has occurred.

## Student review and next small decision

Both ADRs and this implementation plan are already approved. Scoped student answers and the changed-fixture/restored passing rerun are recorded below. The student subsequently stated "Review complete-commit and push approved" for the supplied full diff, then explicitly confirmed inspection of the supplied staged diff. Exact working/staged-patch comparisons passed before audit acknowledgments. Commit/push are authorized; actual outcomes are supplied by Git history/completion output. Do not infer blanket comprehension from these scoped activities or passing agent tests. The full Phase 1 quiz/source-to-browser trace remains later work.

The original exercise asked questions about repeated-download identity and direct-write validation, followed by a test-only modification: in the fixed-vector test in `test_import_identity.py`, change the input temperature string from `18.0` to `18.5`, keeping its expected tuple unchanged; run that one test, explain the observed result, restore the input and rerun all three modules. Actual attempts and feedback are recorded below.

Single-test command from prototype/ after README process-secret setup:

```powershell
.\.venv\Scripts\python.exe manage.py test gridforecast.tests.test_import_identity.ConfigurationIdentityTests.test_fixed_canonical_json_and_independently_computed_digest --verbosity 2
```

### Student progress — November 13

The student's first response correctly distinguishes content changes from acquisition events and does not treat acquisition as forecast-issue evidence. Feedback adds that unchanged content/parser/configuration must reuse the logical ImportRun and SourceRecord identities. The second response correctly says direct updates bypass application checks; feedback clarifies that database unique/foreign-key/status/nonnegative/JSON-validity constraints remain, while raw string/null-leaf validation does not run automatically.

The student supplied the modified fixed-vector test's assertion failure: canonical JSON contains temperature 18.5 and the digest changes, while the expected tuple still describes 18.0. After the attempt, feedback explained that this detects a material configuration change. Initial read-only inspection found the input still at 18.5. The student then supplied **48 tests passing in 0.211 seconds** in response to the restore/combined-rerun instructions. Subsequent inspection confirms the input is restored to 18.0 and the expected tuple remains unchanged. This resolves the deliberate fixture failure and records a student-reported restored combined pass separately from the prior agent run. The agent did not restore the fixture or rerun the student's exercise. No separate student-written explanation of the mismatch, full code/diff acceptance or blanket comprehension is inferred.

**Full-diff/commit/push authorization — November 13:** Student explicitly stated "Review complete-commit and push approved." Before changing these audit acknowledgments, the entire 17-file working patch matched the supplied review artifact exactly (SHA-256 95b54a9a48c9e152f01cd79746dd714634ceedc3a238785a4abd0af05e154a41). This records full-diff review and commit/push authorization, not a staged-diff inspection that has not yet occurred. Stage the named package, verify scope/whitespace and unchanged code, and supply `git diff --staged` for the student's required inspection. No additional application tests are needed for review-status-only edits; prior agent/student 48-test passes remain distinct evidence.

**Staged inspection recorded:** Student selected "Staged diff inspected—proceed." Reverified the exact supplied 17-file staged patch (SHA-256 ca7c752a7c497e68a86880b0e364a89616115fe8120f403413d963807d29e623), with no unstaged/untracked files. Subsequent edits only acknowledge actual review/authorization in the already approved documentation scope; code is unchanged. Create the authorized `Add source provenance identities` commit referencing ADRs 0022/0023 and push the task branch normally; actual hash/publication results are supplied by Git history/completion output.

**Next student decision:** direct draft-PR publication if desired; that is not part of the commit/push authorization. No further fixture edit or repeated ADR approval is requested. Task C needs its own numeric-storage and revision-selection ADRs/plan; Task B approval does not authorize it.

Primary implementation references: Django 5.2 [model validation](https://docs.djangoproject.com/en/5.2/ref/models/instances/#validating-objects), [model fields](https://docs.djangoproject.com/en/5.2/ref/models/fields/) and [constraints](https://docs.djangoproject.com/en/5.2/ref/models/constraints/). These explain APIs/boundaries; they do not approve this project's design.

[Roadmap](IMPLEMENTATION_PLAN.md) · [Task A historical plan](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) · [Decision index](decisions/README.md)
