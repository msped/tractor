"""
While a training run is live, document processing waits for it (the training
window, #228): documents are held as WAITING and start when the run ends.
"""

import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_q.models import OrmQ, Schedule
from rest_framework import status
from rest_framework.test import APIClient

from training.models import TrainingControl
from training.tests.base import NetworkBlockerMixin

from ..models import Case, Document
from ..services import (
    process_document_and_create_redactions,
    release_waiting_documents,
)

User = get_user_model()
MEDIA_ROOT = tempfile.mkdtemp()


def _start_training():
    control = TrainingControl.get()
    control.started_at = control.heartbeat_at = timezone.now()
    control.save()


def _end_training():
    TrainingControl.objects.filter(pk=1).update(
        started_at=None, heartbeat_at=None
    )


def _queued_document_ids():
    return [q.task["args"][0] for q in OrmQ.objects.all()]


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class TrainingWindowTestCase(NetworkBlockerMixin, TestCase):
    def setUp(self):
        OrmQ.objects.all().delete()
        self.case = Case.objects.create(
            case_reference="202612", data_subject_name="Window Test"
        )

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def _upload(self, name="doc.txt"):
        return Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile(name, b"content"),
        )


class HoldingTests(TrainingWindowTestCase):
    def test_an_upload_during_training_waits_with_nothing_queued(self):
        _start_training()

        doc = self._upload()

        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.WAITING)
        self.assertIsNone(doc.processing_task_id)
        self.assertEqual(OrmQ.objects.count(), 0)

    def test_the_uploaded_instance_says_waiting_too(self):
        """The upload response is built from the instance, not a reload."""
        _start_training()

        doc = self._upload()

        self.assertEqual(doc.status, Document.Status.WAITING)

    def test_an_upload_with_no_training_processes_as_before(self):
        doc = self._upload()

        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.PROCESSING)
        self.assertEqual(_queued_document_ids(), [doc.id])

    def test_a_run_that_stopped_checking_in_holds_nothing(self):
        control = TrainingControl.get()
        control.started_at = timezone.now() - timedelta(hours=3)
        control.heartbeat_at = timezone.now() - timedelta(hours=3)
        control.save()

        doc = self._upload()

        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.PROCESSING)

    @patch("cases.services.extract_entities_from_text")
    @patch("cases.services.SpanCatModelManager")
    @patch("cases.services.GLiNERModelManager")
    def test_a_queued_document_waits_if_training_started_first(
        self, gliner, spancat, extract
    ):
        doc = self._upload()
        _start_training()

        process_document_and_create_redactions(doc.id)

        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.WAITING)
        self.assertIsNone(doc.processing_task_id)
        self.assertIsNone(doc.processing_started_at)
        # Stopped before any model was touched.
        gliner.get_instance.assert_not_called()
        spancat.get_instance.assert_not_called()
        extract.assert_not_called()


class ReleaseTests(TrainingWindowTestCase):
    def test_waiting_documents_start_oldest_upload_first(self):
        _start_training()
        first, second, third = (self._upload(f"{n}.txt") for n in "abc")
        Document.objects.filter(pk=first.pk).update(
            uploaded_at=timezone.now() - timedelta(minutes=3)
        )
        Document.objects.filter(pk=second.pk).update(
            uploaded_at=timezone.now() - timedelta(minutes=2)
        )
        Document.objects.filter(pk=third.pk).update(
            uploaded_at=timezone.now() - timedelta(minutes=1)
        )
        _end_training()

        released = release_waiting_documents()

        self.assertEqual(released, 3)
        self.assertEqual(
            _queued_document_ids(), [first.id, second.id, third.id]
        )
        for doc in (first, second, third):
            doc.refresh_from_db()
            self.assertEqual(doc.status, Document.Status.PROCESSING)
            self.assertIsNotNone(doc.processing_task_id)

    def test_nothing_is_released_while_a_run_is_live(self):
        _start_training()
        doc = self._upload()

        released = release_waiting_documents()

        self.assertEqual(released, 0)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.WAITING)
        self.assertEqual(OrmQ.objects.count(), 0)

    def test_only_waiting_documents_are_started(self):
        doc = self._upload()
        OrmQ.objects.all().delete()
        Document.objects.filter(pk=doc.pk).update(
            status=Document.Status.UNPROCESSED
        )

        self.assertEqual(release_waiting_documents(), 0)
        self.assertEqual(OrmQ.objects.count(), 0)

    def test_the_backstop_runs_every_five_minutes(self):
        schedule = Schedule.objects.get(name="release_waiting_documents")

        self.assertEqual(
            schedule.func, "cases.tasks.release_waiting_documents"
        )
        self.assertEqual(schedule.schedule_type, Schedule.MINUTES)
        self.assertEqual(schedule.minutes, 5)
        self.assertEqual(schedule.kwargs, "q_options={'save': False}")


class ViewTests(TrainingWindowTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(
            User.objects.create_user(username="reviewer", password="pw")
        )

    def test_resubmit_during_training_waits(self):
        doc = self._upload()
        Document.objects.filter(pk=doc.pk).update(status=Document.Status.ERROR)
        OrmQ.objects.all().delete()
        _start_training()

        response = self.client.post(
            reverse("document-resubmit", kwargs={"document_id": doc.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.WAITING)
        self.assertEqual(OrmQ.objects.count(), 0)

    def test_cancelling_a_waiting_document_takes_it_out_of_the_release(self):
        _start_training()
        doc = self._upload()

        response = self.client.post(
            reverse("document-cancel", kwargs={"document_id": doc.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.UNPROCESSED)

        _end_training()
        self.assertEqual(release_waiting_documents(), 0)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.UNPROCESSED)

    def test_the_api_labels_a_waiting_document(self):
        _start_training()
        doc = self._upload()

        response = self.client.get(
            reverse("document-detail", kwargs={"document_id": doc.id})
        )

        self.assertEqual(response.data["status"], "Waiting for training")

    def test_exports_are_not_held(self):
        doc = self._upload()
        Document.objects.filter(pk=doc.pk).update(
            status=Document.Status.COMPLETED
        )
        OrmQ.objects.all().delete()
        _start_training()

        response = self.client.post(
            reverse("case-export", kwargs={"case_id": self.case.id})
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(
            [q.func() for q in OrmQ.objects.all()],
            ["cases.tasks.export_case_documents"],
        )
