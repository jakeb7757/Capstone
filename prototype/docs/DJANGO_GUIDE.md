# GridForecast Django guide

This guide describes the runtime/models, separate D/DF candidates, explicit selection, the bounded authentic EIA package/build/import workflow, the separate initial-selection export/apply command and W1's weather report candidates. Weather import/hourly proxies, persisted analytical results, views and templates remain later work. It does not certify student understanding; explanations and practical attempts are logged separately in [AI_LOG.md](../../AI_LOG.md).

## Management entry point and settings

From `prototype/`, running `python manage.py check` starts [manage.py](../manage.py). Its `main()` sets `DJANGO_SETTINGS_MODULE` to `config.settings` unless the process has already set it, then passes command-line arguments to Django's `execute_from_command_line`. Django loads [config/settings.py](../config/settings.py) and registers the installed application before running the selected command. `check`, `migrate`, and `runserver` are Django commands. GridForecast now adds the thin `build_eia_slice` and `import_eia_slice` management commands described below.

`BASE_DIR` is the `prototype/` directory calculated from the settings file's location. SQLite uses `BASE_DIR / "db.sqlite3"`, so its path is independent of the caller's working directory. The database is a generated local artifact, excluded by the root [.gitignore](../../.gitignore), under [ADR-0002](decisions/pr-phase0-design/0002-sqlite-database.md).

`SECRET_KEY` comes from the process environment. An absent or whitespace-only `DJANGO_SECRET_KEY` raises `ImproperlyConfigured` with setup instructions. `.env.example` documents configuration; there is no file loader. `DJANGO_DEBUG` enables DEBUG only when its value is exactly `1`; omission defaults to false. Hosts are limited to `127.0.0.1` and `localhost`. These settings implement [ADR-0014](decisions/pr-phase0-design/0014-local-security.md), not production hosting.

`USE_TZ=True` enables Django's aware-datetime handling, and `TIME_ZONE="UTC"` sets its default timezone. Authority models now expose the operating-clock mappings in ADR-0007. Source-specific EIA hour-ending conversion, raw-label retention and analytical daily grouping remain later ingestion/analysis work; the model does not subtract an hour from a supplied instant.

## One application and model discovery

`INSTALLED_APPS` contains only `gridforecast.apps.GridforecastConfig`, defined in [gridforecast/apps.py](../gridforecast/apps.py). Its `name` identifies the application package; `default_auto_field` declares BigAutoField surrogate keys. The project-level `DEFAULT_AUTO_FIELD` states the same convention. App registration does not create tables.

[models/__init__.py](../gridforecast/models/__init__.py) explicitly imports all thirteen current models: two authority/hour models, four provenance models, three electricity models, two electricity quality/selection models and two weather models. Django imports this package when registering the app; the explicit imports make the model classes discoverable. The original authority and provenance classes live in [authorities.py](../gridforecast/models/authorities.py) and [provenance.py](../gridforecast/models/provenance.py); later components are described below. This follows Django's [model-package guidance](https://docs.djangoproject.com/en/5.2/topics/db/models/#organizing-models-in-a-package) and the approved module organization.

Authority stores a unique code, display name and operating_clock. Its choices expose the three study authorities and two clock conventions; its clean() method gives a field-specific error for a mismatched clock. The database `authority_code_clock_valid` check permits only SWPP/ERCO with America/Chicago and MISO with UTC-05:00, including when model validation is bypassed. The operating_timezone property returns a ZoneInfo for Central or a standard-library fixed offset for MISO. Fixed EST remains UTC-05 in summer; America/New_York would impose the wrong DST rule.

AuthorityHour stores an authority foreign key and an interval_start_utc. The `authority_hour_unique_utc` constraint permits one row per authority/instant, independently of demand or forecast availability. Two authorities may share a UTC timestamp; the repeated Central 01:00 hours in November remain two UTC instants. The foreign key uses PROTECT so Django rejects deletion of an authority with dependent hours. No observation value or completeness flag is inferred from a spine row.

### Validation and persistence

For a model instance, full_clean() performs field validation, custom clean(), uniqueness and constraint checks. AuthorityHour.clean() rejects naive timestamps and UTC instants with nonzero minute/second/microsecond components. An aware offset representation of a whole UTC hour is valid; Django's existing SQLite backend persists it in UTC and returns an aware UTC datetime on refresh.

Neither save() nor bulk_create() automatically calls full_clean(). This is Django's documented [validation boundary](https://docs.djangoproject.com/en/5.2/ref/models/instances/#validating-objects), and this task does not override save. Therefore a direct write can persist an off-hour instant even though full_clean() rejects it. The tests demonstrate this limitation explicitly. Later import code must normalize and validate before writing. Database uniqueness/clock constraints still apply to direct writes; ordinary model validation does not replace them or eliminate concurrent-write conflicts.

