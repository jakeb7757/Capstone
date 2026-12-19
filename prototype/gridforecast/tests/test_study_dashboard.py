"""HTTP, filter, Matplotlib PNG, and /trace/ lineage tests for study dashboard (ADR-0057)."""

from contextlib import ExitStack
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from config import settings as default_settings, study_settings
from gridforecast import study_reliability as sr
from gridforecast.charts import ALLOWED_CHARTS
from gridforecast.ingestion.eia_study import AUTHORITIES
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AnalysisHour, AnalysisRun, DemandObservation, ImportRun, SourceArtifact, SourceRecord,
    SourceRetrieval, StationHour, WeatherContributor, WeatherProxyDefinition, WeatherProxyRun,
    WeatherSelectionDecision,
)
from gridforecast.selectors import display_fraction
from gridforecast.tests.test_study_reliability import StudyReliabilityFixtureMixin
from gridforecast.views import (
    hour_trace_detail, hour_trace_lookup, reliability_chart, reliability_results,
)
from gridforecast.weather_proxies import STUDY_PROXY_SPECS


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _table_snapshot():
    return {
        model.__name__: list(model.objects.order_by("pk").values())
        for model in apps.get_app_config("gridforecast").get_models()
    }


def _forbid_study_preparation():
    stack = ExitStack()
    for target in (
        "gridforecast.study_reliability.build_study_reliability",
        "gridforecast.weather_proxies.build_study_weather_proxies",
        "gridforecast.ingestion.eia_study_demand.import_study_demand",
        "gridforecast.ingestion.noaa_study_import.import_noaa_study",
    ):
        stack.enter_context(patch(target, side_effect=AssertionError("HTTP must never prepare study data")))
    return stack


class SqlWriteBlocker:
    """Execute wrapper asserting zero INSERT/UPDATE/DELETE statements during HTTP GET/HEAD."""

    WRITE_VERBS = ("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER")

    def __init__(self):
        self.writes = []

    def __call__(self, execute, sql, params, many, context):
        stripped = sql.lstrip()
        if stripped:
            verb = stripped.split(None, 1)[0].upper()
            if verb in self.WRITE_VERBS:
                self.writes.append(sql)
        return execute(sql, params, many, context)


class StudyDashboardFixtureMixin(StudyReliabilityFixtureMixin):
    """Extends 48h 3-authority fixture with StationHour, WeatherContributor, and SourceRetrieval links."""

    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.parent_eia_artifact = SourceArtifact.objects.create(sha256="c" * 64, byte_size=2048)
        SourceRetrieval.objects.create(
            artifact=self.artifact,
            source_url="https://example.test/eia930/2025-balance.csv",
            retrieved_at=now - timedelta(days=2),
            product="Synthetic EIA-930 BALANCE",
            timestamp_convention="UTC hour ending; interval start = ending - 1h",
        )
        SourceRetrieval.objects.create(
            artifact=self.homr_artifact,
            source_url="https://example.test/noaa/homr-stations.json",
            retrieved_at=now - timedelta(days=1),
            product="Synthetic NOAA HOMR & GHCNh",
            timestamp_convention="UTC observation instant",
        )

        # Populate StationHour and WeatherContributor rows for all 3 authorities so /trace/ resolves weather lineage.
        decisions_by_key = {
            (d.station_id, d.interval_start_utc.astimezone(UTC)): d
            for d in WeatherSelectionDecision.objects.select_related("candidate")
        }
        awh_by_key = {}
        from gridforecast.models import AuthorityWeatherHour

        for awh in AuthorityWeatherHour.objects.select_related("authority_hour"):
            awh_by_key[(awh.run_id, awh.authority_hour_id)] = awh

        for code in AUTHORITIES:
            w_run = self.weather_runs[code]
            defn = WeatherProxyDefinition.objects.get(pk=w_run.definition_id)
            spec = STUDY_PROXY_SPECS[code]
            primaries = [self.stations[icao] for icao in spec["primaries"]]
            slot_rows = []
            contrib_rows = []
            for hr in self.hours[code]:
                awh = awh_by_key[(w_run.pk, hr.pk)]
                for st in primaries:
                    dec = decisions_by_key[(st.pk, hr.interval_start_utc.astimezone(UTC))]
                    slot = StationHour(
                        run=w_run,
                        station=st,
                        authority_hour=hr,
                        review_decision=dec,
                        candidate=dec.candidate,
                        outcome=dec.outcome,
                        exclusion_reasons=[] if dec.outcome == "selected" else ["excluded_no_reports"],
                    )
                    slot.full_clean()
                    slot.save()
                    slot_rows.append(slot)
                    if dec.outcome == "selected":
                        if awh.temperature_numerator is not None:
                            w_num, w_den = 1, awh.contributor_count
                        else:
                            w_num, w_den = None, None
                        contrib = WeatherContributor(
                            authority_weather_hour=awh,
                            station_hour=slot,
                            effective_weight_numerator=w_num,
                            effective_weight_denominator=w_den,
                        )
                        contrib.full_clean()
                        contrib_rows.append(contrib)
            WeatherContributor.objects.bulk_create(contrib_rows)

    def patch_current_runs(self):
        orig_current = sr.current_study_reliability_runs
        return patch(
            "gridforecast.selectors.study_reliability.current_study_reliability_runs",
            side_effect=lambda **kw: orig_current(
                target_start=self.target_start,
                target_end=self.target_end,
                enforce_full_year=False,
                verify_study_runs=self.verify_study_runs,
                **kw,
            ),
        )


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


