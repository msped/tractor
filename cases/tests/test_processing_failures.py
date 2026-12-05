"""
A processing run that dies — timed out, its worker killed, or nothing to
read — must leave its document in Error, never stuck in Processing.
"""

import shutil
import tempfile
import uuid
from datetime import timedelta
from multiprocessing import Value
from queue import Queue
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from django_q.brokers import get_broker
from django_q.exceptions import TimeoutException
from django_q.models import OrmQ, Task
from django_q.monitor import monitor
from django_q.signing import SignedPackage
from django_q.tasks import async_task
from django_q.worker import worker

from training.tests.base import NetworkBlockerMixin

from ..models import Case, Document, Redaction
from ..processing_errors import (
    FAILED,
    INTERRUPTED,
    NO_TEXT,
    TIMED_OUT,
    ProcessingFailed,
    processing_error,
)
from ..serializers import DocumentSerializer
from ..services import mark_stalled_processing
from ..tasks import process_document_and_create_redactions as task

MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class ProcessingFailureTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        self.case = Case.objects.create(
            case_reference="223001", data_subject_name="Jane Doe"
        )
        self.document = Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile(
                "document.pdf", b"content", "application/pdf"
            ),
            status=Document.Status.PROCESSING,
        )

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def test_a_run_that_times_out_leaves_the_document_in_error(self):
        timeout = TimeoutException(
            "Task exceeded maximum timeout value (1800 seconds)"
        )

        with (
            patch(
                "cases.services.process_document_and_create_redactions",
                side_effect=timeout,
            ),
            self.assertRaises(TimeoutException),
            self.assertLogs("cases.tasks", level="ERROR"),
        ):
            task(self.document.id)

        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.ERROR)
        self.assertIsNotNone(self.document.processing_finished_at)

    def test_a_redelivered_run_marks_error_without_reprocessing(self):
        """
        django-q re-delivers a task whose worker died. The first attempt may
        already have saved its suggestions, so running again would add them
        a second time.
        """
        # What the first attempt left behind before its worker died.
        Document.objects.filter(pk=self.document.pk).update(
            processing_started_at=timezone.now()
        )
        Redaction.objects.create(
            document=self.document,
            start_char=0,
            end_char=4,
            text="Jane",
            redaction_type=Redaction.RedactionType.THIRD_PARTY_PII,
            is_suggestion=True,
        )

        with (
            patch("cases.services.extract_entities_from_text") as extract,
            self.assertRaises(ProcessingFailed) as raised,
        ):
            task(self.document.id)

        extract.assert_not_called()
        self.assertEqual(raised.exception.reason, INTERRUPTED)
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.ERROR)
        self.assertIsNotNone(self.document.processing_finished_at)
        self.assertEqual(self.document.redactions.count(), 1)

    def test_a_file_with_no_text_ends_as_a_failure(self):
        """
        Ending as a failure keeps django-q's Task row, which the reason is
        read from later; successful rows are pruned.
        """
        with (
            patch("cases.services.SpanCatModelManager") as spancat,
            patch("cases.services.GLiNERModelManager"),
            patch(
                "cases.services.extract_entities_from_text",
                return_value=(None, [], [], None),
            ),
            self.assertRaises(ProcessingFailed) as raised,
        ):
            spancat.get_instance.return_value.get_model_entry.return_value = (
                None
            )
            task(self.document.id)

        self.assertEqual(raised.exception.reason, NO_TEXT)
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.ERROR)

    def test_sweep_marks_only_runs_older_than_the_time_limit(self):
        """
        A killed worker records nothing, so the sweep is what notices: no
        live run can be older than the task time limit.
        """
        now = timezone.now()

        def doc(name, status, started_minutes_ago):
            d = Document.objects.create(
                case=self.case,
                original_file=SimpleUploadedFile(
                    name, b"x", "application/pdf"
                ),
            )
            started = (
                None
                if started_minutes_ago is None
                else now - timedelta(minutes=started_minutes_ago)
            )
            Document.objects.filter(pk=d.pk).update(
                status=status, processing_started_at=started
            )
            return d

        stalled = doc("stalled.pdf", Document.Status.PROCESSING, 40)
        running = doc("running.pdf", Document.Status.PROCESSING, 25)
        queued = doc("queued.pdf", Document.Status.PROCESSING, None)
        ready = doc("ready.pdf", Document.Status.READY_FOR_REVIEW, 40)

        with self.assertLogs("cases.services", level="WARNING"):
            mark_stalled_processing()

        expected = {
            stalled: Document.Status.ERROR,
            running: Document.Status.PROCESSING,
            queued: Document.Status.PROCESSING,
            ready: Document.Status.READY_FOR_REVIEW,
        }
        for d, status in expected.items():
            with self.subTest(document=d.filename):
                d.refresh_from_db()
                self.assertEqual(d.status, status)
        self.assertIsNotNone(stalled.processing_finished_at)

    # The reason a document is in Error is read back from django-q's Task row
    # for its processing_task_id, in the form django-q stores a failure:
    # "<exception message> : <traceback>".

    def _ended(self, status, task_success=None, task_result=None):
        task_id = uuid.uuid4().hex
        Document.objects.filter(pk=self.document.pk).update(
            status=status, processing_task_id=task_id
        )
        if task_success is not None:
            now = timezone.now()
            Task.objects.create(
                id=task_id,
                name="task",
                func="cases.tasks.process_document_and_create_redactions",
                started=now,
                stopped=now,
                success=task_success,
                result=task_result,
            )
        self.document.refresh_from_db()
        return processing_error(self.document)

    def test_reason_for_each_way_a_run_ends_in_error(self):
        traceback = "Traceback (most recent call last): ..."
        cases = [
            (
                "timed out",
                False,
                "Task exceeded maximum timeout value (1800 seconds)"
                f" : {traceback}",
                TIMED_OUT,
            ),
            (
                "no text",
                False,
                f"{ProcessingFailed(NO_TEXT)} : {traceback}",
                NO_TEXT,
            ),
            (
                "redelivered after a death",
                False,
                f"{ProcessingFailed(INTERRUPTED)} : {traceback}",
                INTERRUPTED,
            ),
            ("crashed", False, f"boom : {traceback}", FAILED),
            # A killed worker records nothing; a late re-delivery that found
            # the document already in Error ends successfully.
            ("no task row", None, None, INTERRUPTED),
            ("successful row", True, None, INTERRUPTED),
        ]
        for label, success, result, expected in cases:
            with self.subTest(label):
                reason = self._ended(Document.Status.ERROR, success, result)
                self.assertEqual(reason, expected)

    def test_no_reason_unless_the_document_is_in_error(self):
        reason = self._ended(
            Document.Status.READY_FOR_REVIEW, False, "boom : traceback"
        )

        self.assertIsNone(reason)

    def test_the_api_gives_the_reason_but_never_the_failure_text(self):
        self._ended(
            Document.Status.ERROR,
            False,
            "Task exceeded maximum timeout value (1800 seconds) : secret",
        )

        data = DocumentSerializer(self.document).data

        self.assertEqual(data["processing_error"], TIMED_OUT)
        self.assertNotIn("secret", str(data))

    def test_a_fresh_run_is_not_mistaken_for_a_redelivery(self):
        """start_processing clears the start time, so a resubmit runs."""
        Document.objects.filter(pk=self.document.pk).update(
            processing_started_at=timezone.now()
        )
        self.document.refresh_from_db()
        self.document.start_processing()

        with (
            patch("cases.services.SpanCatModelManager") as spancat,
            patch("cases.services.GLiNERModelManager"),
            patch(
                "cases.services.extract_entities_from_text",
                return_value=("Jane went home.", [], [], None),
            ),
        ):
            spancat.get_instance.return_value.get_model_entry.return_value = (
                None
            )
            task(self.document.id)

        self.document.refresh_from_db()
        self.assertEqual(
            self.document.status, Document.Status.READY_FOR_REVIEW
        )


def _fails():
    raise RuntimeError("boom")


class FailedTaskTests(TestCase):
    """
    django-q must clear a failed task from its queue. If it doesn't, the
    task runs again a couple of hours later; for processing, that re-run
    stops early as a success and wipes the failure the Error reason is
    read from.
    """

    def test_a_failed_task_is_not_put_back_on_the_queue(self):
        broker = get_broker()
        async_task(f"{__name__}._fails")
        [(ack_id, payload)] = broker.dequeue()
        queued = SignedPackage.loads(payload)
        queued["ack_id"] = ack_id

        tasks, results = Queue(), Queue()
        tasks.put(queued)
        tasks.put("STOP")
        # django-q closes the DB connection between tasks, which would end
        # the test's transaction.
        with (
            patch("django_q.worker.close_old_django_connections"),
            patch("django_q.monitor.close_old_django_connections"),
        ):
            worker(tasks, results, Value("f", -1))
            results.put("STOP")
            monitor(results, broker)

        self.assertFalse(Task.objects.get(id=queued["id"]).success)
        self.assertFalse(OrmQ.objects.exists())
