"""Comprehensive tests for migration 0017 ERCO bounds, annual weather selection, and 3-authority proxies."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from fractions import Fraction
import hashlib
import io
import json
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from gridforecast import study_demand_selection as eia_review
from gridforecast import weather_proxies as proxies
from gridforecast import weather_selection as review
from gridforecast.ingestion import noaa_study
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_psv import identity, json_bytes
from gridforecast.ingestion.noaa_study_import import import_noaa_study
from gridforecast.models import (
    Authority, AuthorityHour, AuthorityWeatherHour, ImportRun, SourceArtifact, SourceRecord,
    StationHour, WeatherContributor, WeatherObservation, WeatherProxyDefinition, WeatherProxyMembership,
    WeatherProxyRun, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.tests.test_noaa_study import StudyNOAAFixtures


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


class ExactProxyTests(SimpleTestCase):
    def test_zero_one_two_three_station_values_and_exact_thirds(self):
        for values, numerator, denominator in (([], None, None), ([278], None, None),
                ([278, 228], 506, 20), ([278, 228, 278], 784, 30), ([100, -100], 0, 20), ([-100, -200, -300], -600, 30)):
            with self.subTest(values=values):
                result = proxies.proxy_value(values)
                self.assertEqual(result["contributor_count"], len(values))
                self.assertEqual((result["temperature_numerator"], result["temperature_denominator"]), (numerator, denominator))
                self.assertEqual(result["exclusion_reason"], "" if denominator else "insufficient_primaries")
        self.assertEqual(Fraction(784, 30), Fraction(392, 15))

    def test_unreviewed_units_or_out_of_range_values_are_rejected(self):
        for values in ([27.8, 22.8], [None], [True, 0], [-901, 0], [601, 0], [0, 0, 0, 0]):
            with self.subTest(values=values):
                with self.assertRaises(proxies.WeatherProxyError):
                    proxies.proxy_value(values)


class DefinitionClockTests(TestCase):
    def test_fall_back_local_hours_remain_distinct_canonical_utc_points(self):
        authority = Authority.objects.create(code="SWPP", name="Synthetic clock", operating_clock="America/Chicago")
        central = ZoneInfo("America/Chicago")
        first = datetime(2025, 11, 2, 1, tzinfo=central, fold=0)
        second = datetime(2025, 11, 2, 1, tzinfo=central, fold=1)
        config = {
            "version": "synthetic-clock",
            "scope": {
                "authority": "SWPP",
                "start_utc": first.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                "end_exclusive_utc": second.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            },
            "primary_count": 3,
            "minimum_stations": 2,
        }
        definition = WeatherProxyDefinition(
            authority=authority, version="synthetic-clock", start_utc=first, end_utc=second,
            primary_count=3, minimum_stations=2, configuration=config,
            configuration_sha256=configuration_identity(config)[1],
        )
        definition.full_clean()
        definition.save()
        definition.refresh_from_db()
        self.assertEqual(definition.end_utc - definition.start_utc, timedelta(hours=1))
        self.assertEqual(definition.start_utc.hour, 6)
        self.assertEqual(definition.end_utc.hour, 7)


class ERCOProxyConstraintTests(TestCase):
    def test_proxy_value_supports_erco_4_of_4_and_3_of_4_and_rejects_excess(self):
        self.assertEqual(
            proxies.proxy_value([100, 120, 140, 160], primary_count=4, minimum_stations=3),
            {"contributor_count": 4, "temperature_numerator": 520, "temperature_denominator": 40, "exclusion_reason": ""},
        )
        self.assertEqual(
            proxies.proxy_value([100, 120, 140], primary_count=4, minimum_stations=3),
            {"contributor_count": 3, "temperature_numerator": 360, "temperature_denominator": 30, "exclusion_reason": ""},
        )
        for vals in ([100, 120], [100], []):
            with self.subTest(vals=vals):
                self.assertEqual(
                    proxies.proxy_value(vals, primary_count=4, minimum_stations=3),
                    {
                        "contributor_count": len(vals),
                        "temperature_numerator": None,
                        "temperature_denominator": None,
                        "exclusion_reason": "insufficient_primaries",
                    },
                )
        for bad in ([0, 0, 0, 0, 0],):
            with self.assertRaises(proxies.WeatherProxyError):
                proxies.proxy_value(bad, primary_count=4, minimum_stations=3)
        with self.assertRaises(proxies.WeatherProxyError):
            proxies.proxy_value([0, 0, 0, 0])

    def test_authority_weather_hour_clean_and_db_check_constraints(self):
        start = datetime(2025, 1, 1, 0, tzinfo=UTC)
        end = datetime(2025, 1, 1, 2, tzinfo=UTC)
        swpp = Authority.objects.create(code="SWPP", name="SWPP", operating_clock="America/Chicago")
        erco = Authority.objects.create(code="ERCO", name="ERCO", operating_clock="America/Chicago")
        swpp_hour = AuthorityHour.objects.create(authority=swpp, interval_start_utc=start)
        erco_hour = AuthorityHour.objects.create(authority=erco, interval_start_utc=start)

        def make_run(authority, primary_count, minimum_stations, version):
            cfg = {
                "version": version,
                "scope": {
                    "authority": authority.code,
                    "start_utc": review._instant(start),
                    "end_exclusive_utc": review._instant(end),
                },
                "primary_count": primary_count,
                "minimum_stations": minimum_stations,
                "algorithm_version": proxies.STUDY_ALGORITHM,
            }
            defn = WeatherProxyDefinition(
                authority=authority, version=version, start_utc=start, end_utc=end,
                primary_count=primary_count, minimum_stations=minimum_stations,
                configuration=cfg, configuration_sha256=configuration_identity(cfg)[1],
            )
            defn.full_clean()
            defn.save()
            inp = {
                "definition_id": defn.pk,
                "definition_sha256": defn.configuration_sha256,
                "scope": cfg["scope"],
                "algorithm_version": proxies.STUDY_ALGORITHM,
            }
            run = WeatherProxyRun(
                definition=defn, input_evidence=inp, input_sha256=configuration_identity(inp)[1],
                algorithm_version=proxies.STUDY_ALGORITHM, created_at=timezone.now(), summary={"ok": True},
            )
            run.full_clean()
            run.save()
            return run

        swpp_run = make_run(swpp, 3, 2, "swpp-test-v1")
        erco_run = make_run(erco, 4, 3, "erco-test-v1")

        # Valid ERCO 2-of-4 insufficient_primaries passes clean() and DB constraints; numeric 2-of-4 fails clean().
        erco_two_missing = AuthorityWeatherHour(
            run=erco_run, authority_hour=erco_hour, contributor_count=2,
            temperature_numerator=None, temperature_denominator=None, exclusion_reason="insufficient_primaries",
        )
        erco_two_missing.full_clean()
        erco_two_missing.save()

        erco_two_numeric = AuthorityWeatherHour(
            run=erco_run, authority_hour=erco_hour, contributor_count=2,
            temperature_numerator=200, temperature_denominator=20, exclusion_reason="",
        )
        with self.assertRaises(ValidationError):
            erco_two_numeric.full_clean()

        # SWPP min=2 rejects 2 insufficient_primaries and rejects contributor_count=4.
        swpp_two_missing = AuthorityWeatherHour(
            run=swpp_run, authority_hour=swpp_hour, contributor_count=2,
            temperature_numerator=None, temperature_denominator=None, exclusion_reason="insufficient_primaries",
        )
        with self.assertRaises(ValidationError):
            swpp_two_missing.full_clean()

        swpp_four = AuthorityWeatherHour(
            run=swpp_run, authority_hour=swpp_hour, contributor_count=4,
            temperature_numerator=400, temperature_denominator=40, exclusion_reason="",
        )
        with self.assertRaises(ValidationError):
            swpp_four.full_clean()

        # DB check constraint rejects contributor_count=5.
        with self.assertRaises(IntegrityError), transaction.atomic():
            AuthorityWeatherHour.objects.filter(pk=erco_two_missing.pk).update(contributor_count=5)


class StudyWeatherFixtures(StudyNOAAFixtures):
    def setUp(self):
        super().setUp()
        self.warmup_start = datetime(2024, 12, 31, 22, 0, tzinfo=UTC)
        self.warmup_h2 = datetime(2024, 12, 31, 23, 0, tzinfo=UTC)
        self.target_start = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)
        self.target_h2 = datetime(2025, 1, 1, 1, 0, tzinfo=UTC)
        self.target_end = datetime(2025, 1, 1, 2, 0, tzinfo=UTC)
        self.expected_hours = (self.warmup_start, self.warmup_h2, self.target_start, self.target_h2)
        self.enterContext(patch.multiple(
            review, WARMUP_START=self.warmup_start, TARGET_START=self.target_start, TARGET_END=self.target_end,
        ))

    def _row(self, instant, updates=None):
        payload = {
            "DATE": f"{instant:%Y-%m-%dT%H:%M:%S}",
            "Year": f"{instant.year}",
            "Month": f"{instant.month:02d}",
            "Day": f"{instant.day:02d}",
            "Hour": f"{instant.hour:02d}",
            "Minute": f"{instant.minute:02d}",
        }
        if updates:
            payload.update(updates)
        return payload

    def default_overrides(self):
        w1, w2, t1, t2 = self.expected_hours
        return {
            # SWPP primaries: 22Z -> 3/3 (10,20,30); 23Z -> 2/3 (KOMA rejected); 00Z -> 3/3 (KOKC FM16 wins); 01Z -> 1/3
            ("KOKC", 2024): [
                self._row(w1, {"temperature": "10.0"}),
                self._row(w2, {"temperature": "12.0"}),
            ],
            ("KOKC", 2025): [
                self._row(t1.replace(minute=10), {"temperature": "5.0", "temperature_Report_Type": "FM15"}),
                self._row(t1.replace(minute=50), {"temperature": "15.0", "temperature_Report_Type": "FM16"}),
                # t2 missing (no reports)
            ],
            ("KICT", 2024): [
                self._row(w1, {"temperature": "20.0"}),
                self._row(w2, {"temperature": "18.0"}),
            ],
            ("KICT", 2025): [
                self._row(t1.replace(minute=30), {"temperature": "20.0"}),
                self._row(t2.replace(minute=15), {"temperature": "25.0"}),
            ],
            ("KOMA", 2024): [
                self._row(w1, {"temperature": "30.0"}),
                self._row(w2, {"temperature": "15.0", "temperature_Quality_Code": "7"}),
            ],
            ("KOMA", 2025): [
                self._row(t1.replace(minute=40), {"temperature": "25.0"}),
                self._row(t2.replace(minute=10), {"temperature": ""}),
            ],
            # SWPP backup KAMA
            ("KAMA", 2024): [self._row(w1, {"temperature": "9.0"}), self._row(w2, {"temperature": "9.5"})],
            ("KAMA", 2025): [self._row(t1, {"temperature": "10.0"}), self._row(t2, {"temperature": "10.5"})],
            # MISO primaries: 22Z -> 3/3; 23Z -> 2/3; 00Z -> 3/3; 01Z -> 0/3 (no reports + FM12 rejected)
            ("KMSP", 2024): [self._row(w1, {"temperature": "-5.0"}), self._row(w2, {"temperature": "-4.0"})],
            ("KMSP", 2025): [self._row(t1, {"temperature": "-3.0"}), self._row(t2, {"temperature": "-2.0", "temperature_Report_Type": "FM12"})],
            ("KDTW", 2024): [self._row(w1, {"temperature": "-1.0"}), self._row(w2, {"temperature": "0.0"})],
            ("KDTW", 2025): [self._row(t1, {"temperature": "1.0"})],
            ("KMSY", 2024): [self._row(w1, {"temperature": "15.0"}), self._row(w2, {"temperature": "16.0", "temperature_Report_Type": "SOD"})],
            ("KMSY", 2025): [self._row(t1, {"temperature": "17.0"})],
            # MISO backup KIND
            ("KIND", 2024): [self._row(w1, {"temperature": "2.0"})],
            ("KIND", 2025): [self._row(t1, {"temperature": "3.0"})],
            # ERCO primaries: 22Z -> 4/4 (520/40); 23Z -> 3/4 (KMAF missing); 00Z -> 2/4 insufficient_primaries; 01Z -> 4/4 true zero
            ("KDFW", 2024): [self._row(w1, {"temperature": "10.0"}), self._row(w2, {"temperature": "11.0"})],
            ("KDFW", 2025): [self._row(t1, {"temperature": "12.0"}), self._row(t2, {"temperature": "-10.0"})],
            ("KIAH", 2024): [self._row(w1, {"temperature": "12.0"}), self._row(w2, {"temperature": "13.0"})],
            ("KIAH", 2025): [self._row(t1, {"temperature": "14.0"}), self._row(t2, {"temperature": "10.0"})],
            ("KSAT", 2024): [self._row(w1, {"temperature": "14.0"}), self._row(w2, {"temperature": "15.0"})],
            ("KSAT", 2025): [
                self._row(t1, {"temperature": "16.0", "temperature_Measurement_Code": "E"}),
                self._row(t2, {"temperature": "-5.0"}),
            ],
            ("KMAF", 2024): [self._row(w1, {"temperature": "16.0"}), self._row(w2, {"temperature": ""})],
            ("KMAF", 2025): [self._row(t2, {"temperature": "5.0"})],
            # ERCO backup KAUS
            ("KAUS", 2024): [self._row(w1, {"temperature": "19.0"}), self._row(w2, {"temperature": "20.0"})],
            ("KAUS", 2025): [self._row(t1, {"temperature": "21.0"}), self._row(t2, {"temperature": "22.0"})],
        }

    def prepare(self, *, psv_overrides=None, create_spines=True, approve=False, output_subdir=None):
        overrides = self.default_overrides()
        if psv_overrides:
            overrides.update(psv_overrides)
        self.build_inputs(psv_overrides=overrides)
        if output_subdir is not None:
            self.output = self.root / output_subdir
        pkg_summary = self.build_pkg()
        import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        if create_spines:
            for code, clock in (
                ("SWPP", Authority.OperatingClock.CENTRAL),
                ("MISO", Authority.OperatingClock.FIXED_EST),
                ("ERCO", Authority.OperatingClock.CENTRAL),
            ):
                auth, _ = Authority.objects.get_or_create(code=code, defaults={"name": code, "operating_clock": clock})
                AuthorityHour.objects.bulk_create([
                    AuthorityHour(authority=auth, interval_start_utc=hr) for hr in self.expected_hours
                ])
        if approve:
            inspected = review.inspect_noaa_study_selection(directory=self.output, base_dir=settings.BASE_DIR)
            approval_path = self.root / "approval.json"
            self.write_approval_file(approval_path, inspected)
            review.apply_noaa_study_selection_approval(approval_path, directory=self.output, base_dir=settings.BASE_DIR)
        return pkg_summary

    def write_approval_file(self, path, inspected, *, include_eia=True):
        payload = {
            "schema_version": review.STUDY_APPROVAL_MANIFEST_SCHEMA,
            "noaa_weather": {
                "noaa_manifest_sha256": inspected["noaa_manifest_sha256"],
                "policy_version": review.POLICY,
                "evidence_sha256": inspected["evidence_sha256"],
                "counts": inspected["counts"],
                "rejection_reasons": inspected["rejection_reasons"],
                "reviewer": "Isolated test reviewer",
                "reason": "Approve compact annual weather fixture",
                "approved_at_utc": "2026-11-20T20:30:00+00:00",
            },
        }
        if include_eia:
            payload["eia_manifest_sha256"] = "a" * 64
            payload["cohorts"] = {
                "demand_forecast": {
                    "policy_version": eia_review.APPROVAL_POLICY,
                    "evidence_sha256": "b" * 64,
                    "counts": {
                        "expected": 1, "proposed_selection": 1, "reported_blank": 0,
                        "absent_source_hour": 0, "rejected_candidate": 0, "unreviewed_or_blocked": 0,
                    },
                    "absent_by_series": {},
                    "reviewer": "Isolated test reviewer",
                    "reason": "Dummy EIA entry",
                    "approved_at_utc": "2026-11-20T20:30:00+00:00",
                },
            }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path


class StudyWeatherSelectionAndProxiesTests(StudyWeatherFixtures, TransactionTestCase):
    def test_inspect_export_apply_replay_and_db_independent_digest(self):
        self.prepare(output_subdir="noaa-2025-clean")

        inspect_out = io.StringIO()
        call_command("apply_noaa_study_selection", "--inspect", f"--package-dir={self.output}", stdout=inspect_out)
        inspected = json.loads(inspect_out.getvalue())
        self.assertEqual(inspected["counts"], {
            "expected_station_hours": 52,
            "selected": 40,
            "excluded_no_reports": 6,
            "excluded_rejected_only": 6,
            "blocked": 0,
        })
        self.assertEqual(inspected["rejection_reasons"], {
            "measurement_code": 1,
            "numeric_missing": 2,
            "quality_code": 1,
            "report_type": 2,
        })

        summary_path = self.root / "noaa_summary.json"
        call_command(
            "apply_noaa_study_selection", f"--export-summary={summary_path}",
            f"--package-dir={self.output}", stdout=io.StringIO(),
        )
        with self.assertRaisesMessage(CommandError, "no overwrite"):
            call_command(
                "apply_noaa_study_selection", f"--export-summary={summary_path}",
                f"--package-dir={self.output}", stdout=io.StringIO(),
            )

        approval_path = self.write_approval_file(self.root / "review_approvals.json", inspected, include_eia=True)
        parsed_eia, target_cohorts = eia_review._parse_approval_manifest(approval_path, cohorts=None)
        self.assertEqual(target_cohorts, ("demand_forecast",))
        self.assertIn("noaa_weather", parsed_eia)

        apply_out = io.StringIO()
        call_command(
            "apply_noaa_study_selection", f"--apply-approval={approval_path}",
            f"--package-dir={self.output}", stdout=apply_out,
        )
        applied = json.loads(apply_out.getvalue())
        self.assertFalse(applied["reused"])
        self.assertEqual(applied["created_decisions"], 52)
        self.assertEqual(applied["verified_decisions"], 52)
        self.assertEqual(WeatherSelectionDecision.objects.count(), 52)
        for dec in WeatherSelectionDecision.objects.all():
            dec.full_clean()

        # Verify warm replay performs zero SQL INSERT/UPDATE/DELETE statements.
        decisions_before = list(WeatherSelectionDecision.objects.order_by("pk").values())
        writes = []

        def record_writes(execute, sql, params, many, context):
            verb = sql.lstrip().split()[0].upper()
            if verb in ("INSERT", "UPDATE", "DELETE"):
                writes.append(verb)
            return execute(sql, params, many, context)

        replay_out = io.StringIO()
        with connection.execute_wrapper(record_writes):
            call_command(
                "apply_noaa_study_selection", f"--apply-approval={approval_path}",
                f"--package-dir={self.output}", stdout=replay_out,
            )
        replayed = json.loads(replay_out.getvalue())
        self.assertTrue(replayed["reused"])
        self.assertEqual(replayed["created_decisions"], 0)
        self.assertEqual(writes, [])
        self.assertEqual(list(WeatherSelectionDecision.objects.order_by("pk").values()), decisions_before)

        kokc = WeatherStation.objects.get(ghcnh_id="USW00013967")
        koma = WeatherStation.objects.get(ghcnh_id="USW00014942")
        selected_cand, status = review.study_current_selection(
            station=kokc, interval_start_utc=self.target_start, directory=self.output, base_dir=settings.BASE_DIR,
        )
        self.assertEqual(status, "selected")
        self.assertEqual(selected_cand.temperature_tenths_c, 150)  # FM16 00:50 beats FM15 00:10
        self.assertEqual(
            review.study_current_selection(
                station=koma, interval_start_utc=self.warmup_h2, directory=self.output, base_dir=settings.BASE_DIR,
            ),
            (None, "excluded"),
        )

        # DB-PK independence check: clear DB, seed an offset artifact/record, re-import, and verify identical digest.
        WeatherSelectionDecision.objects.all().delete()
        WeatherObservation.objects.all().delete()
        SourceRecord.objects.all().delete()
        ImportRun.objects.all().delete()
        offset_art = SourceArtifact.objects.create(sha256="9" * 64, byte_size=1)
        offset_run = ImportRun.objects.create(
            artifact=offset_art, parser_name="offset-seed", parser_version="1", configuration_sha256="8" * 64,
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(), record_count=0,
        )
        SourceRecord.objects.create(import_run=offset_run, locator="offset-rec", raw_payload={})
        import_noaa_study(self.output, base_dir=settings.BASE_DIR)
        shifted_inspected = review.inspect_noaa_study_selection(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(shifted_inspected["evidence_sha256"], inspected["evidence_sha256"])
        self.assertEqual(shifted_inspected["counts"], inspected["counts"])

    def test_selection_blocking_tampering_rollback_and_dev_guard(self):
        # 1. Conflicting raw identity blocks apply.
        self.prepare(psv_overrides={
            ("KOKC", 2025): [
                self._row(self.target_start.replace(minute=10), {"temperature": "15.0"}),
                self._row(self.target_start.replace(minute=10), {"temperature": "16.0"}),
            ],
        })
        inspected_conflict = review.inspect_noaa_study_selection(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(inspected_conflict["counts"]["blocked"], 1)
        bad_path = self.root / "conflict_approval.json"
        self.write_approval_file(bad_path, inspected_conflict, include_eia=False)
        with self.assertRaisesMessage(CommandError, "blocked slots"):
            call_command(
                "apply_noaa_study_selection", f"--apply-approval={bad_path}",
                f"--package-dir={self.output}", stdout=io.StringIO(),
            )

        # Reset clean cohort.
        WeatherSelectionDecision.objects.all().delete()
        WeatherObservation.objects.all().delete()
        SourceRecord.objects.all().delete()
        ImportRun.objects.all().delete()
        WeatherStation.objects.all().delete()
        AuthorityHour.objects.all().delete()
        Authority.objects.all().delete()
        self.prepare(output_subdir="noaa-2025-clean")
        inspected = review.inspect_noaa_study_selection(directory=self.output, base_dir=settings.BASE_DIR)
        approval_path = self.write_approval_file(self.root / "approval.json", inspected)

        # 2. Failed run & orphaned SourceRecord detection.
        req_run = ImportRun.objects.filter(parser_name="noaa-ghcnh-study-2025").first()
        ImportRun.objects.filter(pk=req_run.pk).update(status=ImportRun.Status.FAILED)
        with self.assertRaisesMessage(CommandError, "cannot be verified"):
            call_command(
                "apply_noaa_study_selection", f"--apply-approval={approval_path}",
                f"--package-dir={self.output}", stdout=io.StringIO(),
            )
        ImportRun.objects.filter(pk=req_run.pk).update(status=ImportRun.Status.SUCCEEDED)

        orphan = SourceRecord.objects.create(import_run=req_run, locator="synthetic-orphan", raw_payload={})
        with self.assertRaisesMessage(CommandError, "cannot be verified"):
            call_command("apply_noaa_study_selection", "--inspect", f"--package-dir={self.output}", stdout=io.StringIO())
        orphan.delete()

        # 3. Mid-batch change triggers atomic rollback.
        real_append = review._append_study_decisions
        kokc = WeatherStation.objects.get(ghcnh_id="USW00013967")
        cand = WeatherObservation.objects.filter(station=kokc, observed_at_utc__gte=self.target_start).first()
        other_rec = cand.source_record

        def mutate_mid_batch(*args, **kwargs):
            real_append(*args, **kwargs)
            SourceRecord.objects.create(import_run=other_rec.import_run, locator="mid-batch-extra", raw_payload={})

        with patch.object(review, "_append_study_decisions", side_effect=mutate_mid_batch):
            with self.assertRaisesMessage(CommandError, "Orphaned study weather SourceRecord detected"):
                call_command(
                    "apply_noaa_study_selection", f"--apply-approval={approval_path}",
                    f"--package-dir={self.output}", stdout=io.StringIO(),
                )
        self.assertEqual(WeatherSelectionDecision.objects.count(), 0)
        SourceRecord.objects.filter(locator="mid-batch-extra").delete()

        # 4. Apply cleanly, then verify duplicate candidate staleness, intervening sequence=2, and dev-DB guard.
        call_command(
            "apply_noaa_study_selection", f"--apply-approval={approval_path}",
            f"--package-dir={self.output}", stdout=io.StringIO(),
        )
        cand_run = other_rec.import_run
        dup_cfg = {**cand_run.configuration, "homr_stored_sha256": cand_run.configuration["homr_sha256"]}
        dup_run = ImportRun.objects.create(
            artifact=cand_run.artifact,
            parser_name=cand_run.parser_name,
            parser_version=cand_run.parser_version,
            configuration=dup_cfg,
            configuration_sha256=configuration_identity(dup_cfg)[1],
            status=ImportRun.Status.SUCCEEDED,
            started_at=timezone.now(),
            finished_at=timezone.now(),
            record_count=1,
        )
        dup_rec = SourceRecord.objects.create(
            import_run=dup_run,
            locator=other_rec.locator,
            raw_payload=other_rec.raw_payload,
            original_locator=other_rec.original_locator,
        )
        dup_obs = WeatherObservation.objects.create(
            station=cand.station,
            source_record=dup_rec,
            observed_at_utc=cand.observed_at_utc,
            report_type=cand.report_type,
            source_code=cand.source_code,
            source_station_id=cand.source_station_id,
            temperature_tenths_c=cand.temperature_tenths_c,
        )
        self.assertEqual(
            review.study_current_selection(
                station=kokc, interval_start_utc=self.target_start, directory=self.output, base_dir=settings.BASE_DIR,
            ),
            (None, "stale_evidence"),
        )
        dup_obs.delete()
        dup_rec.delete()
        dup_run.delete()

        latest = WeatherSelectionDecision.objects.filter(station=kokc, interval_start_utc=self.target_start).first()
        WeatherSelectionDecision.objects.create(
            station=kokc, interval_start_utc=self.target_start, sequence=2, outcome="excluded", candidate=None,
            reviewed_evidence={**latest.reviewed_evidence, "proposed_outcome": "excluded", "proposed_candidate_id": None},
            evidence_sha256=configuration_identity({
                **latest.reviewed_evidence, "proposed_outcome": "excluded", "proposed_candidate_id": None,
            })[1],
            reviewer="Intervening reviewer", reason="Added sequence=2", decided_at=timezone.now(),
        )
        with self.assertRaisesMessage(CommandError, "intervening"):
            call_command(
                "apply_noaa_study_selection", f"--apply-approval={approval_path}",
                f"--package-dir={self.output}", stdout=io.StringIO(),
            )
        WeatherSelectionDecision.objects.filter(sequence=2).delete()

        # 5. Dev-DB parser guard rejects study selection.
        ImportRun.objects.create(
            artifact=req_run.artifact, parser_name="noaa-ghcnh-station-slice", parser_version="1",
            configuration={"dev": True}, configuration_sha256=configuration_identity({"dev": True})[1],
            status=ImportRun.Status.SUCCEEDED, started_at=timezone.now(), finished_at=timezone.now(), record_count=0,
        )
        with self.assertRaisesMessage(CommandError, "Use the separate study database"):
            call_command("apply_noaa_study_selection", "--inspect", f"--package-dir={self.output}", stdout=io.StringIO())

    def test_three_authority_proxies_erco_levels_backups_excluded_and_replay(self):
        self.prepare(approve=True)

        out = io.StringIO()
        call_command("build_study_weather_proxies", f"--package-dir={self.output}", stdout=out)
        result = json.loads(out.getvalue())
        self.assertFalse(result["reused"])
        self.assertEqual(result["authorities"], ["SWPP", "MISO", "ERCO"])

        self.assertEqual(WeatherProxyDefinition.objects.count(), 3)
        self.assertEqual(WeatherProxyMembership.objects.count(), 10)
        self.assertEqual(WeatherProxyRun.objects.count(), 3)
        self.assertEqual(StationHour.objects.count(), 40)
        self.assertEqual(AuthorityWeatherHour.objects.count(), 12)

        # Backups KAMA, KIND, KAUS are explicitly reviewed in WeatherSelectionDecision but excluded from proxy graph.
        for backup_id in ("USW00023047", "USW00093819", "USW00013904"):
            st = WeatherStation.objects.get(ghcnh_id=backup_id)
            self.assertEqual(WeatherSelectionDecision.objects.filter(station=st).count(), 4)
            self.assertFalse(WeatherProxyMembership.objects.filter(station=st).exists())
            self.assertFalse(StationHour.objects.filter(station=st).exists())

        # Check exact SWPP outcomes: 22Z=3/3(20.0C), 23Z=2/3(15.0C), 00Z=3/3(20.0C), 01Z=1/3(None)
        swpp_hours = {
            h.authority_hour.interval_start_utc.astimezone(UTC): h
            for h in AuthorityWeatherHour.objects.filter(run__definition__authority__code="SWPP").select_related("authority_hour")
        }
        self.assertEqual(swpp_hours[self.warmup_start].temperature_c, Fraction(600, 30))
        self.assertEqual(swpp_hours[self.warmup_h2].contributor_count, 2)
        self.assertEqual(swpp_hours[self.warmup_h2].temperature_c, Fraction(300, 20))
        self.assertEqual(swpp_hours[self.target_start].temperature_c, Fraction(600, 30))
        self.assertIsNone(swpp_hours[self.target_h2].temperature_c)
        self.assertEqual(swpp_hours[self.target_h2].exclusion_reason, "insufficient_primaries")

        # Check exact ERCO outcomes: 22Z=4/4(13.0C, 1/4 weights), 23Z=3/4(1/3), 00Z=2/4 insufficient(None weights!), 01Z=4/4(0/40)
        erco_hours = {
            h.authority_hour.interval_start_utc.astimezone(UTC): h
            for h in AuthorityWeatherHour.objects.filter(run__definition__authority__code="ERCO").select_related("authority_hour")
        }
        h_4of4 = erco_hours[self.warmup_start]
        self.assertEqual((h_4of4.contributor_count, h_4of4.temperature_numerator, h_4of4.temperature_denominator), (4, 520, 40))
        self.assertEqual(
            list(WeatherContributor.objects.filter(authority_weather_hour=h_4of4).values_list(
                "effective_weight_numerator", "effective_weight_denominator",
            )),
            [(1, 4), (1, 4), (1, 4), (1, 4)],
        )

        h_3of4 = erco_hours[self.warmup_h2]
        self.assertEqual((h_3of4.contributor_count, h_3of4.temperature_numerator, h_3of4.temperature_denominator), (3, 390, 30))
        self.assertEqual(
            list(WeatherContributor.objects.filter(authority_weather_hour=h_3of4).values_list(
                "effective_weight_numerator", "effective_weight_denominator",
            )),
            [(1, 3), (1, 3), (1, 3)],
        )

        h_2of4 = erco_hours[self.target_start]
        self.assertEqual((h_2of4.contributor_count, h_2of4.temperature_numerator, h_2of4.temperature_denominator), (2, None, None))
        self.assertEqual(h_2of4.exclusion_reason, "insufficient_primaries")
        self.assertEqual(
            list(WeatherContributor.objects.filter(authority_weather_hour=h_2of4).values_list(
                "effective_weight_numerator", "effective_weight_denominator",
            )),
            [(None, None), (None, None)],
        )

        h_zero = erco_hours[self.target_h2]
        self.assertEqual((h_zero.contributor_count, h_zero.temperature_numerator, h_zero.temperature_denominator, h_zero.temperature_c),
                         (4, 0, 40, Fraction(0)))

        # full_clean() passes on every created row across all 6 proxy tables.
        for model in (
            WeatherProxyDefinition, WeatherProxyMembership, WeatherProxyRun,
            StationHour, AuthorityWeatherHour, WeatherContributor,
        ):
            for obj in model.objects.all():
                obj.full_clean()

        # Verify zero-write replay and zero-write current_study_weather_proxy_runs().
        writes = []

        def record_writes(execute, sql, params, many, context):
            verb = sql.lstrip().split()[0].upper()
            if verb in ("INSERT", "UPDATE", "DELETE"):
                writes.append(verb)
            return execute(sql, params, many, context)

        replay_out = io.StringIO()
        with connection.execute_wrapper(record_writes):
            call_command("build_study_weather_proxies", f"--package-dir={self.output}", stdout=replay_out)
            statuses = proxies.current_study_weather_proxy_runs(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(writes, [])
        self.assertTrue(json.loads(replay_out.getvalue())["reused"])
        self.assertEqual({k: status for k, (_, status) in statuses.items()}, {"SWPP": "current", "MISO": "current", "ERCO": "current"})

    def test_proxy_errors_sequence2_new_run_tamper_and_rollback(self):
        # 1. Raw import without review fails with missing_review and writes nothing.
        self.prepare(approve=False)
        before_statuses = proxies.current_study_weather_proxy_runs(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual({k: s for k, (_, s) in before_statuses.items()}, {"SWPP": "missing_review", "MISO": "missing_review", "ERCO": "missing_review"})
        with self.assertRaises(proxies.WeatherProxyError) as err:
            proxies.build_study_weather_proxies(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "missing_review")
        self.assertEqual(WeatherProxyDefinition.objects.count(), 0)

        # Approve cleanly.
        inspected = review.inspect_noaa_study_selection(directory=self.output, base_dir=settings.BASE_DIR)
        approval_path = self.write_approval_file(self.root / "approval.json", inspected)
        review.apply_noaa_study_selection_approval(approval_path, directory=self.output, base_dir=settings.BASE_DIR)

        # 2. Outer transaction rejected cleanly.
        with transaction.atomic():
            with self.assertRaises(proxies.WeatherProxyError) as err:
                proxies.build_study_weather_proxies(directory=self.output, base_dir=settings.BASE_DIR)
            self.assertEqual(err.exception.code, "outer_transaction")

        # 3. Missing AuthorityHour spine rejects cleanly.
        extra_hr = AuthorityHour.objects.get(authority__code="ERCO", interval_start_utc=self.target_h2)
        AuthorityHour.objects.filter(pk=extra_hr.pk).delete()
        with self.assertRaises(proxies.WeatherProxyError) as err:
            proxies.build_study_weather_proxies(directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "incomplete_spine")
        self.assertEqual(WeatherProxyDefinition.objects.count(), 0)
        AuthorityHour.objects.create(authority=Authority.objects.get(code="ERCO"), interval_start_utc=self.target_h2)

        # 4. Mid-build evidence change rolls back everything atomically.
        real_prep = proxies._prepare_study_authorities
        calls = 0

        def mutate_prep(*args, **kwargs):
            nonlocal calls
            calls += 1
            res = real_prep(*args, **kwargs)
            if calls == 2:
                res["ERCO"]["station_streams"]["KDFW"]["station_decision_stream_sha256"] = "0" * 64
            return res

        with patch.object(proxies, "_prepare_study_authorities", side_effect=mutate_prep):
            with self.assertRaises(proxies.WeatherProxyError) as err:
                proxies.build_study_weather_proxies(directory=self.output, base_dir=settings.BASE_DIR)
            self.assertEqual(err.exception.code, "changed_during_build")
        self.assertEqual(WeatherProxyDefinition.objects.count(), 0)

        # 5. Normal build, then sequence=2 re-review creates separate run and preserves old run.
        first = proxies.build_study_weather_proxies(authorities=("SWPP",), directory=self.output, base_dir=settings.BASE_DIR)
        old_run = WeatherProxyRun.objects.get(pk=first["runs"]["SWPP"]["run_id"])
        old_slots = list(StationHour.objects.filter(run=old_run).order_by("pk").values())

        kokc = WeatherStation.objects.get(ghcnh_id="USW00013967")
        prev_dec = WeatherSelectionDecision.objects.get(station=kokc, interval_start_utc=self.warmup_start, sequence=1)
        WeatherSelectionDecision.objects.create(
            station=kokc, interval_start_utc=self.warmup_start, sequence=2, outcome=prev_dec.outcome,
            candidate_id=prev_dec.candidate_id, reviewed_evidence=prev_dec.reviewed_evidence,
            evidence_sha256=prev_dec.evidence_sha256, review_report_sha256=prev_dec.review_report_sha256,
            reviewer="Second reviewer", reason="Explicit sequence 2 confirmation", decided_at=timezone.now(),
        )
        self.assertEqual(
            proxies.current_study_weather_proxy_runs(authorities=("SWPP",), directory=self.output, base_dir=settings.BASE_DIR)["SWPP"],
            (None, "stale_run"),
        )
        second = proxies.build_study_weather_proxies(authorities=("SWPP",), directory=self.output, base_dir=settings.BASE_DIR)
        self.assertFalse(second["reused"])
        self.assertNotEqual(second["runs"]["SWPP"]["run_id"], old_run.pk)
        self.assertEqual(WeatherProxyRun.objects.count(), 2)
        old_run.refresh_from_db()
        self.assertEqual(old_slots, list(StationHour.objects.filter(run=old_run).order_by("pk").values()))

        # 6. Graph corruption detected without repairing.
        awh = AuthorityWeatherHour.objects.filter(run_id=second["runs"]["SWPP"]["run_id"]).first()
        AuthorityWeatherHour.objects.filter(pk=awh.pk).update(temperature_numerator=999999)
        self.assertEqual(
            proxies.current_study_weather_proxy_runs(authorities=("SWPP",), directory=self.output, base_dir=settings.BASE_DIR)["SWPP"],
            (None, "graph_corrupt"),
        )
        with self.assertRaises(proxies.WeatherProxyError) as err:
            proxies.build_study_weather_proxies(authorities=("SWPP",), directory=self.output, base_dir=settings.BASE_DIR)
        self.assertEqual(err.exception.code, "graph_corrupt")
