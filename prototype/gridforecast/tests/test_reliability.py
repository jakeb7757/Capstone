"""Approved ADR-0037: exact arithmetic, selection masks and frozen run lifecycle.

Synthetic service fixtures mock only W3's verified-current-run boundary. The
separate authentic test exercises the real EIA/NOAA/review/proxy path offline.
"""

from copy import deepcopy
from datetime import timedelta
from fractions import Fraction
import csv
import gzip
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from gridforecast import initial_selection, reliability, weather_proxies, weather_selection
from gridforecast.ingestion import eia_import, noaa_import
from gridforecast.ingestion.eia_csv import DEFAULT_DIRECTORY as EIA_DIRECTORY, END, SCOPE, START
from gridforecast.ingestion.electricity import register_candidate
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import DEFAULT_DIRECTORY as NOAA_DIRECTORY
from gridforecast.models import (
    AnalysisRun, Authority, AuthorityHour, AuthorityWeatherHour, DemandObservation,
    ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision, SeriesDefinition,
    SourceArtifact, SourceRecord, SourceRetrieval, WeatherProxyDefinition, WeatherProxyRun,
)
from gridforecast.selection import evidence_snapshot, record_decision


class ExactMetricTests(SimpleTestCase):
    def test_hand_calculated_example_and_error_sign(self):
        self.assertEqual(reliability.paired_error(100, 110), (10, 10))
        self.assertEqual(reliability.paired_error(200, 190), (-10, 10))
        result = reliability.summarize_pairs([(100, 110), (200, 190)])
        self.assertEqual(result, {"count": 2, "error_sum_mw": 0, "absolute_error_sum_mw": 20,
            "absolute_actual_sum_mw": 300, "mae_mw": {"numerator": 20, "denominator": 2},
            "bias_mw": {"numerator": 0, "denominator": 2},
            "wape_percent": {"numerator": 2000, "denominator": 300}, "metric_reason": "", "wape_reason": ""})

    def test_empty_sample_and_nonempty_zero_denominator_are_distinct(self):
        empty = reliability.summarize_pairs([])
        self.assertEqual(empty["metric_reason"], "no_eligible_pairs")
        self.assertIsNone(empty["mae_mw"])
        zero = reliability.summarize_pairs([(0, 10), (0, -10)])
        self.assertEqual(zero["mae_mw"], {"numerator": 20, "denominator": 2})
        self.assertEqual(zero["bias_mw"], {"numerator": 0, "denominator": 2})
        self.assertIsNone(zero["wape_percent"])
        self.assertEqual(zero["wape_reason"], "zero_actual_denominator")

    def test_signed_actuals_and_real_zero_metrics_are_preserved(self):
        result = reliability.summarize_pairs([(-100, -100), (100, 100)])
        self.assertEqual(result["absolute_actual_sum_mw"], 200)
        self.assertEqual(result["wape_percent"], {"numerator": 0, "denominator": 200})
        self.assertEqual(result["mae_mw"], {"numerator": 0, "denominator": 2})

    def test_exact_thirds_and_extreme_integer_sums(self):
        result = reliability.summarize_pairs([(1, 2), (1, 1), (1, 1)])
        self.assertEqual(Fraction(**result["mae_mw"]), Fraction(1, 3))
        extreme = reliability.summarize_pairs([(-(2**63), 2**63 - 1)] * 3)
        self.assertEqual(extreme["absolute_error_sum_mw"], 3 * (2**64 - 1))

    def test_non_integer_inputs_are_not_coerced(self):
        for value in (True, False, 1.0, "1", None):
            with self.subTest(value=value), self.assertRaises(reliability.AnalysisError):
                reliability.paired_error(value, 1)


