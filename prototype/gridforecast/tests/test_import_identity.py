"""Synthetic configuration/logical-import contracts under ADR-0023."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import hashlib

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import ImportRun, SourceArtifact, SourceRecord, SourceRetrieval


class ConfigurationIdentityTests(SimpleTestCase):
    def test_fixed_canonical_json_and_independently_computed_digest(self):
        # Digest independently calculated with .NET SHA256 over this literal,
        # domain-prefixed ASCII vector; not calculated by the helper under test.
        configuration = {
            "unicode": "é", "temperature": "18.0", "nested": {"z": 2, "a": None},
            "enabled": True, "bounds": ["start", "end"],
        }
        self.assertEqual(
            configuration_identity(configuration),
            (
                '{"bounds":["start","end"],"enabled":true,"nested":{"a":null,"z":2},'
                '"temperature":"18.0","unicode":"\\u00e9"}',
                "109ccb75473d252b2e003ac332088e9bc66d83d8b1d5b41e7c80e1f88d7fb6dd",
            ),
        )

    def test_nested_key_order_does_not_change_identity_or_mutate_input(self):
        first = {"b": [{"y": 2, "x": 1}], "a": False}
        second = {"a": False, "b": [{"x": 1, "y": 2}]}
        self.assertEqual(configuration_identity(first), configuration_identity(second))
        self.assertEqual(list(first), ["b", "a"])
        self.assertEqual(list(first["b"][0]), ["y", "x"])

    def test_material_values_array_order_types_and_unicode_remain_distinct(self):
        for first, second in [
            ({"x": [1, 2]}, {"x": [2, 1]}),
            ({"x": 1}, {"x": "1"}),
            ({"x": 1}, {"x": True}),
            ({"x": None}, {}),
            ({"x": "é"}, {"x": "e\u0301"}),
            ({"x": "18.0"}, {"x": "18.00"}),
        ]:
            with self.subTest(first=first, second=second):
                self.assertNotEqual(
                    configuration_identity(first)[1], configuration_identity(second)[1]
                )

    def test_unsupported_configuration_values_are_rejected_without_coercion(self):
        values = [
            [], None, "{}", {1: "key"}, {"nested": [{False: None}]},
            {"x": 1.0}, {"x": float("nan")}, {"x": float("inf")},
            {"x": float("-inf")}, {"x": Decimal("18.0")},
            {"x": (1, 2)}, {"x": {1, 2}}, {"x": b"text"},
            {"x": datetime(2025, 1, 1, tzinfo=UTC)},
        ]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                configuration_identity(value)

    def test_circular_configuration_is_rejected(self):
        circular = {}
        circular["self"] = circular
        with self.assertRaises(ValueError):
            configuration_identity(circular)


class ImportIdentityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.artifact = SourceArtifact.objects.create(
            sha256=hashlib.sha256(b"synthetic source bytes").hexdigest(), byte_size=22
        )
        cls.other_artifact = SourceArtifact.objects.create(
            sha256=hashlib.sha256(b"changed synthetic bytes").hexdigest(), byte_size=23
        )

    def make_run(self, **overrides):
        configuration = overrides.pop("configuration", {"bounds": ["a", "b"]})
        fields = {
            "artifact": self.artifact, "parser_name": "synthetic-csv",
            "parser_version": "1", "configuration": configuration,
            "configuration_sha256": configuration_identity(configuration)[1],
            "started_at": datetime(2026, 11, 13, 12, tzinfo=UTC),
        }
        fields.update(overrides)
        return ImportRun(**fields)

    def test_same_content_and_transformation_reuse_record_identity_across_retrievals(self):
        for url, hour in [("https://example.org/a.csv", 10), ("https://example.org/b.csv", 11)]:
            retrieval = SourceRetrieval(
                artifact=self.artifact, source_url=url,
                retrieved_at=datetime(2026, 11, 13, hour, tzinfo=UTC),
                product="Synthetic test CSV", timestamp_convention="Synthetic UTC ending",
            )
            retrieval.full_clean()
            retrieval.save()
        run = self.make_run(
            status=ImportRun.Status.SUCCEEDED,
            finished_at=datetime(2026, 11, 13, 12, 1, tzinfo=UTC), record_count=1,
        )
        run.full_clean()
        run.save()
        record = SourceRecord(
            import_run=run, locator="synthetic:record:1", raw_payload={"value": "0"}
        )
        record.full_clean()
        record.save()

        duplicate = self.make_run(started_at=run.started_at + timedelta(days=1))
        reused, created = ImportRun.objects.get_or_create(
            artifact=duplicate.artifact, parser_name=duplicate.parser_name,
            parser_version=duplicate.parser_version,
            configuration_sha256=duplicate.configuration_sha256,
            defaults={"configuration": duplicate.configuration, "started_at": duplicate.started_at},
        )
        self.assertFalse(created)
        self.assertEqual(reused.pk, run.pk)
        self.assertEqual(reused.configuration, duplicate.configuration)
        self.assertEqual(reused.sourcerecord_set.get().pk, record.pk)
        self.assertEqual(reused.artifact.sourceretrieval_set.count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()  # Invocation time is not a new logical identity.

    def test_changed_content_parser_name_version_or_configuration_has_distinct_identity(self):
        runs = [
            self.make_run(), self.make_run(artifact=self.other_artifact),
            self.make_run(parser_name="another-parser"),
            self.make_run(parser_version="2"),
            self.make_run(configuration={"bounds": ["a", "c"]}),
        ]
        for run in runs:
            run.full_clean()
            run.save()
        self.assertEqual(ImportRun.objects.count(), 5)
        for run in runs:
            record = SourceRecord(import_run=run, locator="synthetic:record:1", raw_payload=[])
            record.full_clean()
            record.save()
        self.assertEqual(SourceRecord.objects.count(), 5)

    def test_digest_mismatch_is_rejected_and_never_silently_replaced(self):
        supplied = "0" * 64
        run = self.make_run(configuration_sha256=supplied)
        with self.assertRaises(ValidationError) as error:
            run.full_clean()
        self.assertIn("configuration_sha256", error.exception.message_dict)
        self.assertEqual(run.configuration_sha256, supplied)

    def test_invalid_configuration_is_reported_by_model_validation(self):
        for configuration in [[], {"bad": 1.5}, {"nested": {1: "bad"}}]:
            with self.subTest(configuration=configuration):
                run = self.make_run()
                run.configuration = configuration
                with self.assertRaises(ValidationError) as error:
                    run.full_clean()
                self.assertIn("configuration", error.exception.message_dict)

    def test_persisted_import_identity_cannot_be_changed_through_validation(self):
        run = self.make_run()
        run.full_clean()
        run.save()
        changes = {
            "artifact_id": self.other_artifact.pk, "parser_name": "changed",
            "parser_version": "2", "configuration": {"different": True},
            "configuration_sha256": "0" * 64,
        }
        for field, value in changes.items():
            with self.subTest(field=field):
                candidate = ImportRun.objects.get(pk=run.pk)
                setattr(candidate, field, value)
                if field == "configuration":
                    candidate.configuration_sha256 = configuration_identity(value)[1]
                with self.assertRaises(ValidationError) as error:
                    candidate.full_clean()
                self.assertIn(field, error.exception.message_dict)

    def test_bookkeeping_updates_preserve_identity_and_complete_configuration(self):
        configuration = {"sidecar_sha256": "a" * 64, "bounds": ["start", "end"]}
        run = self.make_run(configuration=configuration)
        run.full_clean()
        run.save()
        original_id = run.pk
        run.status = ImportRun.Status.SUCCEEDED
        run.finished_at = run.started_at + timedelta(minutes=1)
        run.record_count = 3
        run.validation_summary = {"synthetic": True, "notes": []}
        run.full_clean()
        run.save()
        run.refresh_from_db()
        self.assertEqual(run.pk, original_id)
        self.assertEqual(run.configuration, configuration)
        self.assertEqual(run.configuration_sha256, configuration_identity(configuration)[1])
        self.assertEqual(run.record_count, 3)