### Migration and read-only ORM query

[0001_initial.py](../gridforecast/migrations/0001_initial.py) is generated from these model definitions. `makemigrations` writes the schema-change description; `sqlmigrate gridforecast 0001` displays its SQLite SQL; `migrate` applies pending operations and records migration state. It creates two application tables and their constraints/indexes, with no data migration or automatic source acquisition. The ordinary database has no authorities/hours after fresh migration. Later launches reuse it; tests use a separate test database.

This read-only example filters by the authority relation and half-open UTC bounds. With the current empty ordinary database it returns no records:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour

hours = AuthorityHour.objects.filter(
    authority__code="SWPP",
    interval_start_utc__gte=datetime(2025, 7, 7, tzinfo=UTC),
    interval_start_utc__lt=datetime(2025, 7, 14, tzinfo=UTC),
).order_by("interval_start_utc")
```

The independent target-window count must be 168 after the development electricity import. A query count of expected hours is not observed-demand coverage; the final three-authority target-year spine is 26,280 expected intervals, with warm-up/boundary rows counted separately. Later migrations now add demand, forecast and weather candidate tables; AnalysisRun remains unimplemented. The examples do not populate an empty local database.

## Source evidence and logical imports

Approved [ADR-0022](decisions/pr-phase1-task-b-provenance/0022-artifact-retrieval-identity.md) separates **SourceArtifact**, one row per exact content hash, from **SourceRetrieval**, one row per artifact/URL/retrieval instant. Artifact byte_size is nonnegative; storage_path may be empty when parent bytes are not supplied locally. A nonempty path is checked lexically for absolute paths, Windows drives/backslashes and traversal. Validation does not open the path, verify the hash or make it safe for a later file reader automatically.

SourceRetrieval preserves product, original timestamp_convention and an evidence object. Its artifact FK uses PROTECT. New bytes at an old URL describe a new artifact. Another actual retrieval of identical bytes preserves another event, while re-presenting the same saved event must not duplicate it. These are acquisition times, not established forecast issue times.

Approved [ADR-0023](decisions/pr-phase1-task-b-provenance/0023-import-transformation-identity.md) defines **ImportRun** as a logical transformation of an artifact. Its database key includes artifact, parser_name, parser_version and configuration_sha256. It links directly to the artifact, not an individual retrieval, so more retrievals do not multiply logical imports. The complete configuration is retained, together with pending/succeeded/failed status, started/finished times, record_count and validation_summary. Status/counts are bookkeeping, not an implemented executor or invocation-attempt history.

The pure [identity helper](../gridforecast/ingestion/identity.py) validates a top-level configuration object recursively. String keys, objects, arrays, strings, booleans, null and integers are supported. Floats and unsupported objects are rejected; fractional settings require documented decimal strings. It serializes sorted keys with compact ASCII JSON, then hashes `gridforecast-config-v1\n` plus that JSON. It returns `(canonical_json, digest)` without mutating input or accessing Django/the filesystem/network.

```python
from gridforecast.ingestion.identity import configuration_identity

configuration = {"bounds": ["start", "end"], "temperature": "18.0"}
canonical_json, digest = configuration_identity(configuration)
```

Both the configuration and digest must be supplied to an ImportRun. Full_clean checks agreement and rejects a mismatched digest rather than repairing it. The helper cannot detect an omitted sidecar, boundary or other behavior-changing input: later parsers must include every consumed input and change their version when behavior changes.

**SourceRecord** links to ImportRun with PROTECT and has a unique run/locator pair. raw_payload stores an object/array whose leaves are strings/null; original_locator stores an object with the same leaf rule. This preserves original labels, blank/null/missing distinctions and number text without choosing observation numeric precision. Empty containers are permitted. Locators are nonblank parser-declared strings with no surrounding whitespace; actual EIA/NOAA row/report/cell counting rules await their approved parser tasks.

### Evidence validation and database constraints

The private `_reject_evidence_changes` helper reads the stored fields when an instance with an existing primary key is validated. It rejects changes to artifact hash/size, retrieval evidence, import identity and source-record evidence. JSON comparison serializes sorted objects so nested true and 1 cannot compare equal accidentally. Artifact storage locations and run bookkeeping may change while identity stays fixed. This is explicit model validation, not a save hook or a database update barrier.

Database uniqueness enforces content/retrieval/import/locator keys; SQLite also enforces nonnegative sizes/counts, declared status values, valid JSON and foreign keys. Django PROTECT prevents ORM deletion of referenced parents. full_clean additionally checks lowercase hashes, timestamp awareness/finish consistency, object/raw-value types, lexical paths, digest agreement and persisted-evidence changes. Direct update/save/bulk/SQL can bypass those application checks. Future supported ingestion must validate, compare retained evidence on reuse and handle transaction/conflict failures explicitly. No automatic retries or partial-state repair exist.

### Migration and provenance query

[0002_source_provenance.py](../gridforecast/migrations/0002_source_provenance.py) depends on 0001_initial. Django generated four CreateModel and four AddConstraint operations. Its SQLite SQL includes transactional table rebuilds to add constraints; these are schema operations, not source-data seeding or a custom cleanup task. Forward application succeeded on the empty ordinary database, which still has zero rows in all six models after tests.

This read-only query follows a record to its logical import/content and obtains retrieval evidence separately. Its synthetic-csv filter does not match the authentic EIA parser now used in the ordinary database:

```python
from gridforecast.models import SourceRecord