class SyntheticInputs:
    approve = True

    def setUp(self):
        super().setUp()
        self.authority = Authority.objects.create(code="SWPP", name="Synthetic reliability", operating_clock="America/Chicago")
        self.hours = AuthorityHour.objects.bulk_create([
            AuthorityHour(authority=self.authority, interval_start_utc=START + timedelta(hours=i)) for i in range(168)])
        self.artifact = SourceArtifact.objects.create(sha256="a" * 64, byte_size=123)
        now = timezone.now()
        config = {"fixture": "synthetic-reliability"}
        self.import_run = ImportRun.objects.create(artifact=self.artifact, parser_name="synthetic", parser_version="1",
            configuration=config, configuration_sha256=configuration_identity(config)[1], status="succeeded",
            started_at=now, finished_at=now, record_count=168)
        self.records = SourceRecord.objects.bulk_create([
            SourceRecord(import_run=self.import_run, locator=f"synthetic:{i}", original_locator={"row": str(i)},
                         raw_payload={"D": str(100 + i), "DF": str(110 + i)}) for i in range(168)])
        self.series, self.candidates = {}, {}
        for product, family, model in reliability.PRODUCTS:
            series = SeriesDefinition.objects.create(authority=self.authority, product=product, family=family,
                                                      units="MW", description="Synthetic reliability input")
            self.series[product] = series
            self.candidates[product] = model.objects.bulk_create([
                model(series=series, authority_hour=h, source_record=r, source_value_field=product,
                      value_mw=(100 if product == "D" else 110) + i)
                for i, (h, r) in enumerate(zip(self.hours, self.records, strict=True))])
            if self.approve:
                SelectionDecision.objects.bulk_create([
                    SelectionDecision(series=series, authority_hour=h, sequence=1, outcome="selected",
                        **{("demand_candidate" if product == "D" else "forecast_candidate"): c},
                        reviewed_evidence={"candidate_ids": [c.pk], "quality_issue_ids": []},
                        reviewer="Synthetic fixture", reason="Isolated test evidence", decided_at=now)
                    for h, c in zip(self.hours, self.candidates[product], strict=True)])
        config = {"scope": dict(SCOPE), "version": "synthetic", "primary_count": 3, "minimum_stations": 2}
        definition = WeatherProxyDefinition.objects.create(authority=self.authority, version="synthetic", start_utc=START,
            end_utc=END, primary_count=3, minimum_stations=2, configuration=config,
            configuration_sha256=configuration_identity(config)[1])
        inputs = {"scope": dict(SCOPE), "definition_id": definition.pk,
                  "definition_sha256": definition.configuration_sha256, "algorithm_version": "synthetic"}
        self.weather_run = WeatherProxyRun.objects.create(definition=definition, input_evidence=inputs,
            input_sha256=configuration_identity(inputs)[1], algorithm_version="synthetic", created_at=now,
            summary={"fixture": "W3 verification mocked in synthetic tests"})
        AuthorityWeatherHour.objects.bulk_create([
            AuthorityWeatherHour(run=self.weather_run, authority_hour=h, contributor_count=i % 4,
                temperature_numerator=(0 if i % 4 == 2 else -300) if i % 4 >= 2 else None,
                temperature_denominator=10 * (i % 4) if i % 4 >= 2 else None,
                exclusion_reason="" if i % 4 >= 2 else "insufficient_primaries") for i, h in enumerate(self.hours)])
        verifier = patch("gridforecast.reliability.current_weather_proxy_run", return_value=(self.weather_run, "current"))
        self.verify_weather = verifier.start()
        self.addCleanup(verifier.stop)

    def new_run(self):
        authority, weather_run, inputs = reliability.gather_inputs()
        config, results = reliability.analysis_configuration(), reliability.calculate_results(inputs)
        return AnalysisRun(authority=authority, weather_proxy_run=weather_run, start_utc=START, end_utc=END,
            algorithm_version=reliability.ALGORITHM, configuration=config, configuration_sha256=configuration_identity(config)[1],
            input_evidence=inputs, input_sha256=configuration_identity(inputs)[1], results=results,
            result_sha256=configuration_identity(results)[1], created_at=timezone.now())

    def decide(self, product="D", index=0, *, outcome="selected", candidate=None):
        return record_decision(series=self.series[product], authority_hour=self.hours[index], outcome=outcome,
            candidate=(candidate or self.candidates[product][index]) if outcome == "selected" else None,
            reviewed_evidence=evidence_snapshot(series=self.series[product], authority_hour=self.hours[index]),
            reviewer="Synthetic later reviewer", reason="Isolated test re-review")

    def issue(self, *, product="D", index=0, code="anomaly", source_record=None):
        return QualityIssue.objects.create(series=self.series[product], authority_hour=self.hours[index],
            code=code, source_record=source_record, message="Synthetic quality evidence", created_at=timezone.now())

    def alternative(self, value="100"):
        record = SourceRecord.objects.create(import_run=self.import_run, locator="synthetic:alternative:" + value,
                                            original_locator={"row": "alternative"}, raw_payload={"D": value})
        return register_candidate(series=self.series["D"], authority_hour=self.hours[0], source_record=record, source_value_field="D")

    def old_tables(self):
        return {m.__name__: list(m.objects.order_by("pk").values())
                for m in apps.get_app_config("gridforecast").get_models() if m is not AnalysisRun}


