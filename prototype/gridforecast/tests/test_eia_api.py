"""Tests for strict HTTPS client guardrails and EIA Open Data API v2 fetch/import (ADR-0063)."""

from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase
import requests

from gridforecast.ingestion import eia_api
from gridforecast.ingestion.eia_csv import EIAInputError
from gridforecast.ingestion.http_client import (
    EIA_ALLOWED_HOSTS,
    HTTPClientError,
    NOAA_ALLOWED_HOSTS,
    fetch_https,
    redact_text,
    redact_url,
    validate_https_url,
)
from gridforecast.models import (
    AggregateGenerationObservation,
    Authority,
    AuthorityHour,
    BilateralInterchangeObservation,
    DemandObservation,
    FuelGenerationObservation,
    ImportRun,
    PreparationState,
    PublishedForecastObservation,
    QualityIssue,
    SelectionDecision,
    SourceArtifact,
    SourceRecord,
    SourceRetrieval,
    TotalInterchangeObservation,
)


class FakeResponse:
    def __init__(self, *, status_code=200, body=b"{}", headers=None, url="https://api.eia.gov/v2/test"):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {"Content-Type": "application/json", "Content-Length": str(len(body))}
        self.url = url
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for idx in range(0, len(self._body), chunk_size):
            yield self._body[idx:idx + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.handler(url, kwargs)

    def close(self):
        pass


class HTTPClientSecurityTests(SimpleTestCase):
    def test_redaction_and_url_allowlist(self):
        secret = "TOP_SECRET_EIA_TOKEN_123"
        raw_url = f"https://api.eia.gov/v2/electricity/rto/region-data/data/?api_key={secret}&frequency=hourly"
        cleaned = redact_url(raw_url, secret_values=(secret,))
        self.assertNotIn(secret, cleaned)
        self.assertNotIn("api_key", cleaned)
        self.assertEqual(cleaned, "https://api.eia.gov/v2/electricity/rto/region-data/data/?frequency=hourly")

        cleaned_text = redact_text(f"GET {raw_url} failed with token {secret}", secret_values=(secret,))
        self.assertNotIn(secret, cleaned_text)

        validate_https_url("https://api.eia.gov/v2/electricity/rto/region-data/data/", allowed_hosts=EIA_ALLOWED_HOSTS)
        validate_https_url("https://www.ncei.noaa.gov/oa/test.psv", allowed_hosts=NOAA_ALLOWED_HOSTS)

        for bad_url in (
            "http://api.eia.gov/v2/test",
            "https://evil.example.com/v2/test",
            "https://user:pass@api.eia.gov/v2/test",
            "https://api.eia.gov:8443/v2/test",
            "",
        ):
            with self.subTest(bad_url=bad_url), self.assertRaises(HTTPClientError) as err:
                validate_https_url(bad_url, allowed_hosts=EIA_ALLOWED_HOSTS)
            self.assertEqual(err.exception.code, "disallowed_url")

    def test_blocks_redirects_for_eia_and_handles_retry_and_redaction(self):
        secret = "SECRET_KEY_VALUE_XYZ"
        redirect_session = FakeSession(
            lambda url, kw: FakeResponse(
                status_code=302,
                headers={"Location": "https://other.example.com/steal"},
                url=url,
            )
        )
        with self.assertRaises(HTTPClientError) as err:
            fetch_https(
                "https://api.eia.gov/v2/electricity/rto/region-data/data/",
                allowed_hosts=EIA_ALLOWED_HOSTS,
                params=[("api_key", secret), ("frequency", "hourly")],
                allow_redirects=False,
                secret_values=(secret,),
                session=redirect_session,
            )
        self.assertEqual(err.exception.code, "redirect_blocked")
        self.assertNotIn(secret, str(err.exception))

        sleeps = []
        attempts = {"count": 0}

        def retry_handler(url, kw):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeResponse(status_code=429, headers={"Retry-After": "2"}, url=f"{url}?api_key={secret}")
            if attempts["count"] == 2:
                return FakeResponse(status_code=503, headers={}, url=f"{url}?api_key={secret}")
            return FakeResponse(
                status_code=200,
                body=b'{"ok":true}',
                headers={"Content-Type": "application/json", "X-Internal-Debug": "ignore"},
                url=f"{url}?api_key={secret}&frequency=hourly",
            )

        res = fetch_https(
            "https://api.eia.gov/v2/electricity/rto/region-data/data/",
            allowed_hosts=EIA_ALLOWED_HOSTS,
            params=[("api_key", secret), ("frequency", "hourly")],
            allow_redirects=False,
            secret_values=(secret,),
            session=FakeSession(retry_handler),
            sleep_fn=sleeps.append,
        )
        self.assertEqual(sleeps, [2.0, 2.0])
        self.assertNotIn(secret, res.source_url)
        self.assertNotIn(secret, res.final_url)
        self.assertEqual(res.http_headers, {"Content-Type": "application/json"})

        def fail_exc(url, kw):
            raise requests.ConnectionError(f"boom {url}?api_key={secret}")

        with self.assertRaises(HTTPClientError) as net_err:
            fetch_https(
                "https://api.eia.gov/v2/electricity/rto/region-data/data/",
                allowed_hosts=EIA_ALLOWED_HOSTS,
                params=[("api_key", secret)],
                max_retries=1,
                secret_values=(secret,),
                session=FakeSession(fail_exc),
                sleep_fn=lambda _d: None,
            )
        self.assertEqual(net_err.exception.code, "network_error")
        self.assertNotIn(secret, str(net_err.exception))

    def test_enforces_max_response_bytes(self):
        session = FakeSession(lambda url, kw: FakeResponse(status_code=200, body=b"x" * 64, url=url))
        with self.assertRaises(HTTPClientError) as err:
            fetch_https(
                "https://api.eia.gov/v2/electricity/rto/region-data/data/",
                allowed_hosts=EIA_ALLOWED_HOSTS,
                max_bytes=16,
                session=session,
            )
        self.assertEqual(err.exception.code, "response_too_large")


class EIAApiBundleAndImportTests(TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory(prefix="gf-eia-api-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.secret = "MY_LOCAL_EIA_SECRET_KEY"

    def _mock_eia_handler(self, pages_by_route):
        def handler(url, kwargs):
            params = dict(kwargs["params"])
            self.assertEqual(params["api_key"], self.secret)
            self.assertTrue(kwargs["verify"])
            self.assertFalse(kwargs["allow_redirects"])
            offset = int(params["offset"])
            for route_suffix, pages in pages_by_route.items():
                if url.endswith(route_suffix):
                    payload = pages[offset]
                    raw = json.dumps(payload).encode("utf-8")
                    return FakeResponse(
                        status_code=200,
                        body=raw,
                        url=f"{url}?api_key={self.secret}&offset={offset}",
                    )
            raise AssertionError(f"Unexpected URL: {url}")

        return handler

    def _standard_pages(self):
        # Window: 2025-11-02T05:00:00Z to 2025-11-02T07:00:00Z (includes DST fall-back in Central!)
        # Hour-ending API periods: 2025-11-02T06 (05:00Z) and 2025-11-02T07 (06:00Z).
        region_page_0 = {
            "response": {
                "total": "5",
                "data": [
                    {"period": "2025-11-02T06", "respondent": "SWPP", "type": "D", "value": 31000, "value-units": "megawatthours"},
                    {"period": "2025-11-02T06", "respondent": "SWPP", "type": "DF", "value": "30900", "value-units": "megawatthours"},
                ],
            }
        }
        region_page_2 = {
            "response": {
                "total": "5",
                "data": [
                    {"period": "2025-11-02T06", "respondent": "SWPP", "type": "NG", "value": 30800, "value-units": "megawatthours"},
                    {"period": "2025-11-02T06", "respondent": "SWPP", "type": "TI", "value": -200, "value-units": "megawatthours"},
                ],
            }
        }
        region_page_4 = {
            "response": {
                "total": "5",
                "data": [
                    {"period": "2025-11-02T07", "respondent": "SWPP", "type": "D", "value": None, "value-units": "megawatthours"},
                ],
            }
        }
        fuel_page_0 = {
            "response": {
                "total": "2",
                "data": [
                    {"period": "2025-11-02T06", "respondent": "SWPP", "fueltype": "WND", "value": 11400, "value-units": "megawatthours"},
                    {"period": "2025-11-02T07", "respondent": "SWPP", "fueltype": "NG", "value": "12.5", "value-units": "megawatthours"},
                ],
            }
        }
        interchange_page_0 = {
            "response": {
                "total": "2",
                "data": [
                    {"period": "2025-11-02T06", "fromba": "SWPP", "toba": "MISO", "value": -157, "value-units": "megawatthours"},
                    {"period": "2025-11-02T07", "fromba": "SWPP", "toba": "MISO", "value": -160, "value-units": "megawatthours"},
                ],
            }
        }
        return {
            "region-data/data/": {0: region_page_0, 2: region_page_2, 4: region_page_4},
            "fuel-type-data/data/": {0: fuel_page_0},
            "interchange-data/data/": {0: interchange_page_0},
        }

    def test_fetch_verify_import_and_idempotent_replay_across_all_families(self):
        bundle_dir = self.root / "eia-bundle"
        session = FakeSession(self._mock_eia_handler(self._standard_pages()))
        with patch.object(eia_api, "PAGE_LENGTH", 2):
            fetch_summary = eia_api.fetch_eia_api_bundle(
                start_utc="2025-11-02T05:00:00Z",
                end_utc="2025-11-02T07:00:00Z",
                authorities=("SWPP",),
                families=("region", "fuel", "interchange"),
                output_dir=bundle_dir,
                api_key=self.secret,
                session=session,
                sleep_fn=lambda _d: None,
            )

        self.assertEqual(fetch_summary["families"]["region"], {"reported_total": 5, "pages": 3})
        manifest_text = (bundle_dir / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn(self.secret, manifest_text)
        self.assertNotIn("api_key", manifest_text)

        # Exclusive output directory guard.
        with self.assertRaises(EIAInputError) as dup_err:
            eia_api.fetch_eia_api_bundle(
                start_utc="2025-11-02T05:00:00Z",
                end_utc="2025-11-02T07:00:00Z",
                authorities=("SWPP",),
                families=("region",),
                output_dir=bundle_dir,
                api_key=self.secret,
                session=session,
            )
        self.assertEqual(dup_err.exception.code, "output_exists")

        first = eia_api.import_eia_api_bundle(bundle_dir, base_dir=self.root)
        self.assertFalse(first["reused"])
        self.assertEqual(SelectionDecision.objects.count(), 0)
        self.assertEqual(Authority.objects.count(), 1)
        self.assertEqual(AuthorityHour.objects.count(), 2)
        self.assertEqual(DemandObservation.objects.get().value_mw, 31000)
        self.assertEqual(
            DemandObservation.objects.get().authority_hour.interval_start_utc,
            datetime(2025, 11, 2, 5, tzinfo=UTC),
        )
        self.assertEqual(PublishedForecastObservation.objects.get().value_mw, 30900)
        self.assertEqual(AggregateGenerationObservation.objects.get().value_mw, 30800)
        self.assertEqual(TotalInterchangeObservation.objects.get().value_mw, -200)
        self.assertEqual(FuelGenerationObservation.objects.get().value_mw, 11400)
        self.assertEqual(BilateralInterchangeObservation.objects.count(), 2)

        # Missing value creates QualityIssue(MISSING), fractional value creates UNSUPPORTED_PRECISION.
        self.assertEqual(QualityIssue.objects.filter(code=QualityIssue.Code.MISSING).count(), 1)
        self.assertEqual(QualityIssue.objects.filter(code=QualityIssue.Code.UNSUPPORTED_PRECISION).count(), 1)

        # Every persisted provenance and candidate row satisfies .full_clean().
        for model in (
            SourceArtifact,
            SourceRetrieval,
            ImportRun,
            SourceRecord,
            DemandObservation,
            PublishedForecastObservation,
            AggregateGenerationObservation,
            FuelGenerationObservation,
            TotalInterchangeObservation,
            BilateralInterchangeObservation,
            QualityIssue,
        ):
            for obj in model.objects.all():
                obj.full_clean()

        for retrieval in SourceRetrieval.objects.all():
            self.assertNotIn(self.secret, retrieval.source_url)
            self.assertNotIn("api_key", retrieval.source_url)

        # Idempotent replay performs zero writes and returns reused=True.
        record_count_before = SourceRecord.objects.count()
        replay = eia_api.import_eia_api_bundle(bundle_dir, base_dir=self.root)
        self.assertTrue(replay["reused"])
        self.assertEqual(SourceRecord.objects.count(), record_count_before)
        self.assertEqual(SelectionDecision.objects.count(), 0)

    def test_detects_missing_key_pagination_tamper_and_unsupported_values(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(EIAInputError) as key_err:
                eia_api.fetch_eia_api_bundle(
                    start_utc="2025-11-02T05:00:00Z",
                    end_utc="2025-11-02T06:00:00Z",
                    authorities=("SWPP",),
                    families=("region",),
                    output_dir=self.root / "no-key",
                )
            self.assertEqual(key_err.exception.code, "missing_api_key")

        # Mid-pagination total mismatch fails closed.
        bad_pages = {
            "region-data/data/": {
                0: {"response": {"total": "3", "data": [{"period": "2025-11-02T06", "respondent": "SWPP", "type": "D", "value": 10}]}},
                1: {"response": {"total": "4", "data": [{"period": "2025-11-02T06", "respondent": "SWPP", "type": "DF", "value": 20}]}},
            }
        }
        with patch.object(eia_api, "PAGE_LENGTH", 1), self.assertRaises(EIAInputError) as pag_err:
            eia_api.fetch_eia_api_bundle(
                start_utc="2025-11-02T05:00:00Z",
                end_utc="2025-11-02T06:00:00Z",
                authorities=("SWPP",),
                families=("region",),
                output_dir=self.root / "bad-pag",
                api_key=self.secret,
                session=FakeSession(self._mock_eia_handler(bad_pages)),
            )
        self.assertEqual(pag_err.exception.code, "pagination_error")

        # Unknown fueltype and unexpected value-units fail cleanly on import.
        bad_fuel_dir = self.root / "bad-fuel"
        bad_fuel_pages = {
            "fuel-type-data/data/": {
                0: {"response": {"total": "1", "data": [{"period": "2025-11-02T06", "respondent": "SWPP", "fueltype": "XYZ", "value": 100, "value-units": "megawatthours"}]}}
            }
        }
        eia_api.fetch_eia_api_bundle(
            start_utc="2025-11-02T05:00:00Z",
            end_utc="2025-11-02T06:00:00Z",
            authorities=("SWPP",),
            families=("fuel",),
            output_dir=bad_fuel_dir,
            api_key=self.secret,
            session=FakeSession(self._mock_eia_handler(bad_fuel_pages)),
        )
        with self.assertRaises(EIAInputError) as fuel_err:
            eia_api.import_eia_api_bundle(bad_fuel_dir)
        self.assertEqual(fuel_err.exception.code, "unsupported_fuel_code")

        bad_units_dir = self.root / "bad-units"
        bad_units_pages = {
            "region-data/data/": {
                0: {"response": {"total": "1", "data": [{"period": "2025-11-02T06", "respondent": "SWPP", "type": "D", "value": 100, "value-units": "gigawatthours"}]}}
            }
        }
        eia_api.fetch_eia_api_bundle(
            start_utc="2025-11-02T05:00:00Z",
            end_utc="2025-11-02T06:00:00Z",
            authorities=("SWPP",),
            families=("region",),
            output_dir=bad_units_dir,
            api_key=self.secret,
            session=FakeSession(self._mock_eia_handler(bad_units_pages)),
        )
        with self.assertRaises(EIAInputError) as units_err:
            eia_api.import_eia_api_bundle(bad_units_dir)
        self.assertEqual(units_err.exception.code, "unsupported_units")

        # Tampering with page file triggers hash_mismatch.
        (bad_units_dir / "region_page_0000.json.gz").write_bytes(b"corrupt")
        with self.assertRaises(EIAInputError) as hash_err:
            eia_api.verify_eia_api_bundle(bad_units_dir)
        self.assertEqual(hash_err.exception.code, "hash_mismatch")

    def test_guards_against_prepared_study_and_legacy_development_databases_and_cli_commands(self):
        bundle_dir = self.root / "cli-bundle"
        with patch.dict(os.environ, {"EIA_API_KEY": self.secret}):
            with patch.object(eia_api, "PAGE_LENGTH", 2):
                with patch(
                    "gridforecast.ingestion.http_client.requests.Session",
                    return_value=FakeSession(self._mock_eia_handler(self._standard_pages())),
                ):
                    call_command(
                        "fetch_eia_api",
                        "--start-utc",
                        "2025-11-02T05:00:00Z",
                        "--end-utc",
                        "2025-11-02T07:00:00Z",
                        "--authorities",
                        "SWPP",
                        "--families",
                        "region",
                        "--output-dir",
                        str(bundle_dir),
                        stdout=io.StringIO(),
                    )

        # Reject prepared study DB.
        PreparationState.objects.create(
            sequence=1,
            status=PreparationState.Status.IN_PROGRESS,
            stage="import_study_demand",
            snapshot_sha256="a" * 64,
            configuration_sha256="b" * 64,
            snapshot_evidence={},
            configuration={},
            started_at=datetime(2026, 12, 8, tzinfo=UTC),
        )
        with self.assertRaises(CommandError) as prep_err:
            call_command("import_eia_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertIn("prepared_study_database", str(prep_err.exception))
        PreparationState.objects.all().delete()

        # Reject legacy development-slice DB.
        art = SourceArtifact.objects.create(sha256="c" * 64, byte_size=1)
        ImportRun.objects.create(
            artifact=art,
            parser_name="eia930-balance-slice",
            parser_version="1",
            configuration_sha256="d" * 64,
            status=ImportRun.Status.SUCCEEDED,
            started_at=datetime(2026, 12, 8, tzinfo=UTC),
            finished_at=datetime(2026, 12, 8, tzinfo=UTC),
        )
        with self.assertRaises(CommandError) as dev_err:
            call_command("import_eia_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertIn("development_database", str(dev_err.exception))
        ImportRun.objects.all().delete()

        call_command("import_eia_api", "--bundle-dir", str(bundle_dir), stdout=io.StringIO())
        self.assertEqual(DemandObservation.objects.get().value_mw, 31000)

    def test_records_conflict_and_invalid_numeric_issues_and_retry_exhaustion(self):
        # Retry exhaustion on HTTP 429 fails closed without leaking api_key.
        secret = "RETRY_EXHAUST_SECRET"
        with self.assertRaises(HTTPClientError) as retry_err:
            fetch_https(
                "https://api.eia.gov/v2/electricity/rto/region-data/data/",
                allowed_hosts=EIA_ALLOWED_HOSTS,
                params=[("api_key", secret)],
                max_retries=1,
                secret_values=(secret,),
                session=FakeSession(lambda url, kw: FakeResponse(status_code=429, headers={"Retry-After": "1"}, url=url)),
                sleep_fn=lambda _d: None,
            )
        self.assertEqual(retry_err.exception.code, "http_status_error")
        self.assertNotIn(secret, str(retry_err.exception))

        # Conflicting values for same (series, hour) retain both candidates + QualityIssue(CONFLICT),
        # and malformed numeric text records QualityIssue(INVALID_NUMERIC).
        bundle_dir = self.root / "conflict-bundle"
        pages = {
            "region-data/data/": {
                0: {
                    "response": {
                        "total": "3",
                        "data": [
                            {"period": "2025-11-02T06", "respondent": "SWPP", "type": "D", "value": 31000, "value-units": "megawatthours"},
                            {"period": "2025-11-02T06", "respondent": "SWPP", "type": "D", "value": 31050, "value-units": "megawatthours"},
                            {"period": "2025-11-02T06", "respondent": "SWPP", "type": "DF", "value": "bad-num", "value-units": "megawatthours"},
                        ],
                    }
                }
            }
        }
        eia_api.fetch_eia_api_bundle(
            start_utc="2025-11-02T05:00:00Z",
            end_utc="2025-11-02T06:00:00Z",
            authorities=("SWPP",),
            families=("region",),
            output_dir=bundle_dir,
            api_key=self.secret,
            session=FakeSession(self._mock_eia_handler(pages)),
        )
        summary = eia_api.import_eia_api_bundle(bundle_dir)
        region_summary = summary["families"]["region"]
        self.assertEqual(region_summary["conflict_count"], 1)
        self.assertEqual(DemandObservation.objects.count(), 2)
        self.assertEqual(PublishedForecastObservation.objects.count(), 0)
        self.assertEqual(QualityIssue.objects.filter(code=QualityIssue.Code.CONFLICT).count(), 1)
        self.assertEqual(QualityIssue.objects.filter(code=QualityIssue.Code.INVALID_NUMERIC).count(), 1)