records = SourceRecord.objects.select_related("import_run__artifact").filter(
    import_run__parser_name="synthetic-csv",
)
for record in records:
    content = record.import_run.artifact
    retrievals = content.sourceretrieval_set.values(
        "source_url", "retrieved_at", "product", "timestamp_convention", "evidence",
    )
```

The forward foreign-key path has one parent per record; the separate retrieval query exposes all acquisition events without multiplying the source-record query. Task B alone added no observation-hour join; Task C's separate candidates/selection are explained below. JSON evidence alone does not reproduce original bytes: the hash-verified artifact and later parent/extract locator manifests remain necessary.

## Task C: source-linked D/DF candidates

Approved [ADRs 0024/0025](decisions/pr-phase1-task-c-observation-selection/README.md) govern [models/electricity.py](../gridforecast/models/electricity.py). SeriesDefinition is unique on authority/family/product. Its database check permits demand/D/MW and published_forecast/DF/MW only. A definition's description is retained immutable evidence too; there is no unreviewed expansion to other products or eligibility-date policy.

DemandObservation and PublishedForecastObservation deliberately use different tables. Each points to SeriesDefinition, AuthorityHour and SourceRecord with PROTECT, stores the original raw-value field name and an exact signed integer value_mw, and is unique on those three parent identities. More candidates for an hour do not create more hours. The forecast hour identifies its **target**, not an established issue instant; there is no invented issue-time field.

`_validate_key` verifies that the series and hour have the same authority. `_validate_observation` additionally checks the typed family, looks up the original named string in the persisted SourceRecord dictionary and normalizes it again to check exact agreement. The reused `_reject_evidence_changes` helper rejects changes during explicit full_clean. Foreign-key existence/keys are database-enforced; cross-table family/authority/value agreement and immutability are application validation. A direct save/bulk/update can bypass them; the tests demonstrate this limit deliberately.

In [ingestion/electricity.py](../gridforecast/ingestion/electricity.py), `parse_whole_mw` operates on text, never float. It accepts optional surrounding whitespace/sign and an optional all-zero decimal fraction. It removes leading zeros before converting so very long zero-padded text does not hit Python's integer-digit limit. It explicitly checks signed-64-bit bounds. Missing/null, malformed/non-finite input, grouping/exponents and nonzero fractions produce MWValueError with a code; original evidence is unchanged. An actual zero and a negative integer remain candidates. Normalization does not certify physical accuracy.

`register_candidate` is an atomic bounded helper for existing records, not an EIA parser/command. It reloads and validates stored parent instances, checks the named column and authority, and normalizes the raw value. Existing candidate identity/value/field must agree exactly before reuse. A rejected numeric token records/reuses a matching key/source/code/message issue and returns None. A different numeric candidate is retained and creates conflict evidence. Equal numeric values from distinct SourceRecords remain separate evidence without a conflict issue. The function never marks imports successful or selects data. An exception rolls back its own writes; the already retained SourceRecord remains available.

## Task C: quality evidence and selection history

[models/revisions.py](../gridforecast/models/revisions.py) defines QualityIssue and SelectionDecision. An issue points to the series/hour and optionally the raw record, so an invalid input still has lineage without a fake numeric row. Codes, nonblank message, aware created_at and evidence immutability are validated. A database check limits codes. These records are evidence, not the full ADR-0009 coverage/exclusion engine.

A SelectionDecision contains series/hour/positive sequence, outcome, typed candidate pointers, reviewed_evidence, reason/reviewer and aware decided_at. Database constraints enforce unique key/sequence, valid outcomes, sequence > 0 and exactly one pointer for selected (neither for excluded/unresolved). Model validation checks candidate family/key agreement, membership in the reviewed candidate IDs, snapshot shape/sorted unique positive integer lists, required text/time and immutable history. A historical snapshot is not revalidated against evidence added later, because it describes its original review. Full current-set membership and import status belong to the explicit decision/read services.

[selection.py](../gridforecast/selection.py) has three public workflow functions:

1. `evidence_snapshot(series=..., authority_hour=...)` queries **all** retained candidate and QualityIssue IDs for one key, sorted by ID. Taking a snapshot does not approve it. Inspect the corresponding source records/values and issues before submitting it as reviewed evidence.
2. `record_decision(...)` reloads persisted keys, checks the supplied reviewed sets against current evidence, validates a typed candidate from a succeeded import if one is supplied, and appends the next sequence within transaction.atomic. It stores the supplied reason/reviewer; that attribution is caller evidence, not authentication or proof a human actually reviewed it. This function cannot infer human review or recover source vintages. Uniqueness/SQLite locking errors propagate without retry or overwrite. The supported workflow is serialized local writes.
3. `current_selection(...)` reads only the highest sequence, checks its outcome and exact evidence freshness, and verifies its chosen candidate/key and succeeded-import status. It returns `(candidate_or_none, reason)`, with reasons such as no_decision, excluded, unresolved, stale_evidence and import_not_succeeded. It never falls back to an earlier selection. Supported evidence is immutable; arbitrary SQL tampering and concurrent production snapshots are outside this contract.

A new candidate or key-scoped issue makes a selected snapshot stale, including an equivalent-valued source revision. Explicit conflict review can choose one candidate while retaining every alternative and issue; it does not waive coverage/physical-quality gates. No mutable is_selected flag/current-pointer cache duplicates the history. There is no update/delete service for history, but arbitrary ORM/SQL can bypass that workflow; PROTECT prevents deletion of referenced parents rather than every possible ledger edit.

This example is a **read-only query**, not a source import or selection approval. After the EIA import the series/hours exist, but current_selection returns no candidate until explicit revision review:

```python
from gridforecast.models import AuthorityHour, SeriesDefinition
from gridforecast.selection import current_selection