class AnalysisModelTests(SyntheticInputs, TestCase):
    def test_valid_run_and_all_retained_fields_are_immutable(self):
        run = self.new_run()
        run.full_clean()
        run.save()
        for field, value in (("created_at", timezone.now()), ("algorithm_version", "changed"),
                             ("results", {"changed": True}), ("input_sha256", "b" * 64)):
            with self.subTest(field=field):
                changed = AnalysisRun.objects.get(pk=run.pk)
                setattr(changed, field, value)
                with self.assertRaises(ValidationError):
                    changed.full_clean()

    def test_database_uniqueness_interval_and_protected_weather_reference(self):
        run = self.new_run()
        run.full_clean()
        run.save()
        duplicate = deepcopy(run)
        duplicate.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()
        duplicate.input_sha256 = "b" * 64
        duplicate.end_utc = duplicate.start_utc
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()
        with self.assertRaises(ProtectedError) as protected:
            self.weather_run.delete()
        self.assertIn(run, protected.exception.protected_objects)

    def test_invalid_scope_json_types_and_result_relationships_are_rejected(self):
        original = self.new_run()
        mutations = [
            lambda r: setattr(r, "start_utc", START + timedelta(minutes=1)),
            lambda r: setattr(r, "created_at", START.replace(tzinfo=None)),
            lambda r: r.configuration.update(algorithm_version="unsupported"),
            lambda r: r.input_evidence["entries"][0].update(authority_hour_id=True),
            lambda r: r.input_evidence["entries"].reverse(),
            lambda r: r.input_evidence["entries"][0]["D"]["candidates"][0].update(value_mw=True),
            lambda r: r.input_evidence["entries"][0]["D"]["evidence"]["candidate_ids"].append(999999),
            lambda r: r.input_evidence["entries"][0]["D"].update(latest_decision=None),
            lambda r: r.results["rows"][0].update(error_mw=999),
            lambda r: r.results["summary"].update(paired_hours=1),
            lambda r: r.results["samples"]["paired"].update(mae_mw={"numerator": 1, "denominator": 0}),
            lambda r: r.results.update(extra="unexpected"),
        ]
        for mutate in mutations:
            run = deepcopy(original)
            mutate(run)
            for field, digest in (("configuration", "configuration_sha256"), ("input_evidence", "input_sha256"), ("results", "result_sha256")):
                setattr(run, digest, configuration_identity(getattr(run, field))[1])
            with self.subTest(mutation=mutate), self.assertRaises(ValidationError):
                run.full_clean()

    def test_typed_foreign_family_weather_and_source_references_are_checked(self):
        original = self.new_run()
        for field, reference in (("candidates", "id"), ("quality_issues", "id")):
            # A missing typed candidate or an invented issue must not enter evidence.
            run = deepcopy(original)
            evidence_key = "candidate_ids" if field == "candidates" else "quality_issue_ids"
            run.input_evidence["entries"][0]["D"]["evidence"][evidence_key] = [999999]
            run.input_sha256 = configuration_identity(run.input_evidence)[1]
            with self.subTest(field=field), self.assertRaises(ValidationError):
                run.full_clean()
        for mutate in (
            lambda r: r.input_evidence["entries"][0].update(weather=r.input_evidence["entries"][1]["weather"]),
            lambda r: r.input_evidence["entries"][0].update(D=r.input_evidence["entries"][0]["DF"]),
            lambda r: r.input_evidence["source_records"][0].update(raw_payload={"D": "fabricated"}),
            lambda r: r.input_evidence["imports"][0].update(status="unknown"),
        ):
            run = deepcopy(original)
            mutate(run)
            run.input_sha256 = configuration_identity(run.input_evidence)[1]
            with self.assertRaises(ValidationError):
                run.full_clean()


