"""Django delivery of exact prepared results; authentic fixtures stay isolated."""

from contextlib import ExitStack
from copy import deepcopy
import csv
from decimal import Decimal
from fractions import Fraction
import gzip
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import resolve, reverse

from gridforecast import initial_selection, reliability, weather_proxies, weather_selection
from gridforecast.ingestion import eia_import, noaa_import
from gridforecast.ingestion.eia_csv import DEFAULT_DIRECTORY as EIA_DIRECTORY
from gridforecast.ingestion.noaa_psv import DEFAULT_DIRECTORY as NOAA_DIRECTORY, STATIONS
from gridforecast.models import AnalysisRun, SourceRecord, SourceRetrieval, WeatherObservation
from gridforecast.selectors import display_fraction, reliability_page
from gridforecast.tests.test_reliability import SyntheticInputs
from gridforecast.views import reliability_results


def table_snapshot():
    return {model.__name__: list(model.objects.order_by("pk").values())
            for model in apps.get_app_config("gridforecast").get_models()}


def forbid_preparation():
    stack = ExitStack()
    for target in (
        "gridforecast.reliability.calculate_results", "gridforecast.reliability.build_reliability_slice",
        "gridforecast.ingestion.eia_import.import_slice", "gridforecast.ingestion.noaa_import.import_slice",
        "gridforecast.initial_selection.apply_review", "gridforecast.weather_selection.apply_review",
        "gridforecast.weather_proxies.build_weather_proxies", "gridforecast.selection.record_decision",
    ):
        stack.enter_context(patch(target, side_effect=AssertionError("HTTP must not prepare data")))
    return stack


class DisplayTests(SimpleTestCase):
    def test_exact_rounding_sign_zero_and_missing_without_mutation(self):
        cases = [(1, 3, "0.33"), (1, 8, "0.13"), (-1, 8, "-0.13"),
                 (0, 3, "0.00"), (-1, 1000, "0.00"), (10**60 + 1, 1, str(10**60 + 1) + ".00")]
        for numerator, denominator, expected in cases:
            value = {"numerator": numerator, "denominator": denominator}
            before = deepcopy(value)
            with self.subTest(value=value):
                self.assertEqual(display_fraction(value), expected)
                self.assertEqual(value, before)
        self.assertIsNone(display_fraction(None))

    def test_named_route_and_safe_methods_do_not_invoke_selector_for_post(self):
        self.assertEqual(reverse("reliability-results"), "/")
        self.assertEqual(resolve("/").func, reliability_results)
        with patch("gridforecast.views.reliability_page", side_effect=AssertionError("POST must not read")):
            self.assertEqual(self.client.post("/").status_code, 405)


class UnavailableReasonTests(TestCase):
    def test_unavailable_reasons_are_escaped_and_do_not_expose_results(self):
        for reason in ("not_built", "stale_run", "corrupt_run", "weather_stale_run", "missing_authority", "<script>bad</script>"):
            with self.subTest(reason=reason), patch("gridforecast.selectors.reliability.current_reliability_run", return_value=(None, reason)):
                response = self.client.get("/")
                self.assertContains(response, "Prepared results unavailable", status_code=503)
                self.assertNotContains(response, '<table', status_code=503)
                self.assertNotContains(response, '<script>', status_code=503)


class MissingDataTests(TestCase):
    def test_real_missing_authority_lookup_is_503_without_creating_rows(self):
        before = table_snapshot()
        with forbid_preparation():
            response = self.client.get("/")
        self.assertContains(response, "missing_authority", status_code=503)
        self.assertEqual(table_snapshot(), before)