class StudyRouteModeAndMethodTests(SimpleTestCase):
    def test_dashboard_mode_settings_default_to_study_mode(self):
        self.assertEqual(default_settings.GRIDFORECAST_DASHBOARD_MODE, "study")
        self.assertEqual(study_settings.GRIDFORECAST_DASHBOARD_MODE, "study")
        self.assertEqual(settings.GRIDFORECAST_DASHBOARD_MODE, "study")

    def test_named_routes_resolve_and_reject_unsafe_methods_with_405(self):
        self.assertEqual(reverse("reliability-results"), "/")
        self.assertEqual(resolve("/").func, reliability_results)
        self.assertEqual(
            reverse("reliability-chart", kwargs={"chart_name": "monthly_error"}),
            "/charts/monthly_error.png",
        )
        self.assertEqual(resolve("/charts/monthly_error.png").func, reliability_chart)
        self.assertEqual(reverse("hour-trace-lookup"), "/trace/")
        self.assertEqual(resolve("/trace/").func, hour_trace_lookup)
        trace_url = reverse(
            "hour-trace-detail",
            kwargs={"authority": "SWPP", "utc_hour": "2025-11-02T06:00:00Z"},
        )
        self.assertEqual(trace_url, "/trace/SWPP/2025-11-02T06:00:00Z/")
        self.assertEqual(resolve(trace_url).func, hour_trace_detail)

        with patch("gridforecast.views.study_dashboard_page", side_effect=AssertionError("POST must not run")), \
                patch("gridforecast.views.study_chart_data", side_effect=AssertionError("POST must not run")), \
                patch("gridforecast.views.hour_trace_lookup_page", side_effect=AssertionError("POST must not run")), \
                patch("gridforecast.views.hour_trace_page", side_effect=AssertionError("POST must not run")):
            with override_settings(GRIDFORECAST_DASHBOARD_MODE="study"):
                self.assertEqual(self.client.post("/").status_code, 405)
            self.assertEqual(self.client.post("/charts/monthly_error.png").status_code, 405)
            self.assertEqual(self.client.post("/trace/").status_code, 405)
            self.assertEqual(self.client.post(trace_url).status_code, 405)


