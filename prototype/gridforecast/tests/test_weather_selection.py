"""Weather review safeguards; synthetic approvals never authorize ordinary data."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from gridforecast import weather_selection as review
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import DEFAULT_DIRECTORY, START
from gridforecast.ingestion.noaa_import import import_slice
from gridforecast.ingestion.temperature import parse_temperature_tenths
from gridforecast.models import (
    Authority, AuthorityHour, ImportRun, SelectionDecision, SourceArtifact,
    SourceRecord, SourceRetrieval, WeatherObservation, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.tests.test_noaa_import import Fixtures


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class WeatherPolicyTests(SimpleTestCase):
    def raw(self, **overrides):
        raw = {"temperature": "0.0", "temperature_Report_Type": "FM15",
               "temperature_Quality_Code": "", "temperature_Measurement_Code": ""}
        raw.update(overrides)
        return raw

    def ranked(self, pk=1, **changes):
        value = {"id": pk, "observed_at_utc": "2025-07-07T00:30:00Z", "report_type": "FM15",
                 "source_code": "343", "source_station_id": "synthetic", "parent_record": 2,
                 "locator": "synthetic:2", "raw_temperature_fields": {"temperature": "0.0", "quality_code": "", "measurement_code": ""},
                 "diagnostics": {"reasons": []}, "import": {"status": "succeeded", "configuration_sha256": "a" * 64,
                 "configuration": {"parent_sha256": "b" * 64}}}
        value.update(changes)
        return value

    def test_zero_negative_limits_and_allowed_codes(self):
        for temperature in ("0", "-0.0", "-90", "60.00", "-1.2"):
            for report in ("FM15", "FM16"):
                for qc in ("", "1", "5"):
                    with self.subTest(temperature=temperature, report=report, qc=qc):
                        result = review.quality_diagnostics(self.raw(temperature=temperature,
                            temperature_Report_Type=report, temperature_Quality_Code=qc))
                        self.assertEqual(result["reasons"], [])
                        self.assertEqual(result["unflagged_qc"], qc == "")

    def test_numeric_categories_remain_distinct_from_physical_range(self):
        for token, reason in (("", "numeric_missing"), ("bad", "numeric_invalid_numeric"),
                ("21.71", "numeric_unsupported_precision"), ("922337203685477580.8", "numeric_out_of_range"),
                ("60.1", "physical_range"), ("-90.1", "physical_range")):
            with self.subTest(token=token):
                self.assertEqual(review.quality_diagnostics(self.raw(temperature=token))["reasons"], [reason])

    def test_multiple_rejection_reasons_and_no_code_trimming(self):
        result = review.quality_diagnostics(self.raw(temperature="bad", temperature_Report_Type="FM12",
            temperature_Quality_Code=" 5", temperature_Measurement_Code="E"))
        self.assertEqual(result["reasons"], ["numeric_invalid_numeric", "report_type", "quality_code", "measurement_code"])
        for code in ("1", "5", "6", "7", "8", "E"):
            self.assertIn("measurement_code", review.quality_diagnostics(self.raw(temperature_Measurement_Code=code))["reasons"])
        self.assertIn("quality_code", review.quality_diagnostics(self.raw(temperature_Quality_Code="unknown"))["reasons"])

    def test_latest_point_precedes_report_type_preference(self):
        a = self.ranked(1, report_type="FM16")
        b = self.ranked(2, observed_at_utc="2025-07-07T00:31:00Z")
        self.assertEqual(review.ranked_proposal([a, b])[3], 2)

    def test_fm16_then_greater_lexical_source_then_numeric_parent_row(self):
        cases = [
            (self.ranked(1), self.ranked(2, report_type="FM16")),
            (self.ranked(1), self.ranked(2, source_code="999")),
            (self.ranked(1, parent_record=9), self.ranked(2, parent_record=10)),
        ]
        for a, b in cases:
            self.assertEqual(review.ranked_proposal([b, a])[3], 2)

    def test_equal_duplicates_retained_but_raw_conflict_blocks_before_filtering(self):
        a, b = self.ranked(1), self.ranked(2)
        self.assertEqual(review.ranked_proposal([a, b])[3], 2)
        for field, replacement in (("temperature", "0.00"), ("quality_code", "7"), ("measurement_code", "E")):
            changed = deepcopy(b)
            changed["raw_temperature_fields"][field] = replacement
            changed["diagnostics"]["reasons"] = ["quality_code"]
            conflict, blockers, outcome, selected = review.ranked_proposal([a, changed])
            self.assertEqual(len(conflict), 1)
            self.assertIn("conflicting_raw_identity", blockers)
            self.assertEqual((outcome, selected), ("unresolved", None))

    def test_rejected_latest_report_does_not_displace_usable_point(self):
        a = self.ranked(1)
        b = self.ranked(2, observed_at_utc="2025-07-07T00:59:00Z", diagnostics={"reasons": ["quality_code"]})
        self.assertEqual(review.ranked_proposal([a, b])[3], 1)
        self.assertEqual(review.ranked_proposal([b])[2:], ("excluded", None))
        self.assertEqual(review.ranked_proposal([])[2:], ("excluded", None))

    def test_pending_or_failed_alternative_blocks_even_when_rejected(self):
        for status in ("pending", "failed"):
            b = self.ranked(2, observed_at_utc="2025-07-07T00:59:00Z",
                diagnostics={"reasons": ["report_type"]}, **{"import": {"status": status}})
            self.assertIn("import_not_succeeded", review.ranked_proposal([self.ranked(), b])[1])


class WeatherReviewTests(Fixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.build()
        self.run_import()
        authority = Authority.objects.create(code="SWPP", name="Synthetic review fixture", operating_clock="America/Chicago")
        AuthorityHour.objects.bulk_create([AuthorityHour(authority=authority, interval_start_utc=START+timedelta(hours=i)) for i in range(168)])
        self.path = self.directory / "review.json"
        self.station = WeatherStation.objects.get(ghcnh_id="USW00013967")

    def snapshot(self):
        return review._snapshot(self.package)

    def evidence(self, instant=START, station=None):
        return review.evidence_snapshot(station=station or self.station, interval_start_utc=instant, directory=self.package)

    def export(self):
        return review.export_review(self.path, directory=self.package)

    def apply(self, **overrides):
        options = {"reviewed_sha256": sha(self.path), "reviewer": "Synthetic test reviewer", "reason": "Synthetic evidence review", "directory": self.package}
        options.update(overrides)
        return review.apply_review(self.path, **options)

    def event(self, evidence=None, **overrides):
        evidence = evidence or self.evidence()
        fields = {"station": self.station, "interval_start_utc": START, "sequence": 1,
            "outcome": evidence["proposed_outcome"], "candidate_id": evidence["proposed_candidate_id"],
            "reviewed_evidence": evidence, "evidence_sha256": configuration_identity(evidence)[1],
            "reviewer": "Synthetic model review", "reason": "Synthetic model test", "decided_at": timezone.now()}
        if "candidate" in overrides:
            fields.pop("candidate_id")
        fields.update(overrides)
        return WeatherSelectionDecision(**fields)

    def extra(self, *, raw_updates=None, status="succeeded", parent_record=None):
        """Clearly synthetic later import evidence; no ordinary/source file changes."""
        old = WeatherObservation.objects.filter(station=self.station).first()
        config = deepcopy(old.source_record.import_run.configuration)
        config["record_manifest_sha256"] = "f" * 64
        artifact = old.source_record.import_run.artifact
        run = ImportRun.objects.create(artifact=artifact, parser_name="noaa-ghcnh-station-slice", parser_version="1",
            configuration=config, configuration_sha256=configuration_identity(config)[1], status=status,
            started_at=timezone.now(), finished_at=timezone.now() if status != "pending" else None, record_count=1)
        raw = deepcopy(old.source_record.raw_payload)
        raw.update(raw_updates or {})
        loc = deepcopy(old.source_record.original_locator)
        if parent_record is not None:
            loc["parent_record"] = str(parent_record)
        record = SourceRecord.objects.create(import_run=run,
            locator=f"ghcnh-psv-v1:{self.station.ghcnh_id}:2025:parent-record:{loc['parent_record']}", raw_payload=raw, original_locator=loc)
        instant = datetime(*(int(raw[k]) for k in ("Year", "Month", "Day", "Hour", "Minute")), tzinfo=UTC)
        candidate = WeatherObservation(station=self.station, source_record=record, observed_at_utc=instant,
            report_type=raw["temperature_Report_Type"], source_code=raw["temperature_Source_Code"],
            source_station_id=raw["temperature_Source_Station_ID"], temperature_tenths_c=parse_temperature_tenths(raw["temperature"])[0])
        candidate.full_clean()
        candidate.save()
        return candidate

    def test_export_is_read_only_deterministic_and_preserves_missing_slots(self):
        before = {m.__name__: m.objects.count() for m in (ImportRun, SourceRecord, WeatherObservation, WeatherSelectionDecision, SelectionDecision)}
        with CaptureQueriesContext(connection) as queries:
            result = self.export()
        self.assertFalse(any(q["sql"].lstrip().split()[0].upper() in ("INSERT", "UPDATE", "DELETE") for q in queries))
        self.assertEqual(result, self.export())
        self.assertEqual(result["summary"]["candidate_count"], 6)

        self.assertEqual(result["summary"]["proposed_selected"], 3)
        self.assertEqual(result["summary"]["proposed_excluded"], 501)
        self.assertEqual(result["summary"]["annual_monthly_gates"], "not_evaluated")
        self.assertEqual(before, {m.__name__: m.objects.count() for m in (ImportRun, SourceRecord, WeatherObservation, WeatherSelectionDecision, SelectionDecision)})
        self.path.write_bytes(b"different")
        with self.assertRaises(review.WeatherSelectionError):
            self.export()

    def test_verified_package_metadata_produces_same_live_review_snapshot(self):
        fully_verified = self.snapshot()
        with patch("gridforecast.ingestion.noaa_psv.psv_records",
                   side_effect=AssertionError("Prepared verification must not parse PSV rows")):
            self.assertEqual(review._snapshot(self.package, verify_source_rows=False), fully_verified)

    def test_model_validates_digest_membership_station_hour_and_immutability(self):
        evidence = self.evidence()
        event = self.event(evidence)
        event.full_clean()
        event.save()
        event.reason = "changed"
        with self.assertRaises(ValidationError): event.full_clean()
        cases = ({"evidence_sha256": "0" * 64}, {"reviewed_evidence": {}},
                 {"interval_start_utc": START + timedelta(minutes=1)}, {"interval_start_utc": START.replace(tzinfo=None)},
                 {"candidate": WeatherObservation.objects.exclude(station=self.station).first()}, {"reviewer": " "})
        for changes in cases:
            with self.subTest(changes=changes):
                invalid = self.event(evidence, sequence=2, **changes)
                with self.assertRaises(ValidationError): invalid.full_clean()
        with self.assertRaises(ProtectedError): event.candidate.delete()

    def test_database_constraints_reject_duplicate_sequence_outcome_and_pointer_shapes(self):
        evidence = self.evidence()
        self.event(evidence).save()
        cases = ({}, {"sequence": 0}, {"sequence": 2, "outcome": "unknown"},
                 {"sequence": 2, "candidate": None}, {"sequence": 2, "outcome": "excluded"},
                 {"sequence": 2, "outcome": "unresolved"})
        for changes in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.event(evidence, **changes).save()

    def test_service_selected_excluded_unresolved_and_no_decision(self):
        args = {"station": self.station, "interval_start_utc": START, "directory": self.package}
        self.assertEqual(review.current_selection(**args), (None, "no_decision"))
        evidence = self.evidence()
        candidate = WeatherObservation.objects.get(pk=evidence["proposed_candidate_id"])
        event = review.record_decision(**args, reviewed_evidence=evidence, outcome="selected", candidate=candidate,
            reviewer="Synthetic service", reason="Synthetic ranked choice")
        self.assertEqual(review.current_selection(**args), (candidate, "selected"))
        review.record_decision(**args, reviewed_evidence=evidence, outcome="unresolved",
            reviewer="Synthetic service", reason="Explicit synthetic unresolved review")
        self.assertEqual(review.current_selection(**args), (None, "unresolved"))
        event.refresh_from_db()
        event.full_clean()  # Later history does not invalidate immutable evidence.
        args["interval_start_utc"] += timedelta(hours=1)
        review.record_decision(**args, reviewed_evidence=self.evidence(START+timedelta(hours=1)), outcome="excluded",
            reviewer="Synthetic service", reason="Explicit missing-report review")
        self.assertEqual(review.current_selection(**args), (None, "excluded"))

    def test_service_rejects_wrong_candidate_stale_snapshot_or_exclusion_override(self):
        evidence = self.evidence()
        common = {"station": self.station, "interval_start_utc": START, "directory": self.package,
                  "reviewer": "Synthetic", "reason": "Synthetic"}
        for changes in ({"outcome": "excluded"}, {"outcome": "selected", "candidate": WeatherObservation.objects.exclude(station=self.station).first()},
                        {"outcome": "selected", "reviewed_evidence": {}}):
            options = {"outcome": "selected", "reviewed_evidence": evidence}
            options.update(changes)
            with self.assertRaises(review.WeatherSelectionError): review.record_decision(**common, **options)
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

    def test_apply_all_504_and_replay_preserve_every_event_and_existing_rows(self):
        self.export()
        original = {m.__name__: list(m.objects.order_by("pk").values()) for m in (SourceRecord, ImportRun, WeatherObservation, SelectionDecision)}
        first = self.apply()
        events = list(WeatherSelectionDecision.objects.order_by("pk").values())
        self.assertEqual(first["created_decisions"], 504)
        self.assertEqual(WeatherSelectionDecision.objects.filter(outcome="selected").count(), 3)
        self.assertTrue(self.apply()["reused"])
        self.assertEqual(events, list(WeatherSelectionDecision.objects.order_by("pk").values()))
        self.assertEqual(original, {m.__name__: list(m.objects.order_by("pk").values()) for m in (SourceRecord, ImportRun, WeatherObservation, SelectionDecision)})

    def test_reexport_allows_review_after_prior_unresolved_event(self):
        evidence = self.evidence()
        review.record_decision(station=self.station, interval_start_utc=START, directory=self.package,
            reviewed_evidence=evidence, outcome="unresolved", reviewer="Synthetic", reason="Earlier review")
        self.export()
        self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(), 505)
        self.assertTrue(self.apply()["reused"])
        self.assertEqual(WeatherSelectionDecision.objects.filter(station=self.station, interval_start_utc=START).latest("sequence").sequence, 2)

    def test_equal_new_candidate_stales_existing_review_and_old_report(self):
        self.export()
        evidence = self.evidence()
        review.record_decision(station=self.station, interval_start_utc=START, directory=self.package,
            reviewed_evidence=evidence, outcome="selected", candidate=WeatherObservation.objects.get(pk=evidence["proposed_candidate_id"]),
            reviewer="Synthetic", reason="Original review")
        self.extra()
        self.assertEqual(review.current_selection(station=self.station, interval_start_utc=START, directory=self.package), (None, "stale_evidence"))
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(), 1)

    def test_conflict_in_rejected_alternative_blocks_complete_batch(self):
        self.extra(raw_updates={"temperature_Quality_Code": "7"})
        result = self.export()
        self.assertEqual(result["summary"]["conflicting_keys"], 1)
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

    def test_failed_and_pending_extra_imports_are_retained_and_block_apply(self):
        extra = self.extra(status="pending")
        result = self.export()
        self.assertEqual(result["summary"]["candidate_count"], 7)
        self.assertGreater(result["summary"]["blocked_slots"], 0)
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        ImportRun.objects.filter(pk=extra.source_record.import_run_id).update(status="failed", finished_at=timezone.now())
        self.assertGreater(self.snapshot()["summary"]["blocked_slots"], 0)

    def test_next_hour_point_is_not_rounded_back(self):
        self.extra(raw_updates={"Hour": "01", "Minute": "00", "DATE": "2025-07-07T01:00:00"}, parent_record=42)
        first, second = self.evidence(), self.evidence(START+timedelta(hours=1))
        self.assertEqual(len(first["candidates"]), 2)
        self.assertEqual(len(second["candidates"]), 1)
        self.assertEqual(second["candidates"][0]["observed_at_utc"], "2025-07-07T01:00:00Z")
        for instant in (START.replace(tzinfo=None), START+timedelta(minutes=1)):
            with self.assertRaises(review.WeatherSelectionError): self.evidence(instant)

    def test_missing_spine_blocks_instead_of_inventing_hours(self):
        AuthorityHour.objects.filter(interval_start_utc=START).update(interval_start_utc=START-timedelta(hours=1))
        result = self.export()
        self.assertEqual(result["summary"]["blocked_slots"], 3)
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(AuthorityHour.objects.count(), 168)

    def test_package_payload_locator_membership_and_artifact_corruption_stop_export(self):
        original = WeatherObservation.objects.filter(station=self.station).first().source_record
        bad = deepcopy(original.raw_payload)
        bad["Station_name"] = "unreviewed changed source text"
        SourceRecord.objects.filter(pk=original.pk).update(raw_payload=bad)
        with self.assertRaises(review.WeatherSelectionError): self.export()
        self.assertFalse(self.path.exists())

    def test_acquisition_evidence_corruption_stops_export(self):
        SourceRetrieval.objects.update(product="unreviewed changed product")
        with self.assertRaises(review.WeatherSelectionError): self.export()

    def test_locator_artifact_and_required_import_corruption_stop_export(self):
        record = WeatherObservation.objects.filter(station=self.station).first().source_record
        original = deepcopy(record.original_locator)
        bad = deepcopy(original)
        bad["parent_record"] = "9999"
        SourceRecord.objects.filter(pk=record.pk).update(original_locator=bad)
        with self.assertRaises(review.WeatherSelectionError): self.export()
        SourceRecord.objects.filter(pk=record.pk).update(original_locator=original)
        parent = SourceArtifact.objects.get(sha256=original["parent_sha256"])
        size = parent.byte_size
        SourceArtifact.objects.filter(pk=parent.pk).update(byte_size=size+1)
        with self.assertRaises(review.WeatherSelectionError): self.export()
        SourceArtifact.objects.filter(pk=parent.pk).update(byte_size=size)
        ImportRun.objects.filter(pk=record.import_run_id).update(record_count=9999)
        with self.assertRaises(review.WeatherSelectionError): self.export()

    def test_unsupported_extra_provenance_and_non_numeric_locator_stop_export(self):
        extra = self.extra()
        locator = deepcopy(extra.source_record.original_locator)
        locator["parent_record"] = "not-a-number"
        SourceRecord.objects.filter(pk=extra.source_record_id).update(original_locator=locator)
        with self.assertRaises(review.WeatherSelectionError): self.export()
        SourceRecord.objects.filter(pk=extra.source_record_id).update(original_locator=extra.source_record.original_locator)
        ImportRun.objects.filter(pk=extra.source_record.import_run_id).update(parser_name="unsupported")
        with self.assertRaises(review.WeatherSelectionError): self.export()

    def test_new_equal_evidence_stales_a_reviewed_missing_slot(self):
        instant = START+timedelta(hours=1)
        review.record_decision(station=self.station, interval_start_utc=instant, directory=self.package,
            reviewed_evidence=self.evidence(instant), outcome="excluded", reviewer="Synthetic", reason="Missing station reports")
        self.extra(raw_updates={"Hour":"01", "DATE":"2025-07-07T01:00:00"}, parent_record=42)
        self.assertEqual(review.current_selection(station=self.station, interval_start_utc=instant, directory=self.package), (None,"stale_evidence"))

    def test_lost_candidate_cannot_be_hidden_by_candidate_only_query(self):
        # A synthetic later source row without a candidate must block review too.
        extra = self.extra()
        SourceRecord.objects.create(import_run=extra.source_record.import_run, locator="synthetic-lost-candidate",
            raw_payload={}, original_locator={})
        with self.assertRaises(review.WeatherSelectionError): self.export()

    def test_pending_scoped_import_without_candidates_is_not_hidden(self):
        old = WeatherObservation.objects.filter(station=self.station).first().source_record.import_run
        config = deepcopy(old.configuration)
        config["record_manifest_sha256"] = "f" * 64
        ImportRun.objects.create(artifact=old.artifact, parser_name=old.parser_name, parser_version=old.parser_version,
            configuration=config, configuration_sha256=configuration_identity(config)[1], started_at=timezone.now())
        self.assertEqual(self.export()["summary"]["blocked_slots"],168)
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(),0)

    def test_invalid_report_trees_digests_metadata_and_json_rejected(self):
        self.export()
        original = json.loads(self.path.read_bytes())
        for modify in (lambda r:r.update(extra="unexpected"), lambda r:r.update(schema_version="other"),
                       lambda r:r["scope"].update(authority="ERCO"), lambda r:r["entries"].pop(),
                       lambda r:r["entries"][0].update(decision_count=True),
                       lambda r:r["entries"][0]["evidence"]["candidates"][0].update(temperature_tenths_c=278.5)):
            report = deepcopy(original)
            modify(report)
            self.path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(review.WeatherSelectionError): self.apply()
        for text in ('{"schema_version":"a","schema_version":"b"}', '{"x":NaN}', '[]'):
            self.path.write_text(text, encoding="utf-8")
            with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.path.write_text(json.dumps(original), encoding="utf-8")
        for changes in ({"reviewed_sha256":"a"*64}, {"reviewed_sha256":None}, {"reviewer":" "}, {"reason":None}):
            with self.assertRaises(review.WeatherSelectionError): self.apply(**changes)
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

    def test_later_slot_failure_rolls_back_the_entire_batch(self):
        self.export()
        append = review._append
        calls = 0
        def fail_later(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 4:
                raise review.WeatherSelectionError("Synthetic later write failure")
            return append(*args, **kwargs)
        with patch.object(review, "_append", side_effect=fail_later):
            with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)

    def test_changed_evidence_during_apply_rolls_back_reviews_and_mutation(self):
        self.export()
        append = review._append
        original = WeatherObservation.objects.filter(station=self.station).first().source_record
        payload = deepcopy(original.raw_payload)
        def change_after_append(*args, **kwargs):
            event = append(*args, **kwargs)
            if event.station_id == self.station.pk:
                changed = deepcopy(payload)
                changed["Station_name"] = "Synthetic concurrent evidence change"
                SourceRecord.objects.filter(pk=original.pk).update(raw_payload=changed)
            return event
        with patch.object(review,"_append",side_effect=change_after_append):
            with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(),0)
        original.refresh_from_db()
        self.assertEqual(original.raw_payload,payload)

    def test_partial_replay_and_wrong_reviewer_do_not_repair_or_append(self):
        self.export()
        data = json.loads(self.path.read_bytes())
        evidence = data["entries"][0]["evidence"]
        with transaction.atomic():
            review._append(evidence, outcome=evidence["proposed_outcome"], candidate_id=evidence["proposed_candidate_id"],
                reviewer="Synthetic test reviewer", reason="Synthetic evidence review", report_sha256=sha(self.path))
        with self.assertRaises(review.WeatherSelectionError): self.apply()
        self.assertEqual(WeatherSelectionDecision.objects.count(), 1)
        with self.assertRaises(review.WeatherSelectionError): self.apply(reviewer="Other synthetic reviewer")

    def test_commands_validate_options_and_report_success_without_importing(self):
        output = io.StringIO()
        call_command("review_weather_selection", export=str(self.path), package_dir=str(self.package), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["summary"]["expected_station_hours"], 504)
        with self.assertRaises(CommandError):
            call_command("review_weather_selection", export=str(self.path), reviewer="Synthetic", stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command("review_weather_selection", apply=str(self.path), stdout=io.StringIO())


class MissingStationWeatherReviewTests(Fixtures, TransactionTestCase):
    def test_empty_first_station_preserves_other_station_candidates_and_all_slots(self):
        self.make_inputs({"KOKC": []})
        self.build()
        self.run_import()
        authority = Authority.objects.create(code="SWPP", name="Synthetic missing station", operating_clock="America/Chicago")
        AuthorityHour.objects.bulk_create([AuthorityHour(authority=authority,interval_start_utc=START+timedelta(hours=i)) for i in range(168)])
        report = review._snapshot(self.package)
        self.assertEqual(report["summary"]["proposed_selected"],2)
        self.assertEqual(report["summary"]["proposed_excluded"],502)
        self.assertEqual(report["summary"]["blocked_slots"],0)
        self.assertTrue(all(e["evidence"]["proposed_outcome"]=="excluded" for e in report["entries"] if e["icao"]=="KOKC"))


class AuthenticWeatherReviewTests(TransactionTestCase):
    def test_saved_package_to_504_review_events_anchor_and_replay(self):
        """Authentic records, synthetic test approval, isolated test database only."""
        import_slice(settings.BASE_DIR / DEFAULT_DIRECTORY, base_dir=settings.BASE_DIR)
        authority = Authority.objects.create(code="SWPP", name="SWPP test spine", operating_clock="America/Chicago")
        AuthorityHour.objects.bulk_create([AuthorityHour(authority=authority, interval_start_utc=START+timedelta(hours=i)) for i in range(168)])
        with tempfile.TemporaryDirectory(prefix="gridforecast-weather-authentic-") as directory:
            path = Path(directory) / "review.json"
            result = review.export_review(path)
            self.assertEqual(result["summary"]["candidate_count"], 769)
            self.assertEqual(result["summary"]["usable_report_count"], 600)
            self.assertEqual(result["summary"]["proposed_selected"], 504)
            self.assertEqual(result["summary"]["blocked_slots"], 0)
            self.assertEqual(result["summary"]["rejection_reasons"], {"report_type":168, "quality_code":1})
            data = json.loads(path.read_bytes())
            expected = {"KOKC": (278, "2025-07-07T00:52:00Z",7026),
                        "KICT": (228, "2025-07-07T00:53:00Z",6869), "KOMA": (278,"2025-07-07T00:52:00Z",6616)}
            for entry in data["entries"]:
                e = entry["evidence"]
                if e["interval_start_utc"] == "2025-07-07T00:00:00Z":
                    c = next(c for c in e["candidates"] if c["id"] == e["proposed_candidate_id"])
                    self.assertEqual((c["temperature_tenths_c"],c["observed_at_utc"],c["parent_record"]),expected[entry["icao"]])
            review.apply_review(path, reviewed_sha256=result["sha256"], reviewer="Synthetic authentic test", reason="Isolated test approval")
            events = list(WeatherSelectionDecision.objects.order_by("pk").values())
            replay = review.apply_review(path, reviewed_sha256=result["sha256"], reviewer="Synthetic authentic test", reason="Isolated test approval")
            self.assertTrue(replay["reused"])
            self.assertEqual(events, list(WeatherSelectionDecision.objects.order_by("pk").values()))
            self.assertEqual(WeatherSelectionDecision.objects.count(), 504)
