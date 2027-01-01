"""
Problems that didn't stop a document being processed: recorded with the run's
results, shown until the document is processed again.
"""

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from detection.issues import IssueKind
from detection.loader import GLiNERModelManager, SpanCatModelManager
from detection.models import Model
from training.tests.base import NetworkBlockerMixin

from ..models import Case, Document, DocumentProcessingIssue
from ..services import process_document_and_create_redactions

TEXT = "Jane went home."


class ProcessingIssueTestCase(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.case = Case.objects.create(
            case_reference="202701", data_subject_name="Jane Doe"
        )
        self.document = self._upload("report.txt")
        for manager in (GLiNERModelManager, SpanCatModelManager):
            manager._instance = None
            self.addCleanup(setattr, manager, "_instance", None)
        for target, kwargs in (
            ("detection.loader._load_gliner_model", {}),
            (
                "detection.extractors.gliner_extractor.extract_with_gliner",
                {"return_value": []},
            ),
            (
                "detection.extractors.spancat_extractor.extract_with_spancat",
                {"return_value": []},
            ),
            (
                "detection.extractors.presidio_provider."
                "PresidioEngineProvider.acquire_snapshot",
                {
                    "return_value": MagicMock(
                        extract_custom=MagicMock(return_value=[]),
                        extract_third_party=MagicMock(return_value=[]),
                        extract_operational=MagicMock(return_value=[]),
                    )
                },
            ),
        ):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _upload(self, name):
        return Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile(name, TEXT.encode()),
        )

    def _process(self):
        process_document_and_create_redactions(self.document.id)
        self.document.refresh_from_db()

    def _recorded(self, document=None):
        return dict(
            (document or self.document).processing_issues.values_list(
                "kind", "details"
            )
        )

    def _record(self, document=None, kind=IssueKind.TRAINED_MODEL_NOT_LOADED):
        return DocumentProcessingIssue.objects.create(
            document=document or self.document,
            kind=kind,
            details={"model": "v2"},
        )


class TrainedModelNotLoadedTests(ProcessingIssueTestCase):
    def _activate(self, name):
        model, _ = Model.objects.get_or_create(
            name=name, defaults={"path": f"/models/{name}"}
        )
        model.is_active = True
        model.save()

    def test_a_model_that_wont_load_is_recorded(self):
        self._activate("v2")

        with (
            patch(
                "detection.loader.load_spancat_model",
                side_effect=ValueError("secret"),
            ),
            self.assertLogs("detection.loader", level="WARNING"),
        ):
            self._process()

        self.assertEqual(
            self.document.status, Document.Status.READY_FOR_REVIEW
        )
        self.assertEqual(
            self._recorded(),
            {IssueKind.TRAINED_MODEL_NOT_LOADED: {"model": "v2"}},
        )

    def test_using_the_previous_model_instead_is_recorded(self):
        self._activate("v1")
        with patch("detection.loader.load_spancat_model"):
            SpanCatModelManager.get_instance()
        self._activate("v2")

        with (
            patch(
                "detection.loader.load_spancat_model", side_effect=ValueError
            ),
            self.assertLogs("detection.loader", level="WARNING"),
        ):
            self._process()

        self.assertEqual(
            self._recorded(),
            {
                IssueKind.TRAINED_MODEL_NOT_LOADED: {
                    "model": "v2",
                    "used_instead": "v1",
                }
            },
        )
        self.assertEqual(self.document.spacy_model.name, "v1")

    def test_nothing_is_recorded_once_the_model_loads(self):
        self._activate("v1")
        with (
            patch(
                "detection.loader.load_spancat_model", side_effect=ValueError
            ),
            self.assertLogs("detection.loader", level="WARNING"),
        ):
            SpanCatModelManager.get_instance()

        with patch("detection.loader.load_spancat_model"):
            self._process()

        self.assertEqual(self._recorded(), {})

    def test_nothing_is_recorded_when_no_model_is_active(self):
        Model.objects.create(name="v1", path="/models/v1")

        self._process()

        self.assertEqual(
            self.document.status, Document.Status.READY_FOR_REVIEW
        )
        self.assertEqual(self._recorded(), {})


