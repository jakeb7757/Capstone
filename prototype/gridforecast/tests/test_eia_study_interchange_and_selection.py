import gzip
import hashlib
import io
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone

from gridforecast import study_demand_selection as review
from gridforecast.ingestion import eia_study_demand as importer
from gridforecast.ingestion.eia_csv import (
    CSV_CONTRACT, INTERCHANGE_CONTRACT, EIAInputError, csv_records, sha256,
)
from gridforecast.ingestion.eia_study import (
    AUTHORITIES, BILATERAL_COUNTERPARTIES, MANIFEST_NAME, PARENTS, STUDY_DIRECTORY, TARGET_START,
    TI_BALANCE_PAYLOAD_COLUMNS, StudyDemandRow, StudyDemandSource, _verify_csv, read_eia_study_bilateral,
    read_eia_study_total_interchange,
)
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, BilateralInterchangeObservation, DemandObservation,
    FuelGenerationObservation, ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision,
    SeriesDefinition, SourceArtifact, SourceRecord, SourceRetrieval, TotalInterchangeObservation,
)
from gridforecast.models.electricity import BILATERAL_COUNTERPARTY_FIELD, BILATERAL_INTERCHANGE_FIELD
from gridforecast.selection import current_selection, evidence_snapshot, record_decision


class StudyInterchangeSourceTests(SimpleTestCase):
    def test_read_eia_study_total_interchange_projects_fields_and_raw_row_hash(self):
        directory = settings.BASE_DIR / STUDY_DIRECTORY
        _, sources = read_eia_study_total_interchange(directory)
        self.assertEqual(len(sources), 5)
        self.assertEqual(sum(len(source.rows) for source in sources), 28512)

        jul_dec = next(source for source in sources if source.parent == PARENTS[1])
        swpp_row = next(row for row in jul_dec.rows if row.authority == "SWPP"
                        and row.hour == TARGET_START.replace(month=7, day=7))
        self.assertEqual(set(swpp_row.payload), set(TI_BALANCE_PAYLOAD_COLUMNS))
        self.assertEqual(swpp_row.payload["Total Interchange (MW)"], "15")
        self.assertEqual(swpp_row.original_locator["parent_record"], "216567")

        erco_blank = next(row for row in jul_dec.rows if row.authority == "ERCO"
                          and row.hour == TARGET_START.replace(month=12, day=4, hour=6))
        self.assertEqual(erco_blank.payload["Total Interchange (MW)"], "")
        self.assertEqual(erco_blank.original_locator["parent_record"], "65582")

        with gzip.open(directory / PARENTS[1].extract_name, "rb") as stream:
            raw_bytes = stream.read()
        target_ordinal = int(swpp_row.original_locator["extract_record"])
        matched = next(raw for ordinal, _, raw, *_ in csv_records(io.BytesIO(raw_bytes)) if ordinal == target_ordinal)
        self.assertEqual(swpp_row.original_locator["raw_row_sha256"], sha256(matched))

        wb = next(source for source in sources if source.parent.authority == "SWPP")
        wb_jan1 = next(row for row in wb.rows if row.hour == TARGET_START)
        self.assertEqual(wb_jan1.payload["Total interchange"], "-388")
        self.assertEqual(wb_jan1.original_locator["cells"]["Total interchange"], "K83325")

    def test_read_eia_study_bilateral_covers_23_counterparties_and_rejects_undeclared(self):
        directory = settings.BASE_DIR / STUDY_DIRECTORY
        _, sources = read_eia_study_bilateral(directory)
        self.assertEqual(len(sources), 5)
        jul_dec = next(source for source in sources if source.parent == PARENTS[3])
        jan_jun = next(source for source in sources if source.parent == PARENTS[2])

        swpp_miso = next(
            row for row in jul_dec.rows if row.authority == "SWPP"
            and row.payload[BILATERAL_COUNTERPARTY_FIELD] == "MISO"
            and row.hour == TARGET_START.replace(month=7, day=7)
        )
        self.assertEqual(swpp_miso.payload[BILATERAL_INTERCHANGE_FIELD], "-157")
        self.assertEqual(swpp_miso.original_locator["parent_record"], "1085892")

        miso_sike_blank = next(
            row for row in jan_jun.rows if row.authority == "MISO"
            and row.payload[BILATERAL_COUNTERPARTY_FIELD] == "SIKE"
            and row.hour == TARGET_START.replace(month=6, day=1, hour=5)
        )
        self.assertEqual(miso_sike_blank.payload[BILATERAL_INTERCHANGE_FIELD], "")
        self.assertEqual(miso_sike_blank.original_locator["parent_record"], "631974")

        wb = next(source for source in sources if source.parent.authority == "SWPP")
        wb_jan1 = next(row for row in wb.rows if row.hour == TARGET_START)
        self.assertEqual(wb_jan1.payload["MISO"], "-1095")
        self.assertEqual(wb_jan1.original_locator["cells"]["MISO"], "BR83325")

        header = sorted(INTERCHANGE_CONTRACT.required_columns)
        bad_csv = (",".join(header) + "\n" + "SWPP,BADCP,10,07/07/2025 1:00:00 AM\n").encode("ascii")
        locator_csv = b"extract_record,parent_record,parent_line_start,parent_line_end\n2,2,2,2\n"
        with self.assertRaisesRegex(EIAInputError, "Counterparty is outside") as failure:
            list(_verify_csv(
                PARENTS[2], {"contract": CSV_CONTRACT, "header": header},
                bad_csv, locator_csv, validate_bilateral_counterparties=True,
            ))
        self.assertEqual(failure.exception.code, "scope_invalid")


