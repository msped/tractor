from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from cases.models import Case
from cases.models import Document as CaseDocument
from detection.models import Model

from ..models import (
    TrainingDocument,
    TrainingEntity,
    TrainingRun,
    TrainingRunCaseDoc,
    TrainingRunTrainingDoc,
)
from .base import NetworkBlockerMixin

User = get_user_model()


class TrainingDocumentModelTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser", password="password"
        )

    def test_training_document_str(self):
        doc = TrainingDocument.objects.create(
            name="My Test Doc",
            original_file=SimpleUploadedFile("test.docx", b"content"),
            created_by=self.user,
        )
        self.assertEqual(str(doc), "TrainingDoc: My Test Doc")

    def test_training_document_creation(self):
        doc = TrainingDocument.objects.create(
            name="Another Test Doc",
            original_file=SimpleUploadedFile("another.docx", b"content"),
            created_by=self.user,
            processed=False,
        )
        self.assertEqual(doc.name, "Another Test Doc")
        self.assertEqual(doc.created_by, self.user)
        self.assertFalse(doc.processed)


class TrainingEntityModelTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        user = User.objects.create_user(
            username="testuser", password="password"
        )
        self.doc = TrainingDocument.objects.create(
            name="DocForEntities",
            original_file=SimpleUploadedFile("entities.docx", b"content"),
            created_by=user,
        )

    def test_training_entity_str(self):
        entity = TrainingEntity.objects.create(
            document=self.doc,
            start_char=0,
            end_char=10,
            label=TrainingEntity.EntityType.OPERATIONAL,
        )
        self.assertIn("OPERATIONAL: 0-10", str(entity))
        self.assertIn("(DocForEntities)", str(entity))


class TrainingRunModelTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.model = Model.objects.create(
            name="run_model", path="/path/to/run_model"
        )
        self.case = Case.objects.create(case_reference="C01")
        self.case_doc = CaseDocument.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile("case.txt", b"content"),
        )
        user = User.objects.create_user(
            username="testuser", password="password"
        )
        self.training_doc = TrainingDocument.objects.create(
            name="Training Doc for Run",
            original_file=SimpleUploadedFile("training.docx", b"content"),
            created_by=user,
        )

    def test_training_run_str(self):
        run = TrainingRun.objects.create(model=self.model, source="redactions")
        self.assertEqual(
            str(run), f"TrainingRun {run.id} -> {self.model.name}"
        )

    def test_training_run_creation(self):
        run = TrainingRun.objects.create(model=self.model, source="both")
        self.assertEqual(run.model, self.model)
        self.assertEqual(run.source, "both")

    def test_training_run_training_doc_link(self):
        run = TrainingRun.objects.create(
            model=self.model, source="training_docs"
        )
        link = TrainingRunTrainingDoc.objects.create(
            training_run=run, document=self.training_doc
        )
        self.assertEqual(link.training_run, run)
        self.assertEqual(link.document, self.training_doc)
        self.assertEqual(run.trainingruntrainingdoc_set.count(), 1)

    def test_training_run_case_doc_link(self):
        run = TrainingRun.objects.create(model=self.model, source="redactions")
        link = TrainingRunCaseDoc.objects.create(
            training_run=run, document=self.case_doc
        )
        self.assertEqual(link.training_run, run)
        self.assertEqual(link.document, self.case_doc)
        self.assertEqual(run.trainingruncasedoc_set.count(), 1)

    def test_delete_training_run_resets_training_doc_processed(self):
        self.training_doc.processed = True
        self.training_doc.save()
        run = TrainingRun.objects.create(
            model=self.model, source="training_docs"
        )
        TrainingRunTrainingDoc.objects.create(
            training_run=run, document=self.training_doc
        )
        run.delete()
        self.training_doc.refresh_from_db()
        self.assertFalse(self.training_doc.processed)
