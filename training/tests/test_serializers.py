from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from cases.models import Case
from cases.models import Document as CaseDocument
from detection.models import (
    Model,
)

from ..models import (
    TrainingDocument,
    TrainingRun,
    TrainingRunCaseDoc,
    TrainingRunTrainingDoc,
)
from ..serializers import (
    TrainingDocumentSerializer,
    TrainingRunSerializer,
)
from .base import NetworkBlockerMixin

User = get_user_model()


class TrainingDocumentSerializerTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.user = User.objects.create_user("docuser", password="password")

    def test_created_by_username_is_read_only(self):
        doc = TrainingDocument.objects.create(
            name="Test Doc",
            original_file=SimpleUploadedFile("test.docx", b"content"),
            created_by=self.user,
        )
        data = TrainingDocumentSerializer(doc).data

        self.assertEqual(data["created_by_username"], "docuser")
        self.assertIn("id", data)
        self.assertIn("name", data)
        self.assertIn("processed", data)


class TrainingRunSerializerTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        Model.objects.all().delete()
        self.model = Model.objects.create(
            name="run_model",
            path="/path/to/run_model",
            f1_score=0.9,
            precision=0.8,
            recall=0.85,
        )
        self.run = TrainingRun.objects.create(
            model=self.model,
            source="redactions",
            status=TrainingRun.Status.SUCCEEDED,
        )

    def test_get_training_documents_returns_linked_docs(self):
        user = User.objects.create_user("runuser", password="password")
        doc = TrainingDocument.objects.create(
            name="Run Doc",
            original_file=SimpleUploadedFile("run.docx", b"content"),
            created_by=user,
        )
        TrainingRunTrainingDoc.objects.create(
            training_run=self.run, document=doc
        )

        data = TrainingRunSerializer(self.run).data

        self.assertEqual(len(data["training_documents"]), 1)
        self.assertEqual(data["training_documents"][0]["name"], "Run Doc")

    def test_get_case_documents_returns_linked_docs(self):
        case = Case.objects.create(case_reference="SRL01")
        case_doc = CaseDocument.objects.create(
            case=case,
            extracted_text="Some text",
            status=CaseDocument.Status.COMPLETED,
        )
        TrainingRunCaseDoc.objects.create(
            training_run=self.run, document=case_doc
        )

        data = TrainingRunSerializer(self.run).data

        self.assertEqual(len(data["case_documents"]), 1)
        self.assertIn("case_id", data["case_documents"][0])

    def test_scores_sourced_from_model(self):
        data = TrainingRunSerializer(self.run).data

        self.assertAlmostEqual(data["f1_score"], 0.9)
        self.assertAlmostEqual(data["precision"], 0.8)
        self.assertAlmostEqual(data["recall"], 0.85)

    def test_model_name_field_present(self):
        data = TrainingRunSerializer(self.run).data

        self.assertEqual(data["model_name"], "run_model")
        self.assertIn("source", data)
        self.assertIn("created_at", data)

    def test_a_run_without_a_model_serializes_nulls_and_its_reason(self):
        run = TrainingRun.objects.create(
            source="redactions",
            status=TrainingRun.Status.SKIPPED,
            error="Not enough training data: 3 examples found, 75 needed.",
        )

        data = TrainingRunSerializer(run).data

        self.assertEqual(data["status"], "skipped")
        self.assertEqual(
            data["error"],
            "Not enough training data: 3 examples found, 75 needed.",
        )
        self.assertIsNone(data["finished_at"])
        for field in ("model_name", "f1_score", "precision", "recall"):
            self.assertIn(field, data)
            self.assertIsNone(data[field])
