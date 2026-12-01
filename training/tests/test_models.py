import shutil
import tempfile

from auditlog.registry import auditlog
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from cases.models import Case
from cases.models import Document as CaseDocument

from ..models import (
    DEFAULT_SYSTEM_PROMPT,
    CustomDenyListItem,
    CustomPattern,
    CustomRecognizer,
    LLMPromptSettings,
    Model,
    TrainingDocument,
    TrainingEntity,
    TrainingRun,
    TrainingRunCaseDoc,
    TrainingRunTrainingDoc,
)
from .base import NetworkBlockerMixin

User = get_user_model()
MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class ModelModelTests(NetworkBlockerMixin, TestCase):
    def test_model_str(self):
        model_active = Model.objects.create(
            name="active_model", path="/path/to/active", is_active=True
        )
        self.assertEqual(str(model_active), "active_model (Active)")

        model_inactive = Model.objects.create(
            name="inactive_model", path="/path/to/inactive", is_active=False
        )
        self.assertEqual(str(model_inactive), "inactive_model (Inactive)")

    def test_single_active_model_constraint(self):
        model1 = Model.objects.create(
            name="model1", path="/path/to/model1", is_active=True
        )
        self.assertTrue(model1.is_active)

        model2 = Model.objects.create(
            name="model2", path="/path/to/model2", is_active=True
        )
        self.assertTrue(model2.is_active)

        model1.refresh_from_db()
        self.assertFalse(model1.is_active)

        model2.save()
        self.assertTrue(model2.is_active)
        model1.refresh_from_db()
        self.assertFalse(model1.is_active)

        Model.objects.create(
            name="model3", path="/path/to/model3", is_active=False
        )
        model2.refresh_from_db()
        self.assertTrue(model2.is_active)


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class TrainingDocumentModelTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser", password="password"
        )

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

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


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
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

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def test_training_entity_str(self):
        entity = TrainingEntity.objects.create(
            document=self.doc,
            start_char=0,
            end_char=10,
            label=TrainingEntity.EntityType.OPERATIONAL,
        )
        self.assertIn("OPERATIONAL: 0-10", str(entity))
        self.assertIn("(DocForEntities)", str(entity))


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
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

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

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


class LLMPromptSettingsTests(NetworkBlockerMixin, TestCase):
    def test_default_prompt_asks_for_every_schema_type(self):
        # Gap-fill only uses OP_DATA; a prompt that never asks for it leaves
        # the Gemma stage with nothing to fill (ADR-0005).
        from ..extractors.gemma_extractor import REDACTION_SCHEMA

        types = REDACTION_SCHEMA["properties"]["redactions"]["items"][
            "properties"
        ]["redaction_type"]["enum"]
        for redaction_type in types:
            with self.subTest(redaction_type=redaction_type):
                self.assertIn(f"{redaction_type} -", DEFAULT_SYSTEM_PROMPT)

    def test_get_creates_record_with_default_prompt_when_none_exists(self):
        self.assertEqual(LLMPromptSettings.objects.count(), 0)
        obj = LLMPromptSettings.get()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(obj.system_prompt, DEFAULT_SYSTEM_PROMPT)

    def test_get_returns_existing_record(self):
        LLMPromptSettings.objects.create(pk=1, system_prompt="custom prompt")
        obj = LLMPromptSettings.get()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(obj.system_prompt, "custom prompt")

    def test_save_enforces_singleton(self):
        LLMPromptSettings.objects.create(pk=1, system_prompt="first")
        second = LLMPromptSettings(system_prompt="second")
        second.save()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(
            LLMPromptSettings.objects.get(pk=1).system_prompt, "second"
        )


class AuditRegistrationTests(TestCase):
    def test_recognizer_and_prompt_settings_are_audited(self):
        for model in (
            CustomRecognizer,
            CustomPattern,
            CustomDenyListItem,
            LLMPromptSettings,
        ):
            with self.subTest(model=model.__name__):
                self.assertTrue(auditlog.contains(model))