series = SeriesDefinition.objects.filter(authority__code="SWPP", product="D").first()
if series is not None:
    for hour in AuthorityHour.objects.filter(authority=series.authority).order_by("interval_start_utc"):
        candidate, reason = current_selection(series=series, authority_hour=hour)
        if candidate is not None:
            raw = candidate.source_record
            original_value = raw.raw_payload[candidate.source_value_field]
            # Inspect candidate.value_mw, original_value, raw.locator and raw.import_run.
```

Pair selected D and DF by the same AuthorityHour, after resolving each series separately, so alternative revisions cannot multiply the join. The synthetic selection tests show a single pair, a missing DF hour and two distinct Central fall-back instants. The final analyst query/page and frozen AnalysisRun inputs remain later tasks.

### Migration 0003 and verification

[0003_electricity_selection.py](../gridforecast/migrations/0003_electricity_selection.py) depends on 0002. Django generated five CreateModel, two AddField and nine AddConstraint operations. The delayed series foreign keys and SQLite's generated table rebuild/copy SQL are schema construction, not a custom source-data transformation. No RunPython, RunSQL, seed or source-data operation is present. Forward migration applied successfully to the empty ordinary database; the isolated test database also built 0001–0003 from empty. All eleven ordinary model counts remained zero after tests.

On Windows/Python 3.12.14/SQLite 3.53.1, pip check, Django check, generated-migration/SQL inspection, migrate --plan, migrate --noinput and no-drift check passed. The exact combined five-module command in [the Task C plan](PHASE1_OBSERVATION_SELECTION_PLAN.md) ran **92 tests in 1.305s, OK**: prior 48 plus 44 Task C tests. Tests cover integer boundaries/raw evidence, keys and validation bypass, idempotency/conflicts, current-selection freshness, explicit resolution/exclusion, import status, atomic rollback, protected lineage and DST-safe pairing. No agent test failed. The student supplied scoped answers, explained the deliberate equal-value fixture failure and reported a restored **92-test pass in 1.256s**. This is separate student evidence, not another agent run. The student confirmed full/staged diff inspection and explicitly authorized commit, push and draft PR publication; actual outcomes follow in Git/PR records. This guide does not certify broader understanding.

## Bounded EIA management commands and source trace

Approved [ADRs 0026/0027](decisions/pr-phase1-eia-import/README.md) and the [implementation plan/results](PHASE1_EIA_IMPORT_PLAN.md) add two commands without changing models/migrations/settings/URLs or existing registration/selection behavior. The [development package](../data/development/eia-swpp-2025-07-07_2025-07-14/README.md) is authentic saved SWPP data, clearly separate from synthetic tests and the required later full-study package.

[build_eia_slice.py](../gridforecast/management/commands/build_eia_slice.py) parses four explicit construction arguments, delegates to build_slice and prints JSON or a CommandError. [import_eia_slice.py](../gridforecast/management/commands/import_eia_slice.py) resolves default package paths under settings.BASE_DIR, delegates to import_slice and prints JSON or a sanitized error code/locator. Django discovers these files through the application's management/commands package; no view, import-time hook or server launch triggers data loading.

### Raw-byte package and UTC conversion

[eia_csv.py](../gridforecast/ingestion/eia_csv.py) implements the bounded source contract. csv_records captures each original logical CSV byte span and physical start/end line numbers while standard-library csv.reader handles quoted fields/multiline records. Header is logical record 1, first data record 2. UTF-8, optional first BOM and LF/CRLF are supported; structural/header/width/encoding errors stop. Fields remain strings, including blank cells. The whole row/header bytes are preserved in gzip rather than rewritten from normalized values.

interval_start explicitly decodes numeric date/time and English AM/PM, constructs an aware UTC ending instant and subtracts one hour. It does not consult local timezone labels or the computer's locale. The target hour is a canonical interval start, never an inferred forecast issue timestamp. Fixed scope filtering follows this conversion, so the ending label July 14 00:00Z correctly belongs to the final July 13 interval.

The builder hashes the same parent stream used for extraction, verifies acquisition hash/size and the supplied expected hash, then creates a gzip with stable headers, records.json and retrieval.json. It checks all existing target files before writing, refuses different bytes and reuses matching outputs. A matching partial construction can be completed; this does not imply partial database-import recovery. Parent files are never changed/copied into Git. Compression headers are stable, but different zlib encoders need not produce identical deflate bytes; recorded stored/uncompressed hashes make that difference visible.

records.json binds scope, compressed/uncompressed hashes/sizes, header, contracts and parent/extract mappings. Its exact hash is a transformation input. retrieval.json separately records real parent acquisition metadata; its hash is retained as acquisition evidence and does not change the logical parser identity. The parent gets a SourceArtifact/SourceRetrieval; the locally derived gzip gets a separate SourceArtifact with no invented official download. Offline validation proves package consistency, not independent access to the original parent or historical vintage authenticity.

The dataset-local [.gitattributes](../data/development/eia-swpp-2025-07-07_2025-07-14/.gitattributes), explicitly approved November 14, sets -text for only balance.csv.gz, records.json and retrieval.json. This prevents Git newline conversion from changing exact hashed inputs. Before the fix, actual core.autocrlf=true checkout filtering changed both JSON hashes; afterward all three hashes matched under three Git configurations (nine comparisons). No data/transform/code/Git-config change or new full application test run was needed; this verifies Git filtering rather than native macOS/Linux execution.

### Status transactions and reuse

[eia_import.py](../gridforecast/ingestion/eia_import.py) uses existing model validation/keys. It rejects an enclosing transaction, because one outer rollback would erase the intended durable run record. It first validates package schemas/hashes, then a short transaction compares/registers parent/extract/real retrieval evidence and a pending logical ImportRun. Parser name/version and material configuration digest form the existing ADR-0023 identity. URL/time/acquisition-only changes are excluded; another real receipt can be retained without another logical transformation.

A separate atomic load validates/reuses the SWPP authority/series definitions, ensures the 168-hour expected spine and saves every source record. The two register_candidate calls per row keep D and DF distinct. Invalid/missing/fractional/out-of-range inputs retain raw records/issues; absent source hours remain spine-only and are reported. The executor marks succeeded with summary/counts **inside the same load transaction**. It creates no SelectionDecision, so successful processing alone does not make observations analytically selected.

On an ordinary exception, that load block rolls back new rows and a separate transaction records failed status with a sanitized error/locator. Previously existing evidence is preserved. KeyboardInterrupt/process loss or an unavailable failure-status write can leave pending. Failed/pending identities are refused, with no reset, retry, deletion or silent new timestamp-based identity. The supported workflow is serialized local writes, not an operational recovery service.

For succeeded reuse, _load_or_verify checks original configuration, source payloads/locators, expected hour/series identities, exact normalized candidates and required numeric-rejection issues against the package. It rejects extra/missing/contradictory imported records/candidates. Later legitimate QualityIssue/SelectionDecision history is preserved; original summary/conflict count/timestamps are not rewritten as current analysis. The returned reused flag changes only the output. Arbitrary ORM/SQL can bypass model validation; these checks do not create tamper-proof historical storage.

### Concrete ordinary-database trace

The authentic build/import/reimport passed on Windows. The following query uses the run_id printed by the command (1 in the verified initial ordinary import); do not assume a later machine has the same primary key:

```python
from gridforecast.models import DemandObservation, PublishedForecastObservation, SourceRecord

