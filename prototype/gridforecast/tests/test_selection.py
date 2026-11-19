"""Synthetic explicit-review, stale-evidence and join contracts (ADR-0024)."""

from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from gridforecast.models import DemandObservation, QualityIssue, SelectionDecision, SeriesDefinition
from gridforecast.models.electricity import FUEL_GENERATION_SOURCE_FIELDS
from gridforecast.selection import current_selection, evidence_snapshot, record_decision
from gridforecast.tests.test_electricity import ElectricityFixtures


class SelectionTests(ElectricityFixtures):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.generation_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="aggregate_generation", product="NG", units="MW",
            description="Synthetic aggregate generation",
        )
        cls.fuel_series = {
            product: SeriesDefinition.objects.create(
                authority=cls.swpp, family="fuel_generation", product=product, units="MW",
                description="Synthetic generation by fuel",
            )
            for product in ("FUEL_NG", "FUEL_WND")
        }
        cls.total_interchange_series = SeriesDefinition.objects.create(
            authority=cls.swpp, family="total_interchange", product="TI", units="MW",
            description="Synthetic total interchange",
        )

    def generation(self, value="100", *, hour=None):
        return self.register(
            self.make_record(extra={"Net Generation (MW)": value}),
            series=self.generation_series, hour=hour, field="Net Generation (MW)",
        )

    def fuel(self, product, value, *, hour=None):
        field = FUEL_GENERATION_SOURCE_FIELDS[product][0]
        return self.register(
            self.make_record(extra={field: value}), series=self.fuel_series[product], hour=hour, field=field,
        )

    def total_interchange(self, value="-20", *, hour=None):
        field = "Total Interchange (MW)"
        return self.register(
            self.make_record(extra={field: value}), series=self.total_interchange_series, hour=hour, field=field,
        )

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

    def test_generation_pointer_is_protected_and_has_exact_database_shape(self):
        candidate = self.generation()
        demand = self.register()
        forecast = self.register(series=self.forecast_series)
        decision = self.decide(candidate, series=self.generation_series)
        self.assertEqual(decision.aggregate_generation_candidate_id, candidate.pk)
        self.assertEqual(self.selected(series=self.generation_series), (candidate, "selected"))
        for fields in ({"aggregate_generation_candidate": None}, {"demand_candidate": demand},
                       {"forecast_candidate": forecast}, {"outcome": "excluded"}, {"outcome": "unresolved"}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SelectionDecision.objects.filter(pk=decision.pk).update(**fields)
        with self.assertRaises(ProtectedError):
            candidate.delete()
        decision.aggregate_generation_candidate = self.generation()
        with self.assertRaises(ValidationError) as error:
            decision.full_clean()
        self.assertIn("aggregate_generation_candidate_id", error.exception.message_dict)

    def test_generation_rejects_foreign_family_hour_and_ineligible_imports(self):
        candidate = self.generation()
        for candidate_to_review, series in (
            (candidate, self.demand_series), (self.register(), self.generation_series),
            (self.generation(hour=self.next_hour), self.generation_series),
        ):
            with self.subTest(candidate=candidate_to_review, series=series), self.assertRaises(ValidationError):
                self.decide(candidate_to_review, series=series)
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.decide(candidate, series=self.generation_series)
        for status in ("pending", "failed"):
            self.import_run.status = status
            self.import_run.finished_at = None if status == "pending" else self.import_run.started_at
            self.import_run.save()
            with self.subTest(status=status):
                with self.assertRaises(ValidationError):
                    self.decide(candidate, series=self.generation_series)
                self.assertEqual(self.selected(series=self.generation_series), (None, "import_not_succeeded"))
        self.assertEqual(SelectionDecision.objects.count(), 1)

    def test_generation_requires_fresh_complete_review_and_uses_only_the_latest_event(self):
        series = self.generation_series
        first = self.generation()
        original = self.decide(first, series=series)
        self.generation("+100.0")
        self.assertEqual(QualityIssue.objects.count(), 0)
        self.assertEqual(self.selected(series=series), (None, "stale_evidence"))
        with self.assertRaises(ValidationError):
            self.decide(first, series=series, reviewed_evidence=original.reviewed_evidence)
        self.decide(first, series=series)
        self.issue(series=series)
        self.assertEqual(self.selected(series=series), (None, "stale_evidence"))
        for sequence, outcome in ((3, "excluded"), (4, "unresolved")):
            latest = self.decide(series=series, outcome=outcome)
            self.assertEqual((latest.sequence, latest.aggregate_generation_candidate_id), (sequence, None))
            self.assertEqual(self.selected(series=series), (None, outcome))
        original.refresh_from_db()
        self.assertEqual(original.aggregate_generation_candidate_id, first.pk)

    def test_fuel_pointer_is_protected_and_matches_the_reviewed_product_and_hour(self):
        gas = self.fuel("FUEL_NG", "0")
        wind = self.fuel("FUEL_WND", "-9")
        series = self.fuel_series["FUEL_NG"]
        for wrong in (wind, self.fuel("FUEL_NG", "0", hour=self.next_hour), self.generation()):
            with self.subTest(wrong=wrong), self.assertRaises(ValidationError):
                self.decide(wrong, series=series)
        self.assertFalse(SelectionDecision.objects.exists())
        event = self.decide(gas, series=series)
        self.assertEqual(event.fuel_generation_candidate_id, gas.pk)
        for fields in ({"fuel_generation_candidate": None}, {"aggregate_generation_candidate": self.generation()},
                       {"outcome": "excluded"}, {"outcome": "unresolved"}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SelectionDecision.objects.filter(pk=event.pk).update(**fields)
        with self.assertRaises(ProtectedError):
            gas.delete()
        event.fuel_generation_candidate = self.fuel("FUEL_NG", "0")
        with self.assertRaises(ValidationError) as error:
            event.full_clean()
        self.assertIn("fuel_generation_candidate_id", error.exception.message_dict)

    def test_fuel_evidence_invalidates_only_its_reviewed_key(self):
        gas, wind = self.fuel("FUEL_NG", "0"), self.fuel("FUEL_WND", "-9")
        gas_series, wind_series = self.fuel_series["FUEL_NG"], self.fuel_series["FUEL_WND"]
        gas_event = self.decide(gas, series=gas_series)
        self.decide(wind, series=wind_series)
        self.fuel("FUEL_NG", "+0.00")
        self.assertEqual(self.selected(series=gas_series), (None, "stale_evidence"))
        self.assertEqual(self.selected(series=wind_series), (wind, "selected"))
        with self.assertRaises(ValidationError):
            self.decide(gas, series=gas_series, reviewed_evidence=gas_event.reviewed_evidence)
        self.issue(series=wind_series)
        self.assertEqual(self.selected(series=wind_series), (None, "stale_evidence"))
        self.decide(wind, series=wind_series)
        for status in ("pending", "failed"):
            self.import_run.status = status
            self.import_run.finished_at = None if status == "pending" else self.import_run.started_at
            self.import_run.save()
            with self.subTest(status=status):
                with self.assertRaises(ValidationError):
                    self.decide(wind, series=wind_series)
                self.assertEqual(self.selected(series=wind_series), (None, "import_not_succeeded"))

    def test_total_interchange_pointer_shape_family_hour_and_protection(self):
        series = self.total_interchange_series
        candidate = self.total_interchange()
        zero = self.total_interchange("0", hour=self.next_hour)
        demand = self.register()
        for wrong, definition in ((demand, series), (zero, series), (candidate, self.demand_series)):
            with self.subTest(wrong=wrong, definition=definition), self.assertRaises(ValidationError):
                self.decide(wrong, series=definition)
        self.assertFalse(SelectionDecision.objects.exists())
        event = self.decide(candidate, series=series)
        zero_event = self.decide(zero, series=series, hour=self.next_hour)
        demand_event = self.decide(demand)
        self.assertEqual((event.total_interchange_candidate_id, candidate.value_mw), (candidate.pk, -20))
        self.assertEqual((zero_event.total_interchange_candidate_id, zero.value_mw), (zero.pk, 0))
        for decision, fields in (
            (event, {"total_interchange_candidate_id": None}),
            (event, {"outcome": "excluded"}),
            (event, {"outcome": "unresolved"}),
            (demand_event, {"total_interchange_candidate": candidate}),
        ):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SelectionDecision.objects.filter(pk=decision.pk).update(**fields)
        with self.assertRaises(ProtectedError):
            candidate.delete()
        event.total_interchange_candidate = self.total_interchange("-20")
        with self.assertRaises(ValidationError) as error:
            event.full_clean()
        self.assertIn("total_interchange_candidate_id", error.exception.message_dict)

    def test_total_interchange_selection_requires_current_evidence_and_succeeded_import(self):
        series = self.total_interchange_series
        candidate = self.total_interchange()
        first = self.decide(candidate, series=series)
        for status in ("pending", "failed"):
            self.import_run.status = status
            self.import_run.finished_at = None if status == "pending" else self.import_run.started_at
            self.import_run.save()
            with self.subTest(status=status):
                with self.assertRaises(ValidationError):
                    self.decide(candidate, series=series)
                self.assertEqual(self.selected(series=series), (None, "import_not_succeeded"))
        self.import_run.status = "succeeded"
        self.import_run.save()
        self.total_interchange("-20.0")
        self.assertFalse(QualityIssue.objects.exists())
        self.assertEqual(self.selected(series=series), (None, "stale_evidence"))
        with self.assertRaises(ValidationError):
            self.decide(candidate, series=series, reviewed_evidence=first.reviewed_evidence)
        self.decide(candidate, series=series)
        self.issue(series=series)
        self.assertEqual(self.selected(series=series), (None, "stale_evidence"))
        for outcome in ("excluded", "unresolved"):
            event = self.decide(series=series, outcome=outcome)
            self.assertIsNone(event.total_interchange_candidate_id)
            self.assertEqual(self.selected(series=series), (None, outcome))

    def bilateral(self, counterparty, value, *, hour=None):
        series, _ = SeriesDefinition.objects.get_or_create(
            authority=self.swpp, family="bilateral_interchange", product="BI", units="MW",
            counterparty_code=counterparty, defaults={"description": "Synthetic bilateral review"},
        )
        hour = hour or self.hour
        ending = hour.interval_start_utc + timedelta(hours=1)
        record = self.make_record(extra={
            "BA": "SWPP", "UTC time": ending.replace(tzinfo=None).isoformat(), counterparty: value,
        })
        return self.register(record, series=series, hour=hour, field=counterparty)

    def test_bilateral_pointer_is_protected_and_requires_the_same_counterparty_and_hour(self):
        candidate = self.bilateral("MISO", "-157")
        neighbor = self.bilateral("WAUW", "0")
        later = self.bilateral("MISO", "0", hour=self.next_hour)
        demand = self.register()
        for wrong in (neighbor, later, demand):
            with self.subTest(wrong=wrong), self.assertRaises(ValidationError):
                self.decide(wrong, series=candidate.series)
        self.assertFalse(SelectionDecision.objects.exists())

        event = self.decide(candidate, series=candidate.series)
        neighbor_event = self.decide(neighbor, series=neighbor.series)
        demand_event = self.decide(demand)
        self.assertEqual(event.bilateral_interchange_candidate_id, candidate.pk)
        self.assertEqual(neighbor_event.bilateral_interchange_candidate.value_mw, 0)
        for decision, fields in (
            (event, {"bilateral_interchange_candidate_id": None}),
            (event, {"outcome": "excluded"}),
            (event, {"outcome": "unresolved"}),
            (demand_event, {"bilateral_interchange_candidate": candidate}),
        ):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                SelectionDecision.objects.filter(pk=decision.pk).update(**fields)
        with self.assertRaises(ProtectedError):
            candidate.delete()
        event.bilateral_interchange_candidate = self.bilateral("MISO", "-157")
        with self.assertRaises(ValidationError) as error:
            event.full_clean()
        self.assertIn("bilateral_interchange_candidate_id", error.exception.message_dict)

    def test_bilateral_evidence_is_scoped_to_each_counterparty_and_requires_a_succeeded_import(self):
        miso = self.bilateral("MISO", "-157")
        wauw = self.bilateral("WAUW", "0")
        self.decide(miso, series=miso.series)
        self.decide(wauw, series=wauw.series)
        for status in ("pending", "failed"):
            self.import_run.status = status
            self.import_run.finished_at = None if status == "pending" else self.import_run.started_at
            self.import_run.save()
            with self.subTest(status=status):
                with self.assertRaises(ValidationError):
                    self.decide(miso, series=miso.series)
                self.assertEqual(self.selected(series=miso.series), (None, "import_not_succeeded"))
        self.import_run.status = "succeeded"
        self.import_run.save()

        self.bilateral("WAUW", "0.00")
        self.assertFalse(QualityIssue.objects.exists())
        self.assertEqual(self.selected(series=wauw.series), (None, "stale_evidence"))
        self.assertEqual(self.selected(series=miso.series), (miso, "selected"))
        self.issue(series=miso.series)
        self.assertEqual(self.selected(series=miso.series), (None, "stale_evidence"))
        event = self.decide(series=miso.series, outcome="unresolved")
        self.assertIsNone(event.bilateral_interchange_candidate_id)
        self.assertEqual(self.selected(series=miso.series), (None, "unresolved"))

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
