"""
The Processing page's data: when a document was queued, and the two lists of
what is being processed and what has ended.
"""

import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django_q.models import Task
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APIClient

from training.models import TrainingControl
from training.tests.base import NetworkBlockerMixin

from ..models import Case, Document
from ..processing_errors import (
    FAILED,
    INTERRUPTED,
    NO_TEXT,
    TIMED_OUT,
    ProcessingFailed,
)
from ..services import (
    process_document_and_create_redactions,
    release_waiting_documents,
)

User = get_user_model()

UPLOADED = "2026-12-01T09:00:00Z"
LATER = "2026-12-01T09:30:00Z"

IN_PROGRESS = reverse("processing-in-progress")
ENDED = reverse("processing-ended")


def _start_training():
    TrainingControl.get()
    TrainingControl.objects.filter(pk=1).update(
        started_at=timezone.now(), heartbeat_at=timezone.now()
    )


def _end_training():
    TrainingControl.objects.filter(pk=1).update(
        started_at=None, heartbeat_at=None
    )


class ProcessingListTestCase(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.case = Case.objects.create(
            case_reference="202612", data_subject_name="Jane Doe"
        )
        self.client = APIClient()

    def _upload(self, name="doc.txt"):
        return Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile(name, b"content"),
        )


class QueuedTimeTests(ProcessingListTestCase):
    def assertQueuedAt(self, document, expected):
        document.refresh_from_db()
        self.assertEqual(
            document.processing_queued_at, parse_datetime(expected)
        )

    def test_an_upload_sets_it(self):
        with freeze_time(UPLOADED):
            doc = self._upload()

        self.assertQueuedAt(doc, UPLOADED)

    def test_a_resubmit_sets_a_new_one(self):
        with freeze_time(UPLOADED):
            doc = self._upload()
        Document.objects.filter(pk=doc.pk).update(status=Document.Status.ERROR)
        self.client.force_authenticate(
            User.objects.create_user(username="reviewer", password="pw")
        )

        with freeze_time(LATER):
            response = self.client.post(
                reverse("document-resubmit", kwargs={"document_id": doc.id})
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertQueuedAt(doc, LATER)

    def test_a_document_held_on_upload_keeps_it_when_released(self):
        with freeze_time(UPLOADED):
            _start_training()
            doc = self._upload()
        self.assertQueuedAt(doc, UPLOADED)
        _end_training()

        with freeze_time(LATER):
            self.assertEqual(release_waiting_documents(), 1)

        self.assertQueuedAt(doc, UPLOADED)
        self.assertEqual(doc.status, Document.Status.PROCESSING)

    def test_a_document_held_when_its_task_starts_keeps_it_when_released(self):
        with freeze_time(UPLOADED):
            doc = self._upload()
            _start_training()
            process_document_and_create_redactions(doc.id)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.WAITING)
        _end_training()

        with freeze_time(LATER):
            self.assertEqual(release_waiting_documents(), 1)

        self.assertQueuedAt(doc, UPLOADED)

    def test_a_held_document_with_no_queued_time_is_not_given_one(self):
        """
        Held before the time was recorded: when it's released isn't when it
        was queued, so its wait stays unknown.
        """
        _start_training()
        doc = self._upload()
        Document.objects.filter(pk=doc.pk).update(processing_queued_at=None)
        _end_training()

        release_waiting_documents()

        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.PROCESSING)
        self.assertIsNone(doc.processing_queued_at)