@patch(
    "detection.extractors.gemma_extractor.extract_with_gemma",
    side_effect=RuntimeError("secret"),
)
class ContextualAiTests(ProcessingIssueTestCase):
    def test_the_whole_stage_failing_is_recorded(self, _):
        with self.assertLogs("detection.pipeline", level="WARNING"):
            self._process()

        self.assertEqual(
            self.document.status, Document.Status.READY_FOR_REVIEW
        )
        self.assertEqual(
            self._recorded(), {IssueKind.CONTEXTUAL_AI_INCOMPLETE: {}}
        )

    def test_it_is_recorded_beside_another_problem(self, _):
        Model.objects.create(name="v2", path="/models/v2", is_active=True)

        with (
            patch(
                "detection.loader.load_spancat_model", side_effect=ValueError
            ),
            self.assertLogs("detection", level="WARNING"),
        ):
            self._process()

        self.assertEqual(
            set(self._recorded()),
            {
                IssueKind.TRAINED_MODEL_NOT_LOADED,
                IssueKind.CONTEXTUAL_AI_INCOMPLETE,
            },
        )


class IssueLifecycleTests(ProcessingIssueTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(
            get_user_model().objects.create_user("reviewer", password="x")
        )

    def _post(self, name):
        response = self.client.post(
            reverse(name, kwargs={"document_id": self.document.id})
        )
        self.assertEqual(response.status_code, 200)

    def test_a_resubmit_deletes_them(self):
        self._record()
        Document.objects.filter(pk=self.document.pk).update(
            status=Document.Status.READY_FOR_REVIEW
        )

        self._post("document-resubmit")

        self.assertEqual(self._recorded(), {})

    def test_a_cancel_deletes_them(self):
        self._record()

        self._post("document-cancel")

        self.assertEqual(self._recorded(), {})

    def test_deleting_the_document_deletes_them(self):
        self._record()

        self.document.delete()

        self.assertFalse(DocumentProcessingIssue.objects.exists())

    def test_a_cancelled_run_records_nothing(self):
        def cancelled_meanwhile(*args, on_issue, **kwargs):
            on_issue(IssueKind.TRAINED_MODEL_NOT_LOADED, model="v2")
            Document.objects.filter(pk=self.document.pk).update(
                status=Document.Status.UNPROCESSED, processing_task_id=None
            )
            return TEXT, [], [], None

        with patch(
            "cases.services.extract_entities_from_text",
            side_effect=cancelled_meanwhile,
        ):
            self._process()

        self.assertEqual(self.document.status, Document.Status.UNPROCESSED)
        self.assertEqual(self._recorded(), {})

    def test_each_kind_is_held_once_per_document(self):
        self._record()

        with self.assertRaises(IntegrityError), transaction.atomic():
            self._record()


class IssueApiTests(ProcessingIssueTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(
            get_user_model().objects.create_superuser("admin", password="x")
        )
        self._finish(self.document)

    def _finish(self, document):
        self._record(document)
        Document.objects.filter(pk=document.pk).update(
            status=Document.Status.READY_FOR_REVIEW,
            processing_finished_at=timezone.now(),
        )

    def _urls(self):
        case = {"case_id": self.case.id}
        return {
            "case": reverse("case-detail", kwargs=case),
            "documents": reverse("document-list-create", kwargs=case),
            "processing": reverse("processing-ended"),
        }

    def test_every_response_about_a_document_has_them(self):
        document = {"document_id": self.document.id}
        review = reverse(
            "document-review", kwargs={"case_id": self.case.id, **document}
        )
        expected = [
            {
                "kind": "TRAINED_MODEL_NOT_LOADED",
                "details": {"model": "v2"},
            }
        ]

        def rows(data):
            for key in ("documents", "results"):
                if key in data:
                    return data[key]
            return data if isinstance(data, list) else [data]

        urls = {
            **self._urls(),
            "document": reverse("document-detail", kwargs=document),
            "review": review,
        }
        for label, url in urls.items():
            with self.subTest(label):
                [row] = rows(self.client.get(url).json())
                self.assertEqual(row["processing_issues"], expected)

        self.assertEqual(
            self.client.get(review).json()["status"], "Ready for Review"
        )

    def test_more_documents_take_no_more_queries(self):
        for label, url in self._urls().items():
            with self.subTest(label):
                with CaptureQueriesContext(connection) as one:
                    self.client.get(url)
                for n in range(3):
                    self._finish(self._upload(f"{label}-{n}.txt"))
                with CaptureQueriesContext(connection) as several:
                    self.client.get(url)
                self.assertEqual(len(one), len(several))
