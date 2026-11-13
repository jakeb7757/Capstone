# ADR-0024: Derive selected revisions from reviewed evidence

**Status:** Approved
**Date:** 2026-11-13
**Decision Owner:** Developer
**Proposed By:** Codex

**Approval recorded:** 2026-11-13 — Developer explicitly stated "ADRs and Plan are approved." The developer also changed the status header to Approved. Historical proposal text below is preserved; this approval metadata governs.

Documentation drafting was explicitly authorized on November 13. This decision and its implementation await explicit review/approval.

## Context

Approved [ADR-0005](../pr-phase0-design/0005-relational-record-families.md) requires separate candidate families and minimal quality/selection support in the first slice. [ADR-0006](../pr-phase0-design/0006-revisions-idempotency.md) requires immutable candidates, explicit selection history and unresolved-conflict exclusion. Task B establishes source/transform identities but leaves the physical current-selection representation open.

Mutable candidate flags or an independent selected pointer can disagree with a resolution history. New evidence must not silently retain an older approval or become selected because its download is newer. A raw record can be invalid without producing a numeric candidate.

## Decision

Propose an **append-only SelectionDecision ledger as the sole current-selection authority**, scoped by SeriesDefinition + AuthorityHour. Use distinct DemandObservation and PublishedForecastObservation tables. SeriesDefinition identifies authority/family/product; initially permit only demand/D/MW and published_forecast/DF/MW. Candidate uniqueness is series + authority_hour + SourceRecord. One raw source row can support both families without conflating their values or target meanings.

A SelectionDecision has a positive sequence unique within its key, selected/excluded/unresolved outcome, exactly one typed candidate pointer when selected, reviewer, reason, aware decision time and a reviewed evidence snapshot. The snapshot contains the complete sorted unique candidate IDs for that family/key and all key-scoped QualityIssue IDs. Candidate pointers, series and hours must agree. All lineage relationships use PROTECT.

Use only the latest sequence for a key. A selected event yields a current observation only when its reviewed evidence sets exactly match the current retained evidence and its chosen candidate belongs to a succeeded ImportRun. Otherwise return no observation and a reason; never fall back to an older event. New candidate or issue evidence therefore makes a prior selection stale, even if the new value is equivalent. A different value additionally retains conflict evidence. Explicit review must consider all alternatives before appending another selection. Sequence order, not a possibly backdated timestamp, defines event order.

Minimal append-only QualityIssue records attach to the series/hour and optionally SourceRecord, including missing/invalid inputs with no numeric candidate. Codes are missing, invalid_numeric, unsupported_precision, conflict and anomaly. Repeated supported registration reuses matching issue evidence. Selecting a reviewed revision resolves the candidate choice; it does **not** waive approved coverage/physical-quality gates or make malformed inputs selectable. Analytical exclusion policies beyond this revision/evidence contract remain future reviewed work.

Implement small explicit registration/decision/read functions. Registration never selects automatically or marks imports successful. Writes use transaction.atomic(), full_clean() and database constraints; contradictory candidate reuse is an error. Selection writes verify the caller's reviewed evidence against current database evidence and append the next sequence. Uniqueness/locking errors abort without silent retries. This supports serialized local prototype writes, not concurrent production operation.

Evidence/identity edits are rejected during explicit validation; supported functions expose no update/delete workflow. Ordinary save(), bulk/queryset writes and arbitrary SQL can bypass validation. Database foreign keys, uniqueness and pointer-shape checks do not make this a tamper-proof ledger. Tests and guide must disclose the boundary. No independent current-pointer table, selected flag, cache, generic foreign key or resolution UI is introduced.

## Alternatives Considered

| Alternative | Reason rejected |
|---|---|
| Mutable is_selected flags with a partial unique constraint | Enforces one selected flag but permits disagreement with recorded review history or newly unreviewed evidence |
| Mutable current pointer plus independent history | Requires synchronizing two sources of truth and extra stale-pointer protection |
| Latest source/download wins | Contradicts explicit revision review and does not establish historical issue/vintage truth |
| Automatically select equal-valued candidates/new singleton | Transfers approval to evidence not explicitly reviewed; hides the review boundary |
| Full event framework, generic relations or resolution UI | Unnecessary abstraction and interface work before the first authentic slice |

## Rationale

One authoritative event stream makes the last explicit review inspectable. Complete evidence-set matching makes stale approval detectable without mutating the history when new data arrives. Typed relations preserve relational lineage and family-specific keys. A small local service is easier for the student to explain than a generalized revision framework.

## Consequences

Every selected row remains traceable to a concrete review event and retained alternatives. Selected demand/DF pairing cannot multiply rows through unselected revisions. Reads perform extra evidence queries, and equivalent new evidence still requires another review. A future importer needs an approved initial-selection workflow; it cannot infer human review from a successful import.

Later AnalysisRun must freeze actual candidate/decision IDs under ADR-0006. That model is not implemented by this decision. Weather and additional electricity families need later typed support/plans; no generic schema claims they already work. Source issue times/vintages remain unverified, and quality gate exceptions remain separately governed.

## Verification

Planned synthetic tests cover candidate/decision key constraints; typed pointer shapes and cross-key validation; immutable evidence boundaries; no-event/unresolved/excluded states; latest sequence; complete evidence snapshots; new equal/different candidate and issue staleness; succeeded-import eligibility; explicit conflict review; idempotent registration; atomic rollback; protected lineage; preserved old decisions; and zero-or-one selected demand/DF pairs per AuthorityHour. Existing DST tests continue unchanged except model discovery.

From prototype/: `python manage.py test gridforecast.tests.test_electricity gridforecast.tests.test_selection gridforecast.tests.test_import_identity gridforecast.tests.test_provenance gridforecast.tests.test_authority_spine --verbosity 2`. The new modules/functions do not exist yet and these checks have not been run for Task C.

[Concrete Task C plan](../../PHASE1_OBSERVATION_SELECTION_PLAN.md) · [AI activity log](../../../../AI_LOG.md)