run_id = 1  # Replace with the logical run_id printed by your command.
record = SourceRecord.objects.get(
    import_run_id=run_id,
    locator="eia930-balance-csv-v1:parent-record:216567",
)
demand = DemandObservation.objects.get(source_record=record)
forecast = PublishedForecastObservation.objects.get(source_record=record)
original_ending = record.raw_payload["UTC Time at End of Hour"]
```

Verified values: source ending `07/07/2025 1:00:00 AM`; canonical start 2025-07-07T00:00Z; D=43,926 MW; archived DF=46,798 MW. The original_locator links parent record/physical line 216567 and extract record 2 to the parent hash. SourceRecord → ImportRun → gzip artifact and configuration/record map identify the extract; the parent hash resolves its separate official acquisition evidence. These are source-to-ORM facts, not a persisted error calculation or browser trace.

The empty ordinary database became one authority, 168 expected hours, two artifacts, one retrieval/run, two series, 168 raw records, 168 D and 168 DF candidates, zero issues/decisions. The identical rerun reused the same identity, row counts, started/finished timestamps and stored summary. The isolated combined suite ran **124 tests in 13.341s, OK** (32 new plus prior 92); an independent audit also compared original parent spans with every compressed row. No new schema/dependency; no weather/analysis/HTTP/regression/full-study/native macOS/Linux execution. Scoped student answers, the explained changed-fixture failure and a restored **124-test student pass in 11.152s** are recorded separately from agent checks; full generated diff review is confirmed; staged follow-up inspection is confirmed.

## Initial electricity selection: evidence file to ledger

[Approved ADR-0028 and its concrete plan](decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md) govern [initial_selection.py](../gridforecast/initial_selection.py), the thin [review_eia_selection command](../gridforecast/management/commands/review_eia_selection.py) and its [isolated tests](../gridforecast/tests/test_initial_selection.py). Existing models, migrations, registration/import services and selection helpers are unchanged. The README supplies the commands and explicit approval boundary.

`manage.py review_eia_selection --export PATH` calls `export_review`. A read-only transaction gathers all 168 expected UTC starts and both D/DF series, retaining missing keys rather than turning them into zeros. It records complete candidate/issue evidence, raw payloads/locators and import/configuration/artifact identities. Shared lineage is listed once in `source_records`, `imports` and `artifacts`; candidate entries reference those IDs. This avoids repeating the same configuration and raw record in every D/DF entry. Each entry contains its latest decision and history count; the file shows a prior decision even when that decision blocks this initial workflow.

The report's summary separates expected intervals, expected logical keys, hours represented by at least one candidate, missing/multiple candidate keys, quality-issue keys and blocked keys. These are evidence/review counts, not forecast-error metrics or coverage certification. The service writes readable JSON to a new explicit file and returns its raw-byte SHA-256. An existing output file is never overwritten. No SQLite row is inserted by export and no reviewer is supplied or invented.

`--apply PATH --reviewed-sha256 DIGEST --reviewer NAME --reason TEXT` calls `apply_review`. Its caller must first inspect and explicitly approve those exact bytes. The file parser rejects mismatched hashes, duplicate JSON object fields, unknown schema and nonfinite JSON values. Fresh complete typed-JSON comparison also rejects omitted/extra/foreign/duplicate keys, changed candidate values, raw payloads, locators, import status/identity and incorrectly typed nested values. A boolean cannot stand in for an integer merely because Python compares `True == 1`.

Inside one outer `transaction.atomic()` block, the service checks the complete report against current evidence. It requires exactly one succeeded-import candidate and no quality issues for each key. It calls the existing `record_decision` for every key, supplying the file's complete evidence and the user's name/reason with the report hash appended. Each nested decision transaction participates in the outer batch. An exception rolls back all newly appended decisions. The final full evidence/history comparison also catches changes to keys already processed, including changed raw payloads with unchanged candidate IDs.

The first application creates 336 sequence-1 decisions. The original report can be replayed with identical reviewer/reason/digest only when every key still has its sole matching original event and unchanged evidence. Replay performs no decision writes and preserves IDs/timestamps/counts. Mixed state, a different reviewer/reason, changed evidence or an intervening resolution stops without repair. A newly exported post-application file contains prior history and is not an initial approval file. No separate current-selection table, batch table or mutable flag is added.

For the anchor at 2025-07-07T00:00Z, the report connects the D=43,926 and DF=46,798 candidates to the same SourceRecord and parent locator 216567. After a separately approved application, `current_selection` can return those candidates and the ledger records the precise evidence/reviewer/reason. The isolated authentic test verifies all 168 selected pairs and identical importer reuse. This is not an ordinary-database approval, persisted error calculation or HTTP trace.

The digest is a byte-identity check, not a signature or proof of human reading. These local review files are not committed source snapshots. Supported writes are serialized local operations; SQLite transactions and explicit validation do not make arbitrary ORM/SQL tampering or concurrent production edits safe. Selecting a revision does not waive scientific quality gates, authenticate as-issued forecast vintages or replace later AnalysisRun input freezing.

The seven-module verification command is in [README.md](../README.md); **153 tests passed in 111.544s** on Windows, including 29 new tests, with check/no-drift passing. A scoped student replay answer, changed-fixture exercise and restored **153-test student pass in 40.635s** are separately recorded; the fixture is restored. Jake Burleson confirmed full generated-diff review and explicitly approved the report/digest with his name and reason "Review required before commit and push". The ordinary application created **336 decisions**, verified **168 selected D/DF pairs** and the source anchor, and exact replay created zero decisions while preserving every event field/ID/timestamp. Other model counts and the original report bytes are unchanged. The original report's zero prior-decision count describes the export before application. Actual report path/digest, authorization and results are in the [task ADR](decisions/pr-phase1-initial-selection/0028-reviewed-initial-electricity-selection.md) and root log. Staged inspection and explicit commit/push authorization are confirmed; actual Git outcomes are reported separately. This evidence does not certify broader understanding or scientific quality/vintage gates.

## Weather report candidates (W1)

[Approved ADR-0029 and its concrete W1 plan](decisions/pr-phase1-weather-schema/0029-weather-report-schema.md) govern [models/weather.py](../gridforecast/models/weather.py), [migration 0004](../gridforecast/migrations/0004_weather_reports.py) and [synthetic weather tests](../gridforecast/tests/test_weather.py). WeatherStation stores only a unique exact `ghcnh_id`. It has no seeded airport aliases or inferred coordinates. Original station descriptions/coordinates remain on SourceRecord until a later reviewed versioned mapping task.

WeatherObservation stores `station`, a one-to-one `source_record`, `observed_at_utc`, `report_type`, `source_code` and `source_station_id`. The last three agree with the temperature-specific source attributes and preserve empty strings/whitespace. One source row can supply only one temperature candidate; separate rows or logical imports can retain equal or conflicting reports at the same station/time. There is no selected pointer or uniqueness on station/time/report identity alone.

During `full_clean()`, WeatherObservation.clean fetches the current station and SourceRecord and requires the declared raw fields to be strings. It compares Station_ID and temperature report/source identifiers exactly. Year/Month/Day/Hour/Minute must contain ASCII decimal digits identifying a valid UTC minute; the constructed aware UTC datetime must equal `observed_at_utc`. An equivalent aware offset is accepted, while naive instants and second/microsecond differences are rejected. Weather points are not electricity hour-ending labels: 00:53Z remains 00:53Z. Values outside the July week are permitted for later warm-up/full-study work.

The raw temperature, measurement and quality strings are required to remain present, but this schema does not parse their values, apply QC, record weather issues or approve a revision. A blank or flagged report can be retained without becoming an eligible StationHour. Existing QualityIssue and SelectionDecision remain electricity-only. Later import, weather revision review and ADR-0008's hourly selection/composites need separate approved tasks.

The existing immutable-evidence helper checks persisted station/candidate fields during explicit validation. `save()`, `update()` and arbitrary SQL do not call `full_clean()`. Unique station IDs, one-to-one source-record identity and foreign keys are database-enforced; raw agreement, timestamp awareness and evidence-change validation are application boundaries. PROTECT stops supported ORM deletion of referenced stations/source records. This is the same documented limitation as existing provenance/electricity models, not tamper-proof storage.

The schema-only migration creates two tables, their protected relationships/unique keys and the `(station_id, observed_at_utc)` index `weather_station_time_idx`. It depends on 0003 and has no data migration. This local macOS database began at 0001 with two empty tables; the previously reported ordinary electricity import/selection was in the Windows environment. Actual forward-migration results belong to the W1 ADR/log, not an assumption that those Windows rows exist here.

After approved weather import exists, a bounded report query can follow a candidate back to its source without multiplying by electricity hours:

```python
from datetime import UTC, datetime, timedelta
from gridforecast.models import WeatherObservation