@override_settings(GRIDFORECAST_DASHBOARD_MODE="study")
class StudyUnavailableAndValidationTests(TestCase):
    def test_unavailable_study_runs_return_503_across_dashboard_charts_and_trace_without_writes(self):
        blocker = SqlWriteBlocker()
        before = _table_snapshot()
        with _forbid_study_preparation(), connection.execute_wrapper(blocker):
            dash = self.client.get("/")
            chart = self.client.get("/charts/monthly_error.png")
            trace_idx = self.client.get("/trace/")
            trace_hr = self.client.get("/trace/SWPP/2025-07-07T00:00:00Z/")
        self.assertEqual(blocker.writes, [])
        self.assertEqual(_table_snapshot(), before)
        self.assertContains(dash, "Prepared full-study results unavailable", status_code=503)
        self.assertEqual(chart.status_code, 503)
        self.assertEqual(trace_idx.status_code, 503)
        self.assertContains(trace_hr, "Prepared results unavailable (HTTP 503)", status_code=503)

    def test_unavailable_reasons_are_html_escaped(self):
        statuses = {
            "SWPP": (None, "<script>xss()</script>"),
            "MISO": (None, "not_built"),
            "ERCO": (None, "stale_run"),
        }
        with patch("gridforecast.selectors.study_reliability.current_study_reliability_runs", return_value=statuses):
            resp = self.client.get("/")
            self.assertContains(resp, "&lt;script&gt;xss()&lt;/script&gt;", status_code=503)
            self.assertNotContains(resp, "<script>xss()</script>", status_code=503)

    def test_strict_filter_validation_returns_400_escaped_errors_without_db_queries(self):
        bad_queries = [
            "authority=ERCOT",
            "month=2024-12",
            "month=2025-13",
            "date_from=2024-12-31",
            "date_from=2025-08-10&date_to=2025-08-01",
            "season=monsoon",
            "local_hour=24",
            "temp_regime=tropical",
            "sample_mode=union",
            "unknown_param=1",
            "authority=SWPP&authority=ERCO",
            "authority=%3Cscript%3Ebad()%3C/script%3E",
        ]
        blocker = SqlWriteBlocker()
        with _forbid_study_preparation(), \
                patch("gridforecast.selectors.study_reliability.current_study_reliability_runs",
                      side_effect=AssertionError("400 validation must stop before reading AnalysisRuns")), \
                connection.execute_wrapper(blocker):
            for qs in bad_queries:
                with self.subTest(qs=qs):
                    resp = self.client.get(f"/?{qs}")
                    self.assertEqual(resp.status_code, 400)
                    self.assertContains(resp, "Invalid filter query parameters rejected (HTTP 400)", status_code=400)
                    self.assertNotContains(resp, "<script>bad()</script>", status_code=400)
                    chart = self.client.get(f"/charts/monthly_error.png?{qs}")
                    self.assertEqual(chart.status_code, 400)
        self.assertEqual(blocker.writes, [])

    def test_unknown_chart_slug_returns_404(self):
        resp = self.client.get("/charts/unknown_chart.png")
        self.assertEqual(resp.status_code, 404)


