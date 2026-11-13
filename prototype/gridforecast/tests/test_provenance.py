"""Synthetic evidence, database keys and validation boundaries (ADRs 0022/0023)."""

from datetime import UTC, datetime, timedelta, timezone
import hashlib

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import ImportRun, SourceArtifact, SourceRecord, SourceRetrieval


class ProvenanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        payload = b"synthetic source bytes"
        cls.artifact = SourceArtifact(sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload))
        cls.artifact.full_clean()
        cls.artifact.save()
        cls.import_run = ImportRun(
            artifact=cls.artifact, parser_name="synthetic-csv", parser_version="1",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            started_at=datetime(2026, 11, 13, 12, tzinfo=UTC),
        )
        cls.import_run.full_clean()
        cls.import_run.save()

    def retrieval(self, **overrides):
        fields = {
            "artifact": self.artifact, "source_url": "https://example.org/test.csv",
            "retrieved_at": datetime(2026, 11, 13, 10, tzinfo=UTC),
            "product": "Synthetic CSV", "timestamp_convention": "Synthetic UTC hour ending",
            "evidence": {"parent_sha256": "a" * 64, "count": 1},
        }
        fields.update(overrides)
        return SourceRetrieval(**fields)

    def record(self, **overrides):
        fields = {
            "import_run": self.import_run, "locator": "synthetic:record:1",
            "raw_payload": {"reporter": "TEST", "ending": "07/07/2025 1:00:00 AM",
                            "values": ["-12.3400", "0", "", None]},
            "original_locator": {"sheet": "Test", "row": "2", "cells": ["A2", "B2"]},
        }
        fields.update(overrides)
        return SourceRecord(**fields)

    def assert_invalid_field(self, instance, field):
        with self.assertRaises(ValidationError) as error:
            instance.full_clean()
        self.assertIn(field, error.exception.message_dict)

    def test_duplicate_content_hash_is_database_enforced(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            SourceArtifact.objects.create(sha256=self.artifact.sha256, byte_size=99)

    def test_changed_bytes_at_the_same_url_retain_both_artifacts_and_evidence(self):
        first = self.retrieval()
        first.full_clean()
        first.save()
        payload = b"revised synthetic source"
        other = SourceArtifact(sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload))
        other.full_clean()
        other.save()
        second = self.retrieval(artifact=other, retrieved_at=first.retrieved_at + timedelta(days=1))
        second.full_clean()
        second.save()
        self.assertNotEqual(first.artifact_id, second.artifact_id)
        self.assertEqual(first.source_url, second.source_url)
        self.assertEqual(SourceArtifact.objects.count(), 2)
        first.refresh_from_db()
        self.assertEqual(first.evidence, {"parent_sha256": "a" * 64, "count": 1})

    def test_retrieval_identity_rejects_repeated_saved_evidence(self):
        first = self.retrieval()
        first.full_clean()
        first.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.retrieval().save()
        # Same instant expressed in another offset is still the same retrieval.
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.retrieval(retrieved_at=first.retrieved_at.astimezone(timezone(timedelta(hours=-6)))).save()

    def test_same_bytes_with_a_new_url_or_retrieval_time_keep_all_events(self):
        events = [
            self.retrieval(), self.retrieval(source_url="https://example.org/mirror.csv"),
            self.retrieval(retrieved_at=datetime(2026, 11, 14, 10, tzinfo=UTC)),
        ]
        for event in events:
            event.full_clean()
            event.save()
        self.assertEqual(self.artifact.sourceretrieval_set.count(), 3)
        self.assertEqual(SourceArtifact.objects.count(), 1)

    def test_raw_labels_values_and_original_locators_round_trip(self):
        record = self.record()
        record.full_clean()
        record.save()
        record.refresh_from_db()
        self.assertEqual(record.raw_payload["values"], ["-12.3400", "0", "", None])
        self.assertNotIn("absent", record.raw_payload)
        self.assertEqual(record.raw_payload["ending"], "07/07/2025 1:00:00 AM")
        self.assertEqual(record.original_locator, {"sheet": "Test", "row": "2", "cells": ["A2", "B2"]})
        self.assertEqual(record.import_run.artifact_id, self.artifact.pk)

    def test_duplicate_locator_in_one_run_is_database_enforced(self):
        self.record().save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.record(raw_payload={"value": "changed"}).save()

    def test_nontextual_raw_values_or_invalid_top_levels_are_rejected(self):
        for payload in [None, "text", 0, {"value": 1}, {"value": True},
                        {"nested": [1.5]}, {1: "coerced-key"}]:
            with self.subTest(payload=payload):
                self.assert_invalid_field(self.record(raw_payload=payload), "raw_payload")
        for locator in [[], {"row": 2}, {"nested": [False]}]:
            with self.subTest(original_locator=locator):
                self.assert_invalid_field(self.record(original_locator=locator), "original_locator")

    def test_empty_raw_containers_and_string_null_original_evidence_are_valid(self):
        for payload in [{}, []]:
            with self.subTest(payload=payload):
                self.record(raw_payload=payload, original_locator={"unknown": None}).full_clean()

    def test_safe_lexical_paths_are_valid_and_relocation_is_not_identity(self):
        for path in ["", "data/test.csv.gz", "data/parent file.xlsx"]:
            with self.subTest(path=path):
                artifact = SourceArtifact.objects.get(pk=self.artifact.pk)
                artifact.storage_path = path
                artifact.full_clean()
                artifact.save()
        self.assertEqual(SourceArtifact.objects.count(), 1)

    def test_absolute_traversal_and_windows_paths_are_rejected(self):
        for path in ["/tmp/data.csv", "../data.csv", "data/../../data.csv",
                     "C:/data.csv", "C:data.csv", "data\\file.csv", "\\\\server\\file.csv"]:
            with self.subTest(path=path):
                artifact = SourceArtifact.objects.get(pk=self.artifact.pk)
                artifact.storage_path = path
                self.assert_invalid_field(artifact, "storage_path")

    def test_lowercase_sha256_validation_rejects_bad_hashes(self):
        for digest in ["a" * 63, "A" * 64, "g" * 64, "a" * 64 + "\n"]:
            with self.subTest(digest=digest):
                self.assert_invalid_field(SourceArtifact(sha256=digest, byte_size=0), "sha256")
                candidate = ImportRun.objects.get(pk=self.import_run.pk)
                candidate.configuration_sha256 = digest
                self.assert_invalid_field(candidate, "configuration_sha256")

    def test_negative_sizes_and_counts_are_rejected_by_validation_and_database(self):
        artifact = SourceArtifact(sha256="b" * 64, byte_size=-1)
        self.assert_invalid_field(artifact, "byte_size")
        with self.assertRaises(IntegrityError), transaction.atomic():
            artifact.save()
        run = ImportRun.objects.get(pk=self.import_run.pk)
        run.record_count = -1
        self.assert_invalid_field(run, "record_count")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ImportRun.objects.filter(pk=run.pk).update(record_count=-1)

    def test_unknown_status_is_rejected_by_validation_and_database(self):
        run = ImportRun.objects.get(pk=self.import_run.pk)
        run.status = "invented"
        self.assert_invalid_field(run, "status")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ImportRun.objects.filter(pk=run.pk).update(status="invented")

    def test_naive_acquisition_and_execution_times_are_rejected(self):
        naive = datetime(2026, 11, 13, 12)
        self.assert_invalid_field(self.retrieval(retrieved_at=naive), "retrieved_at")
        for field in ["started_at", "finished_at"]:
            with self.subTest(field=field):
                run = ImportRun.objects.get(pk=self.import_run.pk)
                run.status = ImportRun.Status.SUCCEEDED
                run.finished_at = run.started_at + timedelta(minutes=1)
                setattr(run, field, naive)
                self.assert_invalid_field(run, field)

    def test_pending_and_terminal_finish_time_rules_are_validated(self):
        run = ImportRun.objects.get(pk=self.import_run.pk)
        run.finished_at = run.started_at
        self.assert_invalid_field(run, "finished_at")
        for status in [ImportRun.Status.SUCCEEDED, ImportRun.Status.FAILED]:
            with self.subTest(status=status):
                run.status, run.finished_at = status, None
                self.assert_invalid_field(run, "finished_at")
                run.finished_at = run.started_at - timedelta(seconds=1)
                self.assert_invalid_field(run, "finished_at")
                run.finished_at = run.started_at
                run.full_clean()

    def test_nonobject_evidence_or_summary_is_rejected(self):
        self.assert_invalid_field(self.retrieval(evidence=[]), "evidence")
        run = ImportRun.objects.get(pk=self.import_run.pk)
        run.validation_summary = []
        self.assert_invalid_field(run, "validation_summary")

    def test_blank_labels_and_whitespace_identity_are_rejected(self):
        for field in ["product", "timestamp_convention"]:
            with self.subTest(field=field):
                self.assert_invalid_field(self.retrieval(**{field: "  "}), field)
        for locator in ["", "  ", " synthetic:record:1", "synthetic:record:1\n"]:
            with self.subTest(locator=locator):
                self.assert_invalid_field(self.record(locator=locator), "locator")
        for field in ["parser_name", "parser_version"]:
            for value in ["  ", " leading", "trailing "]:
                with self.subTest(field=field, value=value):
                    run = ImportRun.objects.get(pk=self.import_run.pk)
                    setattr(run, field, value)
                    self.assert_invalid_field(run, field)

    def test_artifact_identity_changes_are_rejected_during_validation(self):
        for field, value in [("sha256", "b" * 64), ("byte_size", 999)]:
            with self.subTest(field=field):
                artifact = SourceArtifact.objects.get(pk=self.artifact.pk)
                setattr(artifact, field, value)
                self.assert_invalid_field(artifact, field)

    def test_retrieval_evidence_is_immutable_including_nested_json_types(self):
        retrieval = self.retrieval()
        retrieval.full_clean()
        retrieval.save()
        other = SourceArtifact.objects.create(sha256="b" * 64, byte_size=0)
        changes = {
            "artifact_id": other.pk, "source_url": "https://example.org/changed.csv",
            "retrieved_at": retrieval.retrieved_at + timedelta(days=1),
            "product": "changed", "timestamp_convention": "changed",
            "evidence": {"parent_sha256": "a" * 64, "count": True},
        }
        for field, value in changes.items():
            with self.subTest(field=field):
                candidate = SourceRetrieval.objects.get(pk=retrieval.pk)
                setattr(candidate, field, value)
                self.assert_invalid_field(candidate, field)

    def test_source_record_evidence_changes_are_rejected_during_validation(self):
        record = self.record()
        record.full_clean()
        record.save()
        other_run = ImportRun.objects.create(
            artifact=self.artifact, parser_name="synthetic-csv", parser_version="2",
            configuration={}, configuration_sha256=configuration_identity({})[1],
            started_at=self.import_run.started_at,
        )
        changes = {"import_run_id": other_run.pk, "locator": "synthetic:record:2",
                   "raw_payload": {"value": "changed"}, "original_locator": {"row": "3"}}
        for field, value in changes.items():
            with self.subTest(field=field):
                candidate = SourceRecord.objects.get(pk=record.pk)
                setattr(candidate, field, value)
                self.assert_invalid_field(candidate, field)

    def test_foreign_key_chains_are_protected_from_orm_deletion(self):
        record = self.record()
        record.save()
        with self.assertRaises(ProtectedError):
            self.import_run.delete()
        with self.assertRaises(ProtectedError):
            self.artifact.delete()
        other = SourceArtifact.objects.create(sha256="b" * 64, byte_size=0)
        self.retrieval(artifact=other).save()
        with self.assertRaises(ProtectedError):
            other.delete()  # This artifact is referenced only by retrieval evidence.
        self.assertEqual(SourceRecord.objects.get(pk=record.pk).import_run_id, self.import_run.pk)

    def test_direct_writes_bypass_evidence_validation_but_not_database_unique_keys(self):
        record = self.record()
        record.full_clean()
        record.save()
        # Deliberate isolated-test bypass: this is why importers must validate.
        SourceRecord.objects.filter(pk=record.pk).update(raw_payload={"value": 123})
        record.refresh_from_db()
        self.assertEqual(record.raw_payload, {"value": 123})
        self.assert_invalid_field(record, "raw_payload")
        ImportRun.objects.filter(pk=self.import_run.pk).update(configuration_sha256="0" * 64)
        self.assert_invalid_field(ImportRun.objects.get(pk=self.import_run.pk), "configuration_sha256")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.record().save()