class ProcessingApiTests(ProcessingListTestCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.client.force_authenticate(
            User.objects.create_user(
                username="admin", password="pw", is_staff=True
            )
        )

    def _document(
        self, name, doc_status, queued=None, started=None, finished=None
    ):
        """A document in *doc_status*, its times given in minutes ago."""

        def ago(minutes):
            if minutes is None:
                return None
            return self.now - timedelta(minutes=minutes)

        with patch(
            "cases.models.async_task", side_effect=lambda *a: uuid.uuid4().hex
        ):
            doc = self._upload(name)
        Document.objects.filter(pk=doc.pk).update(
            status=doc_status,
            processing_queued_at=ago(queued),
            processing_started_at=ago(started),
            processing_finished_at=ago(finished),
        )
        doc.refresh_from_db()
        return doc

    def _failed(self, name, result, finished=1):
        doc = self._document(name, Document.Status.ERROR, 9, 8, finished)
        if result is not None:
            Task.objects.create(
                id=doc.processing_task_id,
                name=name,
                func="cases.tasks.process_document_and_create_redactions",
                started=self.now,
                stopped=self.now,
                success=False,
                result=result,
            )
        return doc

    def _get(self, url, **params):
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    @staticmethod
    def _states(rows):
        return [(row["filename"], row["state"]) for row in rows]

    def test_in_progress_lists_running_then_queued_then_waiting(self):
        S = Document.Status
        self._document("held.pdf", S.WAITING, queued=50)
        self._document("queued-second.pdf", S.PROCESSING, queued=5)
        self._document("queued-first.pdf", S.PROCESSING, queued=20)
        self._document("running-new.pdf", S.PROCESSING, queued=30, started=2)
        self._document("running-old.pdf", S.PROCESSING, queued=30, started=9)
        self._document("ready.pdf", S.READY_FOR_REVIEW, 9, 8, 7)
        self._document("failed.pdf", S.ERROR, 9, 8, 7)
        self._document("cancelled.pdf", S.UNPROCESSED, 9, 8)

        rows = self._get(IN_PROGRESS)

        self.assertEqual(
            self._states(rows),
            [
                ("running-old.pdf", "running"),
                ("running-new.pdf", "running"),
                ("queued-first.pdf", "queued"),
                ("queued-second.pdf", "queued"),
                ("held.pdf", "waiting"),
            ],
        )

    def test_ended_lists_the_newest_first(self):
        S = Document.Status
        self._document("oldest.pdf", S.COMPLETED, 30, 29, 28)
        self._document("newest.pdf", S.READY_FOR_REVIEW, 9, 8, 1)
        self._document("failed.pdf", S.ERROR, 9, 8, 5)
        self._document("running.pdf", S.PROCESSING, 9, 8)
        self._document("held.pdf", S.WAITING, 9)
        self._document("cancelled.pdf", S.UNPROCESSED, 9, 8, 7)
        # Processed before the finish time was recorded.
        self._document("unrecorded.pdf", S.READY_FOR_REVIEW)

        data = self._get(ENDED)

        self.assertEqual(
            self._states(data["results"]),
            [
                ("newest.pdf", "finished"),
                ("failed.pdf", "error"),
                ("oldest.pdf", "finished"),
            ],
        )

    def test_a_row_has_its_case_and_times(self):
        doc = self._document("done.pdf", Document.Status.COMPLETED, 9, 8, 7)

        [row] = self._get(ENDED)["results"]

        self.assertEqual(
            row,
            {
                "id": str(doc.id),
                "filename": "done.pdf",
                "case_id": str(self.case.id),
                "case_reference": "202612",
                "state": "finished",
                "processing_queued_at": row["processing_queued_at"],
                "processing_started_at": row["processing_started_at"],
                "processing_finished_at": row["processing_finished_at"],
                "processing_error": None,
                "processing_issues": [],
            },
        )
        for field in ("queued", "started", "finished"):
            name = f"processing_{field}_at"
            with self.subTest(name):
                self.assertEqual(parse_datetime(row[name]), getattr(doc, name))

    def test_ended_can_be_filtered_by_state(self):
        S = Document.Status
        self._document("ready.pdf", S.READY_FOR_REVIEW, 9, 8, 3)
        self._document("completed.pdf", S.COMPLETED, 9, 8, 2)
        self._document("failed.pdf", S.ERROR, 9, 8, 1)

        errors = self._get(ENDED, state="error")
        finished = self._get(ENDED, state="finished")

        self.assertEqual(
            self._states(errors["results"]), [("failed.pdf", "error")]
        )
        self.assertEqual(
            self._states(finished["results"]),
            [("completed.pdf", "finished"), ("ready.pdf", "finished")],
        )

    def test_an_unknown_state_is_refused(self):
        response = self.client.get(ENDED, {"state": "running"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_ended_is_paginated(self):
        for n in range(3):
            self._document(
                f"{n}.pdf", Document.Status.COMPLETED, 9, 8, finished=n
            )

        first = self._get(ENDED, page_size=2)
        second = self._get(ENDED, page_size=2, page=2)

        self.assertEqual(first["count"], 3)
        self.assertEqual(
            [r["filename"] for r in first["results"]], ["0.pdf", "1.pdf"]
        )
        self.assertEqual([r["filename"] for r in second["results"]], ["2.pdf"])

    def test_each_failure_gives_its_reason_but_never_the_failure_text(self):
        trace = "Traceback: secret"
        self._failed(
            "slow.pdf",
            f"Task exceeded maximum timeout value (1800 seconds) : {trace}",
        )
        self._failed("scan.pdf", f"{ProcessingFailed(NO_TEXT)} : {trace}")
        self._failed("crash.pdf", f"boom : {trace}")
        self._failed("killed.pdf", None)

        data = self._get(ENDED)

        self.assertEqual(
            {r["filename"]: r["processing_error"] for r in data["results"]},
            {
                "slow.pdf": TIMED_OUT,
                "scan.pdf": NO_TEXT,
                "crash.pdf": FAILED,
                "killed.pdf": INTERRUPTED,
            },
        )
        self.assertNotIn("secret", str(data))

    def test_more_rows_take_no_more_queries_and_no_text_is_loaded(self):
        def add(n):
            self._failed(f"failed-{n}.pdf", "boom : trace")
            self._document(f"queued-{n}.pdf", Document.Status.PROCESSING, 1)

        add(0)
        for url in (IN_PROGRESS, ENDED):
            with self.subTest(url):
                with CaptureQueriesContext(connection) as one:
                    self._get(url)
                for n in range(1, 4):
                    add(f"{url}-{n}".replace("/", "_"))
                with CaptureQueriesContext(connection) as several:
                    self._get(url)

                self.assertEqual(len(several), len(one))
                for query in several.captured_queries:
                    self.assertNotIn("extracted_", query["sql"])

    def test_a_deleted_cases_documents_are_gone(self):
        self._document("done.pdf", Document.Status.COMPLETED, 9, 8, 7)
        self._document("queued.pdf", Document.Status.PROCESSING, 9)

        self.case.delete()

        self.assertEqual(self._get(IN_PROGRESS), [])
        self.assertEqual(self._get(ENDED)["results"], [])

    def test_only_administrators_can_read_them(self):
        reviewer = User.objects.create_user(username="reviewer", password="pw")
        for user, expected in (
            (reviewer, status.HTTP_403_FORBIDDEN),
            (None, status.HTTP_401_UNAUTHORIZED),
        ):
            self.client.force_authenticate(user)
            for url in (IN_PROGRESS, ENDED):
                with self.subTest(url, user=user):
                    self.assertEqual(
                        self.client.get(url).status_code, expected
                    )