@override_settings(GRIDFORECAST_DASHBOARD_MODE="study")
class StudyDashboardAndTraceIntegrationTests(StudyDashboardFixtureMixin, TransactionTestCase):
    def test_full_dashboard_available_vs_common_filters_charts_gates_and_zero_writes(self):
        self.build_fixture()
        before = _table_snapshot()
        blocker = SqlWriteBlocker()

        with _forbid_study_preparation(), self.patch_current_runs(), connection.execute_wrapper(blocker):
            resp = self.client.get("/")
            head = self.client.head("/")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(head.status_code, 200)
            self.assertEqual(head.content, b"")
            self.assertTemplateUsed(resp, "gridforecast/study_dashboard.html")

            # Verify side-by-side available vs common counts and ADR-0009/caveat disclosures.
            for expected_text in (
                "46",
                "45",
                "47",
                "48",
                "50.00",
                "-20.00",
                "30.00",
                "16 failed gates",
                "ERCO FUEL_UES",
                "KMAF",
                "airport temperature proxies",
                "2025-11-01T18:00:00Z",
                "/charts/monthly_error.png",
                "/charts/diurnal_profile.png",
                "/charts/temp_regime.png",
                "/trace/SWPP/",
                "study-2025-paired-errors-v2",
                "ADR-0009 Quality Gates",
                'id="gates-caveats"',
                'id="chart-lightbox"',
                "data-chart-expand",
                reverse("study-models"),
            ):
                self.assertContains(resp, expected_text)

            # Expandable chart controls and direct PNG fallback preserve active filters.
            self.assertContains(resp, '<dialog id="chart-lightbox"')
            self.assertContains(resp, 'target="_blank" rel="noopener">Open PNG')

            # Test filter combinations: local_hour winter CST vs EST disclosure & common intersection=0.
            resp_cst = self.client.get("/?date_from=2025-11-03&date_to=2025-11-03&local_hour=2&sample_mode=common")
            self.assertEqual(resp_cst.status_code, 200)
            self.assertContains(resp_cst, "Operating-clock / local-filter disclosure")
            self.assertContains(resp_cst, "/charts/diurnal_profile.png?date_from=2025-11-03&amp;date_to=2025-11-03&amp;local_hour=2&amp;sample_mode=common")
            self.assertContains(
                resp_cst,
                'data-chart-url="/charts/diurnal_profile.png?date_from=2025-11-03&amp;date_to=2025-11-03&amp;local_hour=2&amp;sample_mode=common"',
            )

            # Temp regime filter & missing weather proxy retained.
            resp_missing = self.client.get("/?authority=MISO&temp_regime=missing")
            self.assertEqual(resp_missing.status_code, 200)
            self.assertEqual(resp_missing.context["compared_authorities"], ["MISO"])
            self.assertEqual(resp_missing.context["authority_cards"][0]["available"]["paired_hours"], 1)
            self.assertEqual(resp_missing.context["authority_cards"][0]["available"]["weather_matched_hours"], 0)

            # All three chart endpoints render valid PNG bytes cleanly with populated and empty filters.
            for slug in ALLOWED_CHARTS:
                png_resp = self.client.get(f"/charts/{slug}.png?season=fall")
                self.assertEqual(png_resp.status_code, 200)
                self.assertEqual(png_resp["Content-Type"], "image/png")
                self.assertTrue(png_resp.content.startswith(PNG_SIGNATURE))
                self.assertGreater(len(png_resp.content), 2000)

                empty_png = self.client.get(f"/charts/{slug}.png?month=2025-07")
                self.assertEqual(empty_png.status_code, 200)
                self.assertEqual(empty_png["Content-Type"], "image/png")
                self.assertTrue(empty_png.content.startswith(PNG_SIGNATURE))

        self.assertEqual(blocker.writes, [])
        self.assertEqual(_table_snapshot(), before)

    def test_zero_actual_denominator_renders_unavailable_wape(self):
        for idx, cand in self.demand_cands["SWPP"].items():
            SourceRecord.objects.filter(pk=cand.source_record_id).update(raw_payload={"Demand (MW)": "0"})
            DemandObservation.objects.filter(pk=cand.pk).update(value_mw=0)
        sr.build_study_reliability(
            authorities=AUTHORITIES,
            target_start=self.target_start,
            target_end=self.target_end,
            enforce_full_year=False,
            verify_study_runs=False,
        )
        with _forbid_study_preparation(), self.patch_current_runs():
            resp = self.client.get("/?authority=SWPP&demand_quality=all")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "zero_actual_denominator")
        self.assertContains(resp, "Unavailable")

    def test_trace_views_resolve_full_lineage_exclusions_400_404_escaping_and_zero_writes(self):
        self.build_fixture()
        before = _table_snapshot()
        blocker = SqlWriteBlocker()

        erco_conflict_utc = self.instants[3].astimezone(UTC).isoformat().replace("+00:00", "Z")
        miso_missing_weather_utc = self.instants[4].astimezone(UTC).isoformat().replace("+00:00", "Z")
        swpp_excluded_utc = self.instants[1].astimezone(UTC).isoformat().replace("+00:00", "Z")

        with _forbid_study_preparation(), self.patch_current_runs(), connection.execute_wrapper(blocker):
            # 1. Bare /trace/ lookup form with top-error quick links and full study navigation.
            lookup_resp = self.client.get("/trace/")
            self.assertContains(lookup_resp, "Highest absolute-error hours in current runs", status_code=200)
            self.assertContains(lookup_resp, "/trace/SWPP/")
            self.assertContains(lookup_resp, reverse("study-models"))

            # 2. ERCO conflict hour (idx=3): 2 candidates, 1 conflict QualityIssue, 4 primary weather contributors @ 1/4!
            trace_erco = self.client.get(f"/trace/ERCO/{erco_conflict_utc}/")
            self.assertEqual(trace_erco.status_code, 200)
            for text in (
                "conflict",
                "Reviewed conflict",
                "9999",
                "3003",
                "3033",
                "KDFW",
                "KIAH",
                "KSAT",
                "KMAF",
                "1 / 4",
                "Synthetic EIA-930 BALANCE",
                "https://example.test/eia930/2025-balance.csv",
            ):
                self.assertContains(trace_erco, text)

            # Query-form dispatch to the same hour matches detail output.
            trace_query = self.client.get(f"/trace/?authority=ERCO&utc_hour={erco_conflict_utc}")
            self.assertEqual(trace_query.status_code, 200)
            self.assertEqual(trace_query.context["hour"].pk, trace_erco.context["hour"].pk)

            # 3. MISO missing weather hour (idx=4): shows insufficient_primaries + excluded KDTW & KMSY + selected KMSP!
            trace_miso = self.client.get(f"/trace/MISO/{miso_missing_weather_utc}/")
            self.assertEqual(trace_miso.status_code, 200)
            for text in ("insufficient_primaries", "KMSP", "KDTW", "KMSY", "excluded_no_reports"):
                self.assertContains(trace_miso, text)

            # 4. SWPP excluded DF hour (idx=1): retains unselected DF candidate & DF:no_decision without multiplying D.
            trace_swpp = self.client.get(f"/trace/SWPP/{swpp_excluded_utc}/")
            self.assertEqual(trace_swpp.status_code, 200)
            self.assertContains(trace_swpp, "DF:no_decision")
            self.assertContains(trace_swpp, "Excluded pair")

            # 5. Invalid /trace/ params return 400; out-of-window valid 2025 hour returns 404.
            for bad_url in (
                "/trace/ERCOT/2025-11-02T00:00:00Z/",
                "/trace/SWPP/2025-11-02T00:30:00Z/",
                "/trace/SWPP/2025-02-30T00:00:00Z/",
                "/trace/?authority=SWPP",
                "/trace/?utc_hour=2025-11-02T00:00:00Z",
                "/trace/?authority=SWPP&utc_hour=bad&extra=1",
            ):
                with self.subTest(bad_url=bad_url):
                    self.assertEqual(self.client.get(bad_url).status_code, 400)

            not_found = self.client.get("/trace/SWPP/2025-07-07T00:00:00Z/")
            self.assertContains(not_found, "Hour not found in prepared run (HTTP 404)", status_code=404)

        self.assertEqual(blocker.writes, [])
        self.assertEqual(_table_snapshot(), before)

    def test_trace_escapes_html_in_source_payload_locators_and_retrieval_urls(self):
        self.build_fixture()
        erco_utc = self.instants[0].astimezone(UTC).isoformat().replace("+00:00", "Z")
        target_cand = self.demand_cands["ERCO"][0]
        SourceRecord.objects.filter(pk=target_cand.source_record_id).update(
            raw_payload={"Demand (MW)": "<script>alert(1)</script>"},
            original_locator={"row": '<img src=x onerror="bad()">'},
        )
        SourceRetrieval.objects.filter(artifact=self.artifact).update(
            source_url='https://example.test/<script>evil()</script>',
        )
        with _forbid_study_preparation(), self.patch_current_runs():
            resp = self.client.get(f"/trace/ERCO/{erco_utc}/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertContains(resp, "&lt;img src=x")
        self.assertContains(resp, "&lt;script&gt;evil()&lt;/script&gt;")
        self.assertNotContains(resp, "<script>alert(1)</script>")
        self.assertNotContains(resp, "<script>evil()</script>")
        self.assertNotContains(resp, "<img src=x")

    def test_stale_run_after_new_candidate_returns_503_on_dashboard_chart_and_trace(self):
        self.build_fixture()
        alt_rec = self._new_record({"Demand (MW)": "1000"})
        DemandObservation.objects.create(
            series=self.series["SWPP", "D"],
            authority_hour=self.hours["SWPP"][0],
            source_record=alt_rec,
            source_value_field="Demand (MW)",
            value_mw=1000,
        )
        trace_utc = self.instants[0].astimezone(UTC).isoformat().replace("+00:00", "Z")
        before = _table_snapshot()
        blocker = SqlWriteBlocker()
        with _forbid_study_preparation(), self.patch_current_runs(), connection.execute_wrapper(blocker):
            dash = self.client.get("/")
            chart = self.client.get("/charts/temp_regime.png")
            trace = self.client.get(f"/trace/SWPP/{trace_utc}/")
        self.assertContains(dash, "stale_run", status_code=503)
        self.assertEqual(chart.status_code, 503)
        self.assertContains(trace, "stale_run", status_code=503)
        self.assertEqual(blocker.writes, [])
        self.assertEqual(_table_snapshot(), before)

    def test_demand_quality_filter_modes_validation_and_trace_badges(self):
        # Inject a 6-hour stale run on SWPP (idx 10..15, D=1020, within normal 1000..1047 range) before building runs.
        for idx in range(10, 16):
            cand = self.demand_cands["SWPP"][idx]
            DemandObservation.objects.filter(pk=cand.pk).update(value_mw=1020)
            SourceRecord.objects.filter(pk=cand.source_record_id).update(raw_payload={"Demand (MW)": "1020"})
        self.build_fixture()
        stale_utc = self.instants[10].astimezone(UTC).isoformat().replace("+00:00", "Z")
        clean_utc = self.instants[0].astimezone(UTC).isoformat().replace("+00:00", "Z")

        with _forbid_study_preparation(), self.patch_current_runs():
            resp_clean = self.client.get("/")
            resp_all = self.client.get("/?demand_quality=all")
            resp_flagged = self.client.get("/?demand_quality=flagged")
            resp_bad = self.client.get("/?demand_quality=invalid")
            chart_all = self.client.get("/charts/monthly_error.png?demand_quality=all")
            chart_bad = self.client.get("/charts/monthly_error.png?demand_quality=invalid")
            trace_flagged = self.client.get(f"/trace/SWPP/{stale_utc}/")
            trace_clean = self.client.get(f"/trace/SWPP/{clean_utc}/")

        self.assertContains(resp_clean, "<strong>6</strong> flagged demand anomaly hrs (6 stale-run, 0 outlier)", status_code=200)
        self.assertContains(resp_all, "All demand (raw, include flagged anomalies)", status_code=200)
        self.assertContains(resp_flagged, "Flagged demand anomalies only", status_code=200)
        self.assertContains(resp_flagged, "Stale run", status_code=200)
        self.assertEqual(resp_bad.status_code, 400)
        self.assertEqual(chart_all.status_code, 200)
        self.assertEqual(chart_all["Content-Type"], "image/png")
        self.assertEqual(chart_bad.status_code, 400)
        self.assertContains(trace_flagged, "demand_stale_run", status_code=200)
        self.assertContains(trace_clean, "Clean (no stale-run or outlier flag)", status_code=200)