class StudyTotalInterchangeImportTests(TransactionTestCase):
    def setUp(self):
        self.package_dir = settings.BASE_DIR / STUDY_DIRECTORY
        manifest = json.loads((self.package_dir / MANIFEST_NAME).read_bytes())
        self.sources = [StudyDemandSource(parent, manifest["sources"][parent.name], [])
                        for parent in PARENTS if parent.family != "INTERCHANGE"]
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=2)
        self.sources[0].rows.extend((
            self._csv_row("SWPP", 2, "-15", raw_hash="a" * 64),
            self._csv_row("SWPP", 3, "-15", raw_hash="b" * 64),
            self._csv_row("SWPP", 4, "25", raw_hash="c" * 64),
            self._csv_row("ERCO", 5, "", raw_hash="d" * 64),
            self._csv_row("MISO", 6, "0.5", raw_hash="e" * 64),
        ))
        self.sources[2].rows.append(StudyDemandRow(
            "SWPP", self.warmup, "SWPP.xlsx:Published Hourly Data:row:2",
            {"source_file": "SWPP.xlsx", "worksheet": "Published Hourly Data", "row": "2",
             "cells": {"UTC time": "B2", "Total interchange": "K2"}},
            {"UTC time": "45658", "Total interchange": "0", "cells": {"B": "45658", "K": "0"}},
        ))
        self.brief = {"manifest_sha256": "fixture", "expected_authority_hours": {"target": 6, "warmup": 3}}
        self.enterContext(patch.multiple(
            importer, WARMUP_START=self.warmup, TARGET_END=self.end,
            PERIODS={"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)},
        ))

    def _csv_row(self, authority, ordinal, value, *, raw_hash):
        payload = {col: "" for col in TI_BALANCE_PAYLOAD_COLUMNS}
        payload.update({"Balancing Authority": authority, "UTC Time at End of Hour": "2025-01-01T01:00:00Z",
                        "Total Interchange (MW)": value})
        parent = self.sources[0].parent.name
        return StudyDemandRow(
            authority, TARGET_START, f"{parent}:extract-record:{ordinal}",
            {"source_file": parent, "extract_record": str(ordinal), "parent_record": str(100 + ordinal),
             "parent_line_start": str(100 + ordinal), "parent_line_end": str(100 + ordinal),
             "raw_row_sha256": raw_hash},
            payload,
        )

    def command(self):
        output = io.StringIO()
        call_command("import_eia_study_total_interchange", f"--package-dir={self.package_dir}", stdout=output)
        return json.loads(output.getvalue())

    def load(self):
        with patch.object(importer, "read_eia_study_total_interchange", return_value=(self.brief, self.sources)):
            return self.command()

    def test_import_replay_validation_rollback_and_guards(self):
        first = self.load()
        self.assertFalse(first["reused"])
        self.assertEqual(TotalInterchangeObservation.objects.count(), 4)
        for candidate in TotalInterchangeObservation.objects.all():
            candidate.full_clean()
        self.assertEqual(QualityIssue.objects.filter(code="missing").count(), 1)
        self.assertEqual(QualityIssue.objects.filter(code="unsupported_precision").count(), 1)
        self.assertEqual(QualityIssue.objects.filter(code="conflict").count(), 1)
        self.assertFalse(SelectionDecision.objects.exists())

        csv_record = SourceRecord.objects.get(original_locator__parent_record="102")
        self.assertEqual(set(csv_record.raw_payload), set(TI_BALANCE_PAYLOAD_COLUMNS))
        self.assertEqual(csv_record.original_locator["raw_row_sha256"], "a" * 64)

        before = list(TotalInterchangeObservation.objects.order_by("pk").values())
        self.assertEqual(self.load(), {**first, "reused": True})
        self.assertEqual(list(TotalInterchangeObservation.objects.order_by("pk").values()), before)

        SourceRecord.objects.filter(pk=csv_record.pk).update(
            original_locator={**csv_record.original_locator, "raw_row_sha256": "f" * 64},
        )
        with self.assertRaisesMessage(CommandError, "original locator disagrees"):
            self.load()
        SourceRecord.objects.filter(pk=csv_record.pk).update(original_locator=csv_record.original_locator)

        run = ImportRun.objects.filter(parser_name="eia930-study-total-interchange").first()
        ImportRun.objects.filter(pk=run.pk).update(parser_name=importer.DEVELOPMENT_TI_PARSER)
        with self.assertRaisesMessage(CommandError, "Use the separate study database"):
            self.load()
        ImportRun.objects.filter(pk=run.pk).update(parser_name="eia930-study-total-interchange")

        TotalInterchangeObservation.objects.first().delete()
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()

    def test_failed_run_rolls_back_atomically(self):
        persist = importer._persist_or_verify

        def fail_on_miso(run, *args, **kwargs):
            persist(run, *args, **kwargs)
            if run.configuration["parent_file"] == "MISO.xlsx":
                raise EIAInputError("fixture_failure", "Simulated TI failure.")

        with patch.object(importer, "_persist_or_verify", side_effect=fail_on_miso):
            with self.assertRaisesMessage(CommandError, "fixture_failure"):
                self.load()
        self.assertEqual(ImportRun.objects.filter(status="failed").count(), 5)
        self.assertFalse(TotalInterchangeObservation.objects.exists())


class StudyBilateralInterchangeImportTests(TransactionTestCase):
    def setUp(self):
        self.package_dir = settings.BASE_DIR / STUDY_DIRECTORY
        manifest = json.loads((self.package_dir / MANIFEST_NAME).read_bytes())
        self.sources = [StudyDemandSource(parent, manifest["sources"][parent.name], [])
                        for parent in PARENTS if parent.family != "BALANCE"]
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=2)
        self.sources[0].rows.extend((
            self._csv_row("SWPP", "MISO", 2, "-157"),
            self._csv_row("SWPP", "SIKE", 3, ""),
            self._csv_row("MISO", "SWPP", 4, "bad"),
        ))
        self.sources[2].rows.append(StudyDemandRow(
            "SWPP", self.warmup, "SWPP.xlsx:Published Hourly Data:row:83325",
            {"source_file": "SWPP.xlsx", "worksheet": "Published Hourly Data", "row": "83325",
             "cells": {"BA": "A83325", "UTC time": "B83325", "MISO": "BR83325"}},
            {"BA": "SWPP", "UTC time": "45658", "cells": {"A": "SWPP", "B": "45658", "BR": "-1095"},
             **{cp: "-1095" if cp == "MISO" else None for cp in BILATERAL_COUNTERPARTIES["SWPP"]}},
        ))
        self.brief = {"manifest_sha256": "fixture", "expected_authority_hours": {"target": 6, "warmup": 3}}
        self.enterContext(patch.multiple(
            importer, WARMUP_START=self.warmup, TARGET_END=self.end,
            PERIODS={"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)},
        ))

    def _csv_row(self, authority, counterparty, ordinal, value):
        parent = self.sources[0].parent.name
        return StudyDemandRow(
            authority, TARGET_START, f"{parent}:extract-record:{ordinal}",
            {"source_file": parent, "extract_record": str(ordinal), "parent_record": str(200 + ordinal),
             "parent_line_start": str(200 + ordinal), "parent_line_end": str(200 + ordinal)},
            {"Balancing Authority": authority, BILATERAL_COUNTERPARTY_FIELD: counterparty,
             "UTC Time at End of Hour": "01/01/2025 1:00:00 AM", BILATERAL_INTERCHANGE_FIELD: value},
        )

    def command(self):
        output = io.StringIO()
        call_command("import_eia_study_bilateral_interchange", f"--package-dir={self.package_dir}", stdout=output)
        return json.loads(output.getvalue())

    def load(self):
        with patch.object(importer, "read_eia_study_bilateral", return_value=(self.brief, self.sources)):
            return self.command()

    def test_import_replay_workbook_validation_rollback_and_guards(self):
        first = self.load()
        self.assertFalse(first["reused"])
        self.assertEqual(SeriesDefinition.objects.filter(family="bilateral_interchange").count(), 23)
        self.assertEqual(BilateralInterchangeObservation.objects.count(), 2)
        for candidate in BilateralInterchangeObservation.objects.all():
            candidate.full_clean()
        self.assertEqual(QualityIssue.objects.filter(code="missing").count(), 11)
        self.assertEqual(QualityIssue.objects.filter(code="invalid_numeric").count(), 1)
        self.assertFalse(SelectionDecision.objects.exists())

        before = list(BilateralInterchangeObservation.objects.order_by("pk").values())
        self.assertEqual(self.load(), {**first, "reused": True})
        self.assertEqual(list(BilateralInterchangeObservation.objects.order_by("pk").values()), before)

        run = ImportRun.objects.filter(parser_name=importer.BILATERAL_PARSER_NAME).first()
        self.assertEqual(SourceRetrieval.objects.filter(
            product=INTERCHANGE_CONTRACT.product,
        ).count(), 2)
        ImportRun.objects.filter(pk=run.pk).update(parser_name=importer.DEVELOPMENT_BI_PARSER)
        with self.assertRaisesMessage(CommandError, "Use the separate study database"):
            self.load()
        ImportRun.objects.filter(pk=run.pk).update(parser_name=importer.BILATERAL_PARSER_NAME)

        BilateralInterchangeObservation.objects.first().delete()
        with self.assertRaisesMessage(CommandError, "Retained candidate evidence disagrees"):
            self.load()

    def test_failed_bilateral_cohort_rolls_back_atomically(self):
        persist = importer._persist_or_verify_bilateral

        def fail_on_wb(run, *args, **kwargs):
            persist(run, *args, **kwargs)
            if run.configuration["parent_file"] == "ERCO.xlsx":
                raise EIAInputError("fixture_failure", "Simulated BI failure.")

        with patch.object(importer, "_persist_or_verify_bilateral", side_effect=fail_on_wb):
            with self.assertRaisesMessage(CommandError, "fixture_failure"):
                self.load()
        self.assertEqual(ImportRun.objects.filter(status="failed").count(), 5)
        self.assertFalse(BilateralInterchangeObservation.objects.exists())


class StudyCompactApprovalSelectionTests(TransactionTestCase):
    def setUp(self):
        self.package_dir = settings.BASE_DIR / STUDY_DIRECTORY
        self.temp_dir = Path(self.enterContext(TemporaryDirectory()))
        self.warmup = TARGET_START - timedelta(hours=1)
        self.end = TARGET_START + timedelta(hours=1)
        self.periods = {"target": (TARGET_START, self.end), "warmup": (self.warmup, TARGET_START)}
        self.manifest_sha = hashlib.sha256(b"compact-fixture").hexdigest()
        self.enterContext(patch.multiple(importer, WARMUP_START=self.warmup, TARGET_END=self.end, PERIODS=self.periods))
        self.enterContext(patch.object(review, "PERIODS", self.periods))
        self.enterContext(patch.object(review, "COHORT_SPECS", {
            **review.COHORT_SPECS,
            "fuel_generation": review.CohortSpec(
                "fuel_generation", review.COHORT_SPECS["fuel_generation"].read_sources,
                review.COHORT_SPECS["fuel_generation"].verify_import,
                (FuelGenerationObservation,), False, products={"FUEL_NG": review.FUEL_PRODUCTS["FUEL_NG"]},
            ),
        }))

    def _seed_cohort(self, cohort_name, *, offset_pk=0, ti_invalid=False, ti_absent=False):
        if offset_pk:
            dummy, _ = SourceArtifact.objects.get_or_create(
                sha256=hashlib.sha256(f"offset-{cohort_name}".encode()).hexdigest(), defaults={"byte_size": 1},
            )
            dummy_run, _ = ImportRun.objects.get_or_create(
                artifact=dummy, parser_name="offset-seed", parser_version="1", configuration_sha256="8" * 64,
                defaults={"status": ImportRun.Status.SUCCEEDED, "started_at": timezone.now(),
                          "finished_at": timezone.now(), "record_count": 0},
            )
            SourceRecord.objects.get_or_create(
                import_run=dummy_run, locator=f"offset-rec-{cohort_name}",
                defaults={"raw_payload": {}, "original_locator": {}},
            )

        hours = {}
        for code in AUTHORITIES:
            clock = Authority.OperatingClock.FIXED_EST if code == "MISO" else Authority.OperatingClock.CENTRAL
            auth, _ = Authority.objects.get_or_create(
                code=code, defaults={"name": code, "operating_clock": clock},
            )
            hours[code] = {}
            for instant in (self.warmup, TARGET_START):
                h, _ = AuthorityHour.objects.get_or_create(authority=auth, interval_start_utc=instant)
                hours[code][instant] = h.pk

        field_by_product = {
            "D": "Demand (MW)", "DF": "Demand Forecast (MW)", "NG": "Net Generation (MW)",
            "FUEL_NG": "Net Generation (MW) from Natural Gas", "TI": "Total Interchange (MW)",
        }
        artifact, _ = SourceArtifact.objects.get_or_create(
            sha256=hashlib.sha256(cohort_name.encode()).hexdigest(), defaults={"byte_size": 100},
        )
        run = ImportRun.objects.create(
            artifact=artifact, parser_name=f"test-{cohort_name}", parser_version="1",
            configuration_sha256="c" * 64, status=ImportRun.Status.SUCCEEDED,
            started_at=timezone.now(), finished_at=timezone.now(), record_count=1,
        )
        definitions = {}
        if cohort_name == "bilateral_interchange":
            for code in AUTHORITIES:
                for cp in BILATERAL_COUNTERPARTIES[code]:
                    auth = AuthorityHour.objects.get(pk=hours[code][TARGET_START]).authority
                    s, _ = SeriesDefinition.objects.get_or_create(
                        authority=auth, family=SeriesDefinition.Family.BILATERAL_INTERCHANGE, product="BI",
                        counterparty_code=cp, defaults={"units": "MW", "description": "BI"},
                    )
                    definitions[code, cp] = s.pk
                    for instant in (self.warmup, TARGET_START):
                        if code == "SWPP" and cp == "SIKE" and instant == TARGET_START:
                            continue  # 1 declared absent_source_hour
                        sr = SourceRecord.objects.create(
                            import_run=run, locator=f"{cohort_name}:{code}:{cp}:{instant.isoformat()}",
                            raw_payload={"Balancing Authority": code, BILATERAL_COUNTERPARTY_FIELD: cp,
                                         "UTC Time at End of Hour": (instant + timedelta(hours=1)).strftime("%m/%d/%Y %I:%M:%S %p"),
                                         BILATERAL_INTERCHANGE_FIELD: "" if cp == "SIKE" else "-5"},
                        )
                        if cp == "SIKE":
                            QualityIssue.objects.create(series_id=s.pk, authority_hour_id=hours[code][instant],
                                                        source_record=sr, code=QualityIssue.Code.MISSING,
                                                        message="Interchange (MW): missing", created_at=timezone.now())
                        else:
                            BilateralInterchangeObservation.objects.create(
                                series_id=s.pk, authority_hour_id=hours[code][instant], source_record=sr,
                                source_value_field=BILATERAL_INTERCHANGE_FIELD, value_mw=-5,
                            )
        else:
            spec = review.COHORT_SPECS[cohort_name]
            for code in AUTHORITIES:
                auth = AuthorityHour.objects.get(pk=hours[code][TARGET_START]).authority
                for product, (family, model, desc) in spec.products.items():
                    s, _ = SeriesDefinition.objects.get_or_create(
                        authority=auth, family=family, product=product, counterparty_code="",
                        defaults={"units": "MW", "description": desc},
                    )
                    definitions[code, product] = s.pk
                    field_name = field_by_product[product]
                    for instant in (self.warmup, TARGET_START):
                        if ti_absent and cohort_name == "total_interchange" and code == "ERCO" and instant == TARGET_START:
                            continue
                        sr = SourceRecord.objects.create(
                            import_run=run, locator=f"{cohort_name}:{code}:{product}:{instant.isoformat()}",
                            raw_payload={field_name: "42"},
                        )
                        if ti_invalid and cohort_name == "total_interchange" and code == "ERCO" and instant == TARGET_START:
                            QualityIssue.objects.create(
                                series_id=s.pk, authority_hour_id=hours[code][instant], source_record=sr,
                                code=QualityIssue.Code.INVALID_NUMERIC, message="Total Interchange (MW): invalid",
                                created_at=timezone.now(),
                            )
                        elif code == "ERCO" and instant == TARGET_START and product in ("D", "NG", "FUEL_NG", "TI"):
                            QualityIssue.objects.create(
                                series_id=s.pk, authority_hour_id=hours[code][instant], source_record=sr,
                                code=QualityIssue.Code.MISSING, message=f"{product}: missing",
                                created_at=timezone.now(),
                            )
                        else:
                            model.objects.create(
                                series_id=s.pk, authority_hour_id=hours[code][instant], source_record=sr,
                                source_value_field=field_name, value_mw=42,
                            )
        return [run], hours, definitions

    def _patch_cohorts(self, cohorts_data):
        patches = {}
        for name, (runs, hours, defs) in cohorts_data.items():
            spec = review.COHORT_SPECS[name]
            brief = {"manifest_sha256": self.manifest_sha}
            patches[name] = review.CohortSpec(
                spec.name, lambda _d, b=brief: (b, []),
                lambda _s, r=runs, h=hours, d=defs, **kw: (r, h, d),
                spec.models, spec.allows_declared_absent, spec.bilateral, spec.products,
            )
        return patch.object(review, "COHORT_SPECS", patches)

    def test_inspect_export_apply_replay_and_db_independence(self):
        data = {name: self._seed_cohort(name) for name in review.COHORT_ORDER}
        with self._patch_cohorts(data):
            inspect_out = io.StringIO()
            call_command("apply_eia_study_selection", "--inspect", stdout=inspect_out)
            inspected = json.loads(inspect_out.getvalue())
            summary_path = self.temp_dir / "summary.json"
            call_command("apply_eia_study_selection", f"--export-summary={summary_path}", stdout=io.StringIO())
            with self.assertRaisesMessage(CommandError, "no overwrite"):
                call_command("apply_eia_study_selection", f"--export-summary={summary_path}", stdout=io.StringIO())

            approval_path = self.temp_dir / "approval.json"
            approval_path.write_text(json.dumps({
                "schema_version": review.APPROVAL_MANIFEST_SCHEMA,
                "eia_manifest_sha256": self.manifest_sha,
                "cohorts": {
                    name: {
                        "policy_version": review.APPROVAL_POLICY,
                        "evidence_sha256": entry["evidence_sha256"],
                        "counts": entry["counts"],
                        "absent_by_series": entry["absent_by_series"],
                        "reviewer": "Isolated test reviewer",
                        "reason": "Approve compact fixture",
                        "approved_at_utc": "2026-11-20T12:00:00Z",
                    }
                    for name, entry in inspected["cohorts"].items()
                },
            }), encoding="utf-8")

            apply_out = io.StringIO()
            call_command("apply_eia_study_selection", f"--apply-approval={approval_path}", stdout=apply_out)
            applied = json.loads(apply_out.getvalue())
            self.assertEqual(applied["cohorts"]["bilateral_interchange"]["absent_by_series"],
                             {"target": {"SWPP:BI:SIKE": 1}})

            decisions_before = list(SelectionDecision.objects.order_by("pk").values())
            replay_out = io.StringIO()
            call_command("apply_eia_study_selection", f"--apply-approval={approval_path}", stdout=replay_out)
            replayed = json.loads(replay_out.getvalue())
            self.assertTrue(all(v["reused"] for v in replayed["cohorts"].values()))
            self.assertEqual(list(SelectionDecision.objects.order_by("pk").values()), decisions_before)

            cand = FuelGenerationObservation.objects.filter(series__authority__code="SWPP").first()
            self.assertEqual(current_selection(series=cand.series, authority_hour=cand.authority_hour),
                             (cand, "selected"))
            blank = QualityIssue.objects.filter(series__product="FUEL_NG", code="missing").first()
            self.assertEqual(current_selection(series=blank.series, authority_hour=blank.authority_hour),
                             (None, "no_decision"))

            # Staleness check: adding an equal-valued candidate invalidates current_selection and blocks replay.
            dup = FuelGenerationObservation.objects.create(
                series=cand.series, authority_hour=cand.authority_hour,
                source_record=SourceRecord.objects.create(
                    import_run=cand.source_record.import_run, locator="extra-equal",
                    raw_payload={cand.source_value_field: "42"},
                ),
                source_value_field=cand.source_value_field, value_mw=42,
            )
            self.assertEqual(current_selection(series=cand.series, authority_hour=cand.authority_hour),
                             (None, "stale_evidence"))
            with self.assertRaisesMessage(CommandError, "unreviewed or blocked"):
                call_command("apply_eia_study_selection", f"--apply-approval={approval_path}",
                             "--cohort=fuel_generation", stdout=io.StringIO())
            dup.delete()

        # Verify DB-independence: reseed from scratch with shifted PKs and compare digests.
        SelectionDecision.objects.all().delete()
        for model in (
            DemandObservation, PublishedForecastObservation, AggregateGenerationObservation,
            FuelGenerationObservation, TotalInterchangeObservation, BilateralInterchangeObservation,
            QualityIssue, SourceRecord, ImportRun, SourceArtifact, SeriesDefinition, AuthorityHour,
        ):
            model.objects.all().delete()
        shifted = {name: self._seed_cohort(name, offset_pk=1) for name in review.COHORT_ORDER}
        with self._patch_cohorts(shifted):
            shifted_inspect = review.inspect_study_selection(directory=self.package_dir, base_dir=settings.BASE_DIR)
        for name in review.COHORT_ORDER:
            self.assertEqual(shifted_inspect["cohorts"][name]["evidence_sha256"],
                             inspected["cohorts"][name]["evidence_sha256"])

    def test_five_dispositions_rejected_absent_blocked_and_rollback(self):
        # 1. rejected_candidate is counted distinctly and blocks apply even if manifest repeats its count.
        ti_data = {"total_interchange": self._seed_cohort("total_interchange", ti_invalid=True)}
        with self._patch_cohorts(ti_data):
            inspected = review.inspect_study_selection(cohorts=("total_interchange",), directory=self.package_dir,
                                                       base_dir=settings.BASE_DIR)
            counts = inspected["cohorts"]["total_interchange"]["counts"]
            self.assertEqual(counts[review.REJECTED], 1)
            self.assertEqual(counts[review.BLANK], 0)
            self.assertEqual(counts[review.UNREVIEWED_BLOCKED], 0)
            bad_manifest = self.temp_dir / "rejected.json"
            bad_manifest.write_text(json.dumps({
                "schema_version": review.APPROVAL_MANIFEST_SCHEMA,
                "eia_manifest_sha256": self.manifest_sha,
                "cohorts": {"total_interchange": {
                    "policy_version": review.APPROVAL_POLICY,
                    "evidence_sha256": inspected["cohorts"]["total_interchange"]["evidence_sha256"],
                    "counts": counts, "absent_by_series": {},
                    "reviewer": "Tester", "reason": "Should fail", "approved_at_utc": "2026-11-20T12:00:00Z",
                }},
            }), encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "rejected candidate"):
                call_command("apply_eia_study_selection", f"--apply-approval={bad_manifest}", stdout=io.StringIO())

        # 2. Unexpected absent_source_hour on non-BI cohort becomes unreviewed_or_blocked.
        for model in (TotalInterchangeObservation, QualityIssue, SourceRecord, ImportRun):
            model.objects.all().delete()
        ti_absent_data = {"total_interchange": self._seed_cohort("total_interchange", ti_absent=True)}
        with self._patch_cohorts(ti_absent_data):
            absent_inspect = review.inspect_study_selection(cohorts=("total_interchange",), directory=self.package_dir,
                                                            base_dir=settings.BASE_DIR)
            self.assertEqual(absent_inspect["cohorts"]["total_interchange"]["counts"][review.UNREVIEWED_BLOCKED], 1)

        # 3. Mid-batch change triggers atomic rollback.
        ng_data = {"aggregate_generation": self._seed_cohort("aggregate_generation")}
        with self._patch_cohorts(ng_data):
            ng_inspected = review.inspect_study_selection(cohorts=("aggregate_generation",), directory=self.package_dir,
                                                          base_dir=settings.BASE_DIR)
            ng_manifest = self.temp_dir / "ng.json"
            ng_entry = ng_inspected["cohorts"]["aggregate_generation"]
            ng_manifest.write_text(json.dumps({
                "schema_version": review.APPROVAL_MANIFEST_SCHEMA,
                "eia_manifest_sha256": self.manifest_sha,
                "cohorts": {"aggregate_generation": {
                    "policy_version": review.APPROVAL_POLICY,
                    "evidence_sha256": ng_entry["evidence_sha256"],
                    "counts": ng_entry["counts"], "absent_by_series": {},
                    "reviewer": "Tester", "reason": "Rollback test", "approved_at_utc": "2026-11-20T12:00:00Z",
                }},
            }), encoding="utf-8")
            real_append = review._append_compact_selections
            cand = AggregateGenerationObservation.objects.first()

            def mutate_mid_batch(*args):
                real_append(*args)
                QualityIssue.objects.create(
                    series=cand.series, authority_hour=cand.authority_hour,
                    code=QualityIssue.Code.ANOMALY, message="Mid-batch anomaly", created_at=timezone.now(),
                )

            with patch.object(review, "_append_compact_selections", side_effect=mutate_mid_batch):
                with self.assertRaisesMessage(CommandError, "changed during application"):
                    call_command("apply_eia_study_selection", f"--apply-approval={ng_manifest}", stdout=io.StringIO())
            self.assertFalse(SelectionDecision.objects.exists())

            # Intervening sequence-2 decision blocks replay.
            call_command("apply_eia_study_selection", f"--apply-approval={ng_manifest}", stdout=io.StringIO())
            record_decision(
                series=cand.series, authority_hour=cand.authority_hour,
                outcome=SelectionDecision.Outcome.UNRESOLVED,
                reviewed_evidence=evidence_snapshot(series=cand.series, authority_hour=cand.authority_hour),
                reviewer="Tester", reason="Intervening review",
            )
            with self.assertRaisesMessage(CommandError, "intervening"):
                call_command("apply_eia_study_selection", f"--apply-approval={ng_manifest}", stdout=io.StringIO())

        # 4. Mismatched absent_by_series declaration on BI rejects apply.
        SelectionDecision.objects.all().delete()
        for model in (TotalInterchangeObservation, AggregateGenerationObservation, QualityIssue, SourceRecord, ImportRun):
            model.objects.all().delete()
        bi_data = {"bilateral_interchange": self._seed_cohort("bilateral_interchange")}
        with self._patch_cohorts(bi_data):
            bi_inspected = review.inspect_study_selection(cohorts=("bilateral_interchange",), directory=self.package_dir,
                                                          base_dir=settings.BASE_DIR)
            bi_entry = bi_inspected["cohorts"]["bilateral_interchange"]
            self.assertEqual(bi_entry["absent_by_series"], {"target": {"SWPP:BI:SIKE": 1}})
            bi_bad = self.temp_dir / "bi_bad_absent.json"
            bi_bad.write_text(json.dumps({
                "schema_version": review.APPROVAL_MANIFEST_SCHEMA,
                "eia_manifest_sha256": self.manifest_sha,
                "cohorts": {"bilateral_interchange": {
                    "policy_version": review.APPROVAL_POLICY,
                    "evidence_sha256": bi_entry["evidence_sha256"],
                    "counts": bi_entry["counts"],
                    "absent_by_series": {"target": {"SWPP:BI:SIKE": 2}},
                    "reviewer": "Tester", "reason": "Wrong absent count", "approved_at_utc": "2026-11-20T12:00:00Z",
                }},
            }), encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "does not match live verified evidence"):
                call_command("apply_eia_study_selection", f"--apply-approval={bi_bad}", stdout=io.StringIO())