class AnalysisLifecycleTests(SyntheticInputs, TransactionTestCase):
    def build(self, **kwargs):
        return reliability.build_reliability_slice(**kwargs)

    def test_exact_build_reuse_current_read_and_no_existing_table_writes(self):
        before = self.old_tables()
        self.assertEqual(reliability.current_reliability_run(), (None, "not_built"))
        first = self.build()
        self.assertFalse(first["reused"])
        self.assertEqual(first["summary"]["paired_hours"], 168)
        self.assertEqual(first["summary"]["weather_matched_hours"], 84)
        self.assertEqual(first["summary"]["paired_hours_without_weather"], 84)
        self.assertEqual(first["samples"]["paired"]["mae_mw"], {"numerator": 1680, "denominator": 168})
        saved = list(AnalysisRun.objects.values())
        writes = []
        def watch(execute, sql, params, many, context):
            if sql.lstrip().split()[0].upper() in ("INSERT", "UPDATE", "DELETE"):
                writes.append(sql)
            return execute(sql, params, many, context)
        with connection.execute_wrapper(watch):
            self.assertTrue(self.build()["reused"])
            with patch.object(reliability, "calculate_results", side_effect=AssertionError("read recalculated results")), \
                 patch.object(reliability, "summarize_pairs", side_effect=AssertionError("read recalculated summary")), \
                 patch.object(reliability, "paired_error", side_effect=AssertionError("read recalculated errors")):
                run, reason = reliability.current_reliability_run()
        self.assertEqual((run.pk, reason), (first["run_id"], "current"))
        self.assertEqual(writes, [])
        self.assertEqual(saved, list(AnalysisRun.objects.values()))
        self.assertEqual(before, self.old_tables())

    def test_weather_missingness_zero_and_negative_context_never_change_pair_count(self):
        result = self.build()
        rows = AnalysisRun.objects.get(pk=result["run_id"]).results["rows"]
        self.assertEqual([r["weather"]["contributor_count"] for r in rows[:4]], [0, 1, 2, 3])
        self.assertEqual([r["weather_matched"] for r in rows[:4]], [False, False, True, True])
        self.assertEqual(rows[2]["weather"]["temperature_numerator"], 0)
        self.assertEqual(rows[3]["weather"]["temperature_numerator"], -300)
        self.assertTrue(all(r["paired"] for r in rows))
        self.assertEqual(len({r["authority_hour_id"] for r in rows}), 168)

    def test_unresolved_and_excluded_both_families_retain_overlapping_reasons(self):
        self.decide(outcome="unresolved")
        self.decide("DF", outcome="excluded")
        result = self.build()
        self.assertEqual(result["summary"]["excluded_pair_hours"], 1)
        self.assertEqual(result["summary"]["exclusion_reason_counts"], {"D:unresolved": 1, "DF:excluded": 1})
        self.assertTrue(result["summary"]["reason_counts_are_non_additive"])

    def test_new_equal_evidence_is_stale_then_explicit_review_creates_new_history(self):
        first = self.build()
        old = AnalysisRun.objects.get(pk=first["run_id"])
        frozen = deepcopy(old.input_evidence)
        self.alternative()
        self.assertEqual(reliability.current_reliability_run(), (None, "stale_run"))
        excluded = self.build()
        self.assertEqual(excluded["summary"]["exclusion_reason_counts"], {"D:stale_evidence": 1})
        self.decide()
        third = self.build()
        self.assertEqual(third["summary"]["paired_hours"], 168)
        self.assertNotEqual(first["run_id"], third["run_id"])
        self.assertEqual(AnalysisRun.objects.count(), 3)
        old.refresh_from_db()
        self.assertEqual(old.input_evidence, frozen)
        old.full_clean()  # New alternatives/reviews do not invalidate historical evidence.

    def test_reviewed_conflict_and_unchosen_bad_alternative_do_not_veto_choice(self):
        alternate = self.alternative("999")
        self.issue(code="invalid_numeric", source_record=alternate.source_record)
        self.decide()
        result = self.build()
        self.assertEqual(result["summary"]["paired_hours"], 168)
        self.assertEqual(result["summary"]["quality_issue_counts"], {"conflict": 1, "invalid_numeric": 1})
        self.issue(source_record=self.records[0])
        self.decide()
        result = self.build()
        self.assertEqual(result["summary"]["exclusion_reason_counts"], {"D:quality_anomaly": 1})

    def test_key_wide_quality_issue_stales_review_and_cannot_be_waived_by_selection(self):
        self.issue()
        self.assertEqual(self.build()["summary"]["exclusion_reason_counts"], {"D:stale_evidence": 1})
        self.decide()
        self.assertEqual(self.build()["summary"]["exclusion_reason_counts"], {"D:quality_anomaly": 1})

    def test_failed_and_pending_chosen_imports_are_excluded(self):
        for status in ("failed", "pending"):
            ImportRun.objects.filter(pk=self.import_run.pk).update(status=status,
                finished_at=None if status == "pending" else timezone.now())
            with self.subTest(status=status):
                result = self.build()
                self.assertEqual(result["summary"]["paired_hours"], 0)
                self.assertEqual(result["summary"]["exclusion_reason_counts"],
                                 {"D:import_not_succeeded": 168, "DF:import_not_succeeded": 168})
                self.assertEqual(result["samples"]["paired"]["metric_reason"], "no_eligible_pairs")

    def test_missing_stale_or_corrupt_weather_stops_preparation_without_repair(self):
        for reason in ("not_built", "stale_run", "graph_corrupt"):
            self.verify_weather.return_value = (None, reason)
            with self.subTest(reason=reason), self.assertRaises(reliability.AnalysisError) as error:
                self.build()
            self.assertEqual(error.exception.code, "weather_" + reason)
            self.assertEqual(reliability.current_reliability_run(), (None, "weather_" + reason))
        self.assertEqual(AnalysisRun.objects.count(), 0)

    def test_incomplete_spine_cross_scope_and_corrupt_candidate_stop_without_repair(self):
        AuthorityHour.objects.filter(pk=self.hours[-1].pk).update(interval_start_utc=END)
        with self.assertRaises(reliability.AnalysisError) as error:
            self.build()
        self.assertEqual(error.exception.code, "incomplete_spine")
        AuthorityHour.objects.filter(pk=self.hours[-1].pk).update(interval_start_utc=END - timedelta(hours=1))
        PublishedForecastObservation.objects.filter(pk=self.candidates["DF"][0].pk).update(value_mw=999)
        with self.assertRaises(reliability.AnalysisError):
            self.build()
        self.assertEqual(AnalysisRun.objects.count(), 0)

    def test_late_failure_and_changed_input_guard_rollback_the_entire_new_run(self):
        original = reliability.gather_inputs
        for changed in (False, True):
            calls = []
            def gather(**kwargs):
                result = original(**kwargs)
                calls.append(True)
                if len(calls) == 2:
                    if not changed:
                        raise reliability.AnalysisError("synthetic_late_failure", "Test rollback")
                    result[2]["authority"]["name"] += " changed"
                return result
            with patch.object(reliability, "gather_inputs", side_effect=gather), self.assertRaises(reliability.AnalysisError):
                self.build()
            self.assertEqual(AnalysisRun.objects.count(), 0)

    def test_foreign_weather_authority_and_scope_are_not_accepted_as_context(self):
        other = Authority.objects.create(code="MISO", name="Synthetic foreign weather", operating_clock="UTC-05:00")
        original = self.weather_run.definition
        for changes in ({"authority_id": other.pk}, {"end_utc": END + timedelta(hours=1)}):
            changed = deepcopy(original)
            for key, value in changes.items():
                setattr(changed, key, value)
            self.weather_run.definition = changed
            with self.subTest(changes=changes), self.assertRaises(reliability.AnalysisError):
                self.build()
        self.weather_run.definition = original
        self.assertEqual(AnalysisRun.objects.count(), 0)

    def test_corrupt_saved_evidence_is_not_replaced_and_reuse_checks_actual_sums(self):
        result = self.build()
        run = AnalysisRun.objects.get(pk=result["run_id"])
        original = deepcopy(run.results)
        damaged = deepcopy(original)
        damaged["samples"]["paired"]["absolute_error_sum_mw"] += 1
        AnalysisRun.objects.filter(pk=run.pk).update(results=damaged)
        self.assertEqual(reliability.current_reliability_run(), (None, "corrupt_run"))
        with self.assertRaises(reliability.AnalysisError):
            self.build()
        # Consistently forged aggregate statistics are also caught by explicit
        # recalculation, even if arbitrary SQL replaces their checksum.
        damaged = deepcopy(original)
        sample = damaged["samples"]["paired"]
        sample["absolute_error_sum_mw"] += 1
        sample["mae_mw"]["numerator"] += 1
        sample["wape_percent"]["numerator"] += 100
        AnalysisRun.objects.filter(pk=run.pk).update(results=damaged, result_sha256=configuration_identity(damaged)[1])
        with self.assertRaises(reliability.AnalysisError) as error:
            self.build()
        self.assertEqual(error.exception.code, "corrupt_run")
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertEqual(AnalysisRun.objects.get().results, damaged)

    def test_new_verified_weather_run_creates_separate_analysis_without_old_fallback(self):
        first = self.build()
        newer = deepcopy(self.weather_run)
        newer.pk = None
        newer.input_evidence = {**newer.input_evidence, "review_fixture": "later"}
        newer.input_sha256 = configuration_identity(newer.input_evidence)[1]
        newer.save()
        AuthorityWeatherHour.objects.bulk_create([
            AuthorityWeatherHour(run=newer, authority_hour_id=r.authority_hour_id, contributor_count=r.contributor_count,
                temperature_numerator=r.temperature_numerator, temperature_denominator=r.temperature_denominator,
                exclusion_reason=r.exclusion_reason) for r in AuthorityWeatherHour.objects.filter(run=self.weather_run)])
        self.verify_weather.return_value = (newer, "current")
        self.assertEqual(reliability.current_reliability_run(), (None, "stale_run"))
        second = self.build()
        self.assertNotEqual(first["run_id"], second["run_id"])
        AnalysisRun.objects.get(pk=first["run_id"]).full_clean()

    def test_corrupt_top_level_scope_or_authority_cannot_hide_from_validation(self):
        result = self.build()
        run = AnalysisRun.objects.get(pk=result["run_id"])
        foreign = Authority.objects.create(code="MISO", name="Synthetic corrupt pointer", operating_clock="UTC-05:00")
        for changes in ({"start_utc": START + timedelta(hours=1)}, {"authority_id": foreign.pk}):
            original = {key: getattr(run, key) for key in changes}
            AnalysisRun.objects.filter(pk=run.pk).update(**changes)
            with self.subTest(changes=changes):
                self.assertEqual(reliability.current_reliability_run(), (None, "corrupt_run"))
                with self.assertRaises(reliability.AnalysisError):
                    self.build()
                self.assertEqual(AnalysisRun.objects.count(), 1)
            AnalysisRun.objects.filter(pk=run.pk).update(**original)

    def test_new_equivalent_retrieval_metadata_does_not_change_content_identity(self):
        first = self.build()
        SourceRetrieval.objects.create(artifact=self.artifact, source_url="https://www.eia.gov/synthetic-fixture",
            retrieved_at=timezone.now(), product="Synthetic fixture", timestamp_convention="Synthetic UTC", evidence={})
        second = self.build()
        self.assertTrue(second["reused"])
        self.assertEqual(first["input_sha256"], second["input_sha256"])

    def test_outer_transaction_is_rejected_and_command_passes_only_package_override(self):
        with transaction.atomic(), self.assertRaises(reliability.AnalysisError) as error:
            self.build()
        self.assertEqual(error.exception.code, "outer_transaction")
        output = io.StringIO()
        call_command("analyze_reliability_slice", weather_package_dir="synthetic-package", stdout=output)
        self.assertFalse(json.loads(output.getvalue())["reused"])
        self.verify_weather.assert_called_with(directory="synthetic-package", verify_source_rows=True)
        self.verify_weather.return_value = (None, "not_built")
        with self.assertRaises(CommandError):
            call_command("analyze_reliability_slice", stdout=io.StringIO())