start = datetime(2025, 7, 7, tzinfo=UTC)
reports = WeatherObservation.objects.select_related(
    "station", "source_record__import_run__artifact",
).filter(
    observed_at_utc__gte=start,
    observed_at_utc__lt=start + timedelta(hours=1),
).order_by("station__ghcnh_id", "observed_at_utc", "pk")
for report in reports:
    raw_temperature = report.source_record.raw_payload["temperature"]
    locator = report.source_record.original_locator
```

This query returns candidates, potentially several per station/hour, and is not an analytical selection. W1's ordinary weather tables remain empty. W2 must establish the exact source package/PSV contract before import, and W3 must resolve weather evidence and retain station-hour/proxy contributor lineage before analysis. The full eight-module verification command is in the README; a passing agent suite does not record student review or prove NOAA quality.

W1's scoped student review now includes schema answers, a pre-run prediction, a temporary subtract-one-hour fixture edit and the resulting full_clean validation error. The student corrected the timezone-versus-instant explanation, restored the original expression and reported **177 tests in 16.311s, OK**. Agent read-only comparison confirmed restoration and unchanged tested code; no agent rerun was needed for these documentation acknowledgments. The student confirmed full generated-diff review and explicitly authorized commit/push. The student separately confirmed staged inspection; commit/push authority is already recorded. No PR publication is authorized. This evidence does not certify full Phase 1 understanding.

## HTTP request path

`runserver 127.0.0.1:8000` starts Django's local development server. [config/wsgi.py](../config/wsgi.py) exposes Django's WSGI callable; [config/asgi.py](../config/asgi.py) exposes the ASGI callable. Both select `config.settings`. They are standard server interfaces; this task adds no hosting service.

For an incoming request, Django runs the configured middleware and resolves the path against `ROOT_URLCONF`, which names [config/urls.py](../config/urls.py). Its `urlpatterns` is empty. No path matches `/`, so Django returns 404; no GridForecast view or database query runs. With DEBUG disabled it is a generic error page; explicit local DEBUG changes diagnostic detail, not the absence of a route.

Middleware in settings order:

1. `SecurityMiddleware` applies Django's configured HTTP security behavior.
2. `CommonMiddleware` performs common request/URL handling, including host access checked against `ALLOWED_HOSTS`.
3. `CsrfViewMiddleware` retains Django's CSRF protection for future applicable views.
4. `XFrameOptionsMiddleware` adds Django's framing protection to responses.

There is no session/auth/message middleware because those applications are absent. Allowed hostnames and the server's bind address serve different purposes: settings validate the HTTP Host header, while `127.0.0.1:8000` binds the listening server to loopback. Neither implies production security.

## Future templates and complete slice

`TEMPLATES` uses DjangoTemplates with `APP_DIRS=True` for future templates inside installed apps. The request context processor is retained; auth/message processors are omitted. Django's default template autoescaping remains enabled, but no template has been created or rendered in this task.

The approved later request path is URL → validated view → selector → ORM/persisted result → template. Imports and model fitting belong in management commands/services outside requests ([ADR-0001](decisions/pr-phase0-design/0001-django-framework.md)). A source-to-screen trace awaits the real data/import/analysis/page components; the thirteen identity/evidence/selection/weather tables cannot demonstrate it alone.

## Verification and student review

Follow [README.md](../README.md) for environment/configuration commands. Task A verification includes `python -m pip check`, `python manage.py check`, `python manage.py migrate --noinput`, `python manage.py makemigrations --check --dry-run` and `python manage.py test gridforecast.tests.test_authority_spine --verbosity 2`. The [15 synthetic database tests](../gridforecast/tests/test_authority_spine.py) exercise keys, equivalent instants, clock constraints, validation boundaries, Central DST, MISO fixed EST, target bounds and protected relationships. They do not validate official source data or the complete Phase 1 slice.

Prior runtime outcomes remain in [the runtime plan](PHASE1_RUNTIME_PLAN.md). Task A's actual macOS commands/results are in [its plan](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) and AI_LOG.md. Scoped student answers, a test-only changed-fixture failure, the restored 15-test passing rerun, full-diff review and explicit commit authorization of the supplied staged package are recorded separately. Passing agent checks or reading this guide does not count as demonstrated understanding.

Task B's [plan/results](PHASE1_PROVENANCE_PLAN.md) records Python 3.12.14/Windows, all 33 matching dependency pins, successful checks/migrations/drift inspection and **48 passing agent tests** in 0.253 seconds. The first run stopped because a test fixture shadowed unittest.run; renaming that fixture resolved the runner error. [test_import_identity.py](../gridforecast/tests/test_import_identity.py) covers canonicalization, an independently computed digest vector, logical identities and mutable bookkeeping; [test_provenance.py](../gridforecast/tests/test_provenance.py) covers evidence, protected keys and validation bypass. The developer approved updating only Task A's discovery imports/name/expected set to six models; its other behavior tests are unchanged. Student Task B answers, the deliberate changed-vector failure and a restored **48-test student pass in 0.211 seconds** are recorded separately. The fixture is restored. The student reviewed the full/staged diffs and explicitly authorized commit/push; no broader-comprehension claim is inferred. No real source, HTTP/full-study or macOS/Linux Task B execution is claimed.
