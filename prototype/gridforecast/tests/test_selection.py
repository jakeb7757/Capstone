"""Synthetic explicit-review, stale-evidence and join contracts (ADR-0024)."""

from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from gridforecast.models import DemandObservation, QualityIssue, SelectionDecision
from gridforecast.selection import current_selection, evidence_snapshot, record_decision
from gridforecast.tests.test_electricity import ElectricityFixtures


class SelectionTests(ElectricityFixtures):
    def decide(self, candidate=None, *, series=None, hour=None, outcome="selected", **overrides):
        series = series or self.demand_series
        hour = hour or self.hour
        fields = dict(
            series=series, authority_hour=hour, candidate=candidate, outcome=outcome,
            reviewed_evidence=evidence_snapshot(series=series, authority_hour=hour),
            reason="Synthetic explicit revision review", reviewer="Synthetic reviewer",
        )
        fields.update(overrides)
        return record_decision(**fields)

    def selected(self, *, series=None, hour=None):
        return current_selection(series=series or self.demand_series, authority_hour=hour or self.hour)

    def test_candidate_registration_does_not_select(self):
        self.register()
        self.assertEqual(self.selected(), (None, "no_decision"))
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_explicit_selection_records_complete_evidence(self):
        candidate = self.register()
        issue = self.issue()
        decision = self.decide(candidate)
        selected, reason = self.selected()
        self.assertEqual((selected.pk, reason), (candidate.pk, "selected"))
        self.assertEqual(decision.sequence, 1)
        self.assertEqual(decision.reviewed_evidence, {"candidate_ids": [candidate.pk], "quality_issue_ids": [issue.pk]})
        self.assertEqual(decision.demand_candidate_id, candidate.pk)
        self.assertIsNone(decision.forecast_candidate_id)

    def test_exclusion_and_unresolved_latest_events_never_fall_back(self):
        candidate = self.register()
        first = self.decide(candidate)
        for sequence, outcome in [(2, "excluded"), (3, "unresolved")]:
            event = self.decide(outcome=outcome)
            self.assertEqual(event.sequence, sequence)
            self.assertEqual(self.selected(), (None, outcome))
        first.refresh_from_db()
        self.assertEqual(first.demand_candidate_id, candidate.pk)
        self.assertEqual(SelectionDecision.objects.count(), 3)

    def test_new_conflicting_value_invalidates_selection_until_explicit_resolution(self):
        first = self.register(self.make_record("100"))
        original = self.decide(first)
        second = self.register(self.make_record("101"))
        self.assertEqual(self.selected(), (None, "stale_evidence"))
        self.assertEqual(QualityIssue.objects.get().code, "conflict")
        resolution = self.decide(second, reason="Synthetic second-source review; not historical vintage proof")
        self.assertEqual(self.selected()[0].pk, second.pk)
        self.assertEqual(resolution.sequence, 2)
        original.refresh_from_db()
        self.assertEqual(original.reviewed_evidence["candidate_ids"], [first.pk])
        original.full_clean()  # Historical evidence is not rewritten to today's set.
        self.assertEqual(DemandObservation.objects.count(), 2)

    def test_new_equivalent_evidence_also_requires_review(self):
        first = self.register(self.make_record("100"))
        self.decide(first)
        self.register(self.make_record("+00100.000"))
        self.assertEqual(QualityIssue.objects.count(), 0)
        self.assertEqual(self.selected(), (None, "stale_evidence"))
        self.decide(first)
        self.assertEqual(self.selected()[0].pk, first.pk)

    def test_new_key_scoped_issue_invalidates_selection(self):
        candidate = self.register()
        self.decide(candidate)
        self.issue(source_record=candidate.source_record)
        self.assertEqual(self.selected(), (None, "stale_evidence"))

    def test_other_keys_evidence_does_not_invalidate_selection(self):
        candidate = self.register()
        self.decide(candidate)
        self.register(hour=self.next_hour)
        self.issue(series=self.forecast_series)
        self.issue(hour=self.next_hour)
        self.assertEqual(self.selected()[0].pk, candidate.pk)

    def test_stale_incomplete_foreign_and_malformed_snapshots_are_rejected(self):
        candidate = self.register()
        snapshot = evidence_snapshot(series=self.demand_series, authority_hour=self.hour)
        self.issue()
        for bad in [snapshot, {}, {"candidate_ids": [candidate.pk], "quality_issue_ids": []},
                    {"candidate_ids": [candidate.pk, candidate.pk], "quality_issue_ids": []},
                    {"candidate_ids": [True], "quality_issue_ids": []},
                    {"candidate_ids": [candidate.pk], "quality_issue_ids": [999999]},
                    {"candidate_ids": [candidate.pk], "quality_issue_ids": [], "extra": []},
                    {"candidate_ids": [0], "quality_issue_ids": []}]:
            with self.subTest(snapshot=bad), self.assertRaises(ValidationError):
                self.decide(candidate, reviewed_evidence=bad)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_snapshot_ids_must_be_sorted_and_complete(self):
        first = self.register()
        second = self.register()
        with self.assertRaises(ValidationError):
            self.decide(first, reviewed_evidence={"candidate_ids": [second.pk, first.pk], "quality_issue_ids": []})
        self.decide(first)

    def test_wrong_family_hour_and_series_pointers_are_rejected(self):
        first = self.register()
        forecast = self.register(series=self.forecast_series)
        other_hour = self.register(hour=self.next_hour)
        other_series = self.register(series=self.other_series, hour=self.other_hour)
        for candidate in (forecast, other_hour, other_series):
            with self.subTest(candidate=candidate), self.assertRaises(ValidationError):
                self.decide(candidate)
        with self.assertRaises(ValidationError):
            self.decide(first, series=self.other_series, hour=self.hour)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_unreviewed_pointer_cannot_be_smuggled_into_model(self):
        candidate = self.register()
        decision = SelectionDecision(
            series=self.demand_series, authority_hour=self.hour, sequence=1, outcome="selected",
            demand_candidate=candidate, reviewed_evidence={"candidate_ids": [], "quality_issue_ids": []},
            reason="Synthetic", reviewer="Synthetic", decided_at=self.import_run.finished_at,
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_no_numeric_candidate_exists_for_missing_or_fractional_source(self):
        self.assertIsNone(self.register(self.make_record("1.5")))
        with self.assertRaises(ValidationError):
            self.decide()
        decision = self.decide(outcome="unresolved")
        self.assertEqual(len(decision.reviewed_evidence["quality_issue_ids"]), 1)
        self.assertEqual(self.selected(), (None, "unresolved"))

    def test_pending_failed_imports_cannot_be_selected_or_remain_current(self):
        candidate = self.register()
        self.decide(candidate)
        for status in ("failed", "pending"):
            self.import_run.status = status
            self.import_run.finished_at = None if status == "pending" else self.import_run.started_at
            self.import_run.full_clean()
            self.import_run.save()
            self.assertEqual(self.selected(), (None, "import_not_succeeded"))
            with self.assertRaises(ValidationError):
                self.decide(candidate)
        self.assertEqual(SelectionDecision.objects.count(), 1)

    def test_model_validation_requires_reason_reviewer_aware_time_and_immutability(self):
        candidate = self.register()
        for fields in (dict(reason=" "), dict(reviewer=" ")):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.decide(candidate, **fields)
        decision = self.decide(candidate)
        for field, value in [("reason", "Rewritten"), ("sequence", 9),
                             ("decided_at", decision.decided_at.replace(tzinfo=None)),
                             ("reviewed_evidence", {"candidate_ids": [], "quality_issue_ids": []})]:
            decision.refresh_from_db()
            setattr(decision, field, value)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                decision.full_clean()

    def test_database_enforces_sequence_choices_and_pointer_shape(self):
        candidate = self.register()
        forecast = self.register(series=self.forecast_series)
        decision = self.decide(candidate)
        for fields in [dict(sequence=0), dict(outcome="unknown"),
                       dict(demand_candidate=None), dict(forecast_candidate=forecast),
                       dict(outcome="excluded")]:
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SelectionDecision.objects.filter(pk=decision.pk).update(**fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SelectionDecision.objects.create(
                series=self.demand_series, authority_hour=self.hour, sequence=decision.sequence,
                outcome="unresolved", reviewed_evidence=decision.reviewed_evidence,
                reason="Synthetic duplicate sequence", reviewer="Synthetic", decided_at=decision.decided_at,
            )

    def test_sequence_order_not_backdated_timestamp_controls_current_state(self):
        candidate = self.register()
        first = self.decide(candidate)
        with patch("gridforecast.selection.timezone.now", return_value=first.decided_at - timedelta(days=1)):
            last = self.decide(outcome="excluded")
        self.assertLess(last.decided_at, first.decided_at)
        self.assertEqual(self.selected(), (None, "excluded"))

    def test_decision_write_failure_does_not_leave_a_partial_event_or_retry(self):
        candidate = self.register()
        with patch.object(SelectionDecision, "save", side_effect=IntegrityError("synthetic sequence collision")) as save:
            with self.assertRaises(IntegrityError):
                self.decide(candidate)
        self.assertEqual(save.call_count, 1)
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(self.selected(), (None, "no_decision"))

    def test_referenced_candidate_and_key_cannot_be_deleted(self):
        candidate = self.register()
        self.decide(candidate)
        for parent in (candidate, self.demand_series, self.hour):
            with self.subTest(parent=type(parent).__name__), self.assertRaises(ProtectedError):
                parent.delete()

    def test_supported_read_reloads_candidate_and_series_instances(self):
        candidate = self.register()
        candidate.value_mw = 999
        self.decide(candidate)
        self.assertEqual(self.selected()[0].value_mw, 100)
        series = type(self.demand_series).objects.get(pk=self.demand_series.pk)
        series.family = "published_forecast"
        selected, _ = current_selection(series=series, authority_hour=self.hour)
        self.assertEqual(selected.pk, candidate.pk)

    def test_selected_pairing_preserves_gaps_and_distinct_fallback_hours(self):
        # Both UTC hours convert to Central 01:00, with different offsets.
        local = [h.interval_start_utc.astimezone(self.swpp.operating_timezone) for h in (self.hour, self.next_hour)]
        self.assertEqual([value.hour for value in local], [1, 1])
        self.assertNotEqual(local[0].utcoffset(), local[1].utcoffset())
        record = self.make_record()
        demand = self.register(record)
        forecast = self.register(record, series=self.forecast_series)
        self.register(self.make_record("101"))
        self.decide(demand)
        self.decide(forecast, series=self.forecast_series)
        second = self.register(hour=self.next_hour)
        self.decide(second, hour=self.next_hour)
        pairs = []
        for hour in (self.hour, self.next_hour, self.other_hour):
            if hour.authority_id != self.swpp.pk:
                continue
            d, _ = self.selected(hour=hour)
            f, _ = self.selected(series=self.forecast_series, hour=hour)
            if d is not None and f is not None:
                pairs.append((hour.pk, d.pk, f.pk))
        self.assertEqual(pairs, [(self.hour.pk, demand.pk, forecast.pk)])
        self.assertEqual(self.selected(series=self.forecast_series, hour=self.next_hour), (None, "no_decision"))
        self.assertEqual(self.selected(hour=self.next_hour)[0].pk, second.pk)