class NoReviewTests(SyntheticInputs, TransactionTestCase):
    approve = False

    def test_no_review_is_an_explicit_empty_sample_not_a_zero_error(self):
        result = reliability.build_reliability_slice()
        self.assertEqual(result["summary"]["excluded_pair_hours"], 168)
        self.assertEqual(result["summary"]["exclusion_reason_counts"], {"D:no_decision": 168, "DF:no_decision": 168})
        self.assertIsNone(result["samples"]["paired"]["mae_mw"])


class MissingPrerequisiteTests(TransactionTestCase):
    def test_missing_authority_and_series_return_actionable_reasons_without_writes(self):
        self.assertEqual(reliability.current_reliability_run(), (None, "missing_authority"))
        Authority.objects.create(code="SWPP", name="Synthetic missing series", operating_clock="America/Chicago")
        self.assertEqual(reliability.current_reliability_run(), (None, "missing_series"))
        self.assertEqual(AnalysisRun.objects.count(), 0)


class AuthenticReliabilityTests(TransactionTestCase):
    def test_saved_sources_to_real_run_anchor_all_hour_statistics_and_reuse(self):
        eia = settings.BASE_DIR / EIA_DIRECTORY
        noaa = settings.BASE_DIR / NOAA_DIRECTORY
        eia_import.import_slice(eia / "balance.csv.gz", eia / "records.json", eia / "retrieval.json", base_dir=settings.BASE_DIR)
        noaa_import.import_slice(noaa, base_dir=settings.BASE_DIR)
        with tempfile.TemporaryDirectory(prefix="gridforecast-analysis-authentic-test-") as temporary:
            path = Path(temporary) / "electricity.json"
            report = initial_selection.export_review(path)
            initial_selection.apply_review(path, reviewed_sha256=report["sha256"],
                reviewer="Isolated automated acceptance fixture", reason="Synthetic authorization only in test database")
            path = Path(temporary) / "weather.json"
            report = weather_selection.export_review(path, directory=noaa)
            weather_selection.apply_review(path, reviewed_sha256=report["sha256"],
                reviewer="Isolated automated acceptance fixture", reason="Synthetic authorization only in test database", directory=noaa)
        weather_proxies.build_weather_proxies(directory=noaa)
        first = reliability.build_reliability_slice(weather_package_dir=noaa)
        run = AnalysisRun.objects.get(pk=first["run_id"])
        rows = list(csv.DictReader(io.StringIO(gzip.decompress((eia / "balance.csv.gz").read_bytes()).decode("utf-8-sig"))))
        actuals = [int(r["Demand (MW)"]) for r in rows]
        forecasts = [int(r["Demand Forecast (MW)"]) for r in rows]
        errors = [f - a for a, f in zip(actuals, forecasts, strict=True)]
        self.assertEqual(len(rows), 168)
        self.assertEqual([r["error_mw"] for r in run.results["rows"]], errors)
        sample = run.results["samples"]["paired"]
        self.assertEqual(sample["count"], 168)
        self.assertEqual(sample["error_sum_mw"], sum(errors))
        self.assertEqual(sample["absolute_error_sum_mw"], sum(abs(e) for e in errors))
        self.assertEqual(sample["absolute_actual_sum_mw"], sum(abs(a) for a in actuals))
        anchor = run.results["rows"][0]
        self.assertEqual((anchor["actual_mw"], anchor["forecast_mw"], anchor["error_mw"]), (43926, 46798, 2872))
        self.assertEqual((anchor["weather"]["temperature_numerator"], anchor["weather"]["temperature_denominator"]), (784, 30))
        record = SourceRecord.objects.get(pk=run.input_evidence["entries"][0]["D"]["candidates"][0]["source_record_id"])
        self.assertIn("216567", json.dumps(record.original_locator))
        before = list(AnalysisRun.objects.values())
        second = reliability.build_reliability_slice(weather_package_dir=noaa)
        self.assertTrue(second["reused"])
        self.assertEqual(first["run_id"], second["run_id"])
        self.assertEqual(before, list(AnalysisRun.objects.values()))