class ResultsPageTests(SyntheticInputs, TestCase):
    def persist(self):
        run = self.new_run()
        run.full_clean()
        run.save()
        return run

    def test_current_results_samples_zero_and_negative_weather_and_read_only_requests(self):
        run = self.persist()
        before = table_snapshot()
        with forbid_preparation():
            response = self.client.get("/")
            head = self.client.head("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b"")
        self.assertTemplateUsed(response, "gridforecast/reliability.html")
        self.assertEqual(response.context["run"].pk, run.pk)
        self.assertEqual([s["count"] for s in response.context["samples"]], [168, 84])
        self.assertEqual(response.context["rows"][0]["temperature_display"], None)
        self.assertEqual(response.context["rows"][2]["temperature_display"], "0.00")
        self.assertEqual(response.context["rows"][3]["temperature_display"], "-10.00")
        for text in ("10.00", "Paired electricity sample", "Weather-matched sample", "not evaluated",
                     "non-additive", "issue times and vintages are unverified", "insufficient_primaries"):
            self.assertContains(response, text)
        self.assertEqual(response.content.count(b'data-hour="'), 168)
        self.assertEqual(table_snapshot(), before)

    def test_real_unbuilt_stale_and_corrupt_lookups_never_fall_back_or_repair(self):
        before = table_snapshot()
        response = self.client.get("/")
        self.assertContains(response, "not_built", status_code=503)
        self.assertEqual(table_snapshot(), before)
        run = self.persist()
        self.alternative("101")
        before = table_snapshot()
        with forbid_preparation():
            response = self.client.get("/")
        self.assertContains(response, "stale_run", status_code=503)
        self.assertEqual(table_snapshot(), before)
        # Raw corruption is deliberate test evidence, never a supported repair.
        AnalysisRun.objects.filter(pk=run.pk).update(result_sha256="0" * 64)
        before = table_snapshot()
        response = self.client.get("/")
        self.assertContains(response, "corrupt_run", status_code=503)
        self.assertEqual(table_snapshot(), before)

    def test_source_text_urls_and_original_locators_are_escaped(self):
        raw = {**self.records[0].raw_payload, "UTC Time at End of Hour": "<script>bad()</script>"}
        SourceRecord.objects.filter(pk=self.records[0].pk).update(
            raw_payload=raw, original_locator={"row": '<img src=x onerror="bad()">'})
        SourceRetrieval.objects.create(artifact=self.artifact,
            source_url='https://example.test/<script>bad()</script>', retrieved_at=self.import_run.started_at,
            product="Synthetic acquisition", timestamp_convention="Synthetic UTC")
        self.persist()
        response = self.client.get("/")
        self.assertContains(response, "&lt;script&gt;bad()&lt;/script&gt;")
        self.assertContains(response, "&lt;img src=x")
        self.assertNotContains(response, "<script>")
        self.assertNotContains(response, "<img src=x")
        self.assertContains(response, f'href="#source-{self.records[0].pk}"')
        self.assertContains(response, "Synthetic acquisition")

    def test_zero_actual_denominator_is_unavailable_wape_not_zero(self):
        for candidate, record in zip(self.candidates["D"], self.records, strict=True):
            SourceRecord.objects.filter(pk=record.pk).update(raw_payload={**record.raw_payload, "D": "0"})
            type(candidate).objects.filter(pk=candidate.pk).update(value_mw=0)
        self.persist()
        response = self.client.get("/")
        self.assertContains(response, "zero_actual_denominator")
        self.assertEqual(response.context["samples"][0]["metrics"][2]["value"], None)
        self.assertEqual(response.context["rows"][0]["actual_mw"], 0)

    def test_weather_prerequisite_failure_is_503_not_fabricated_weather_exclusions(self):
        self.persist()
        before = table_snapshot()
        self.verify_weather.return_value = (None, "stale_run")
        response = self.client.get("/")
        self.assertContains(response, "weather_stale_run", status_code=503)
        self.assertEqual(table_snapshot(), before)


class EmptySampleTests(SyntheticInputs, TestCase):
    approve = False

    def test_valid_empty_run_is_200_with_reasons_not_numeric_zero_metrics(self):
        run = self.new_run()
        run.full_clean()
        run.save()
        with forbid_preparation():
            response = self.client.get("/")
        self.assertContains(response, "no_eligible_pairs")
        self.assertContains(response, "D:no_decision")
        self.assertEqual(response.context["summary"]["excluded_pair_hours"], 168)
        self.assertEqual(response.context["summary"]["exclusion_reason_counts"],
                         {"D:no_decision": 168, "DF:no_decision": 168})
        self.assertEqual(response.context["samples"][0]["metrics"][0]["value"], None)


class AuthenticSourceToPageTests(TransactionTestCase):
    def test_offline_sources_to_http_all_hours_and_independent_weather_trace(self):
        eia, noaa = settings.BASE_DIR / EIA_DIRECTORY, settings.BASE_DIR / NOAA_DIRECTORY
        eia_import.import_slice(eia / "balance.csv.gz", eia / "records.json", eia / "retrieval.json", base_dir=settings.BASE_DIR)
        noaa_import.import_slice(noaa, base_dir=settings.BASE_DIR)
        with tempfile.TemporaryDirectory(prefix="gridforecast-page-test-") as temporary:
            path = Path(temporary) / "electricity.json"
            report = initial_selection.export_review(path)
            initial_selection.apply_review(path, reviewed_sha256=report["sha256"],
                reviewer="Isolated automated test", reason="Test database fixture authorization only")
            path = Path(temporary) / "weather.json"
            report = weather_selection.export_review(path, directory=noaa)
            weather_selection.apply_review(path, reviewed_sha256=report["sha256"],
                reviewer="Isolated automated test", reason="Test database fixture authorization only", directory=noaa)
        weather_proxies.build_weather_proxies(directory=noaa)
        reliability.build_reliability_slice(weather_package_dir=noaa)
        before = table_snapshot()
        with forbid_preparation(), patch("gridforecast.ingestion.noaa_psv.psv_records",
                side_effect=AssertionError("Prepared page must not parse the source PSV")), \
                connection.execute_wrapper(self.reject_per_row_queries):
            response = self.client.get("/")
            repeated = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(response.content, repeated.content)
        self.assertEqual(table_snapshot(), before)
        rows = response.context["rows"]
        self.assertEqual(len(rows), 168)
        self.assertEqual(len({row["authority_hour_id"] for row in rows}), 168)
        original = list(csv.DictReader(io.StringIO(gzip.decompress((eia / "balance.csv.gz").read_bytes()).decode("utf-8-sig"))))
        for shown, raw in zip(rows, original, strict=True):
            actual, forecast = int(raw["Demand (MW)"]), int(raw["Demand Forecast (MW)"])
            self.assertEqual((shown["actual_mw"], shown["forecast_mw"], shown["error_mw"]),
                             (actual, forecast, forecast - actual))
        anchor = rows[0]
        self.assertEqual((anchor["actual_mw"], anchor["forecast_mw"], anchor["error_mw"]), (43926, 46798, 2872))
        for text in ("43926", "46798", "2872", "216567", "07/07/2025 1:00:00 AM", "26.13", "784 / 30"):
            self.assertContains(response, text)
        # Independently compare every displayed contributor to original PSV rows.
        raw_by_station = {ghcnh: list(csv.DictReader(io.StringIO(gzip.decompress(
            (noaa / f"{icao}.psv.gz").read_bytes()).decode("utf-8-sig")), delimiter="|")) for icao, ghcnh in STATIONS.items()}
        candidates = {c.pk: c for c in WeatherObservation.objects.select_related("source_record")}
        for row in rows:
            temperatures = []
            for point in row["contributors"]:
                candidate = candidates[point["candidate_id"]]
                raw = raw_by_station[point["station"]][int(candidate.source_record.original_locator["extract_record"]) - 2]
                temperature = int(Decimal(raw["temperature"]) * 10)
                self.assertEqual(temperature, point["temperature_tenths_c"])
                self.assertEqual((raw["Year"], raw["Month"], raw["Day"], raw["Hour"], raw["Minute"]),
                    tuple(point["observed_at"].strftime("%Y %m %d %H %M").split()))
                self.assertEqual(Fraction(point["weight_numerator"], point["weight_denominator"]), Fraction(1, len(row["contributors"])))
                temperatures.append(temperature)
            self.assertEqual(Fraction(**row["temperature_exact"]), Fraction(sum(temperatures), 10 * len(temperatures)))
        self.assertEqual(sum(len(row["contributors"]) for row in rows), 504)
        # Count the selector's presentation queries separately from verification.
        run = AnalysisRun.objects.get()
        with patch("gridforecast.selectors.reliability.current_reliability_run", return_value=(run, "current")):
            with self.assertNumQueries(7):  # transaction begin/end + five batched reads
                page = reliability_page()
        self.assertEqual(len(page["rows"]), 168)

    def reject_per_row_queries(self, execute, sql, params, many, context):
        for table in ("sourcerecord", "demandobservation", "publishedforecastobservation",
                      "weatherobservation", "stationhour", "weathercontributor"):
            name = f'"gridforecast_{table}"'
            self.assertNotIn(f'FROM {name} WHERE {name}."id" =', sql)
        return execute(sql, params, many, context)
