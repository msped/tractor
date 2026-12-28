import io
import shutil
import tempfile
import zipfile
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django_q.models import Schedule
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APIClient, APITestCase, override_settings

from cases.models import Case, Document

from ..models import Model, TrainingControl, TrainingDocument, TrainingRun
from .base import NetworkBlockerMixin
from .test_tasks import _picked_up_at, _queue_training_run

User = get_user_model()


@override_settings(Q_CLUSTER={"sync": True})
class BaseTrainingAPITestCase(NetworkBlockerMixin, APITestCase):
    """Base class for training API tests with shared setup."""

    def setUp(self):
        """Set up users and initial data for tests."""
        self.client = APIClient()
        self.admin_user = User.objects.create_superuser(
            "admin", "admin@example.com", "password"
        )
        self.regular_user = User.objects.create_user(
            "user", "user@example.com", "password"
        )

        # Clear any models seeded by migrations (e.g. legacy GLiNER entry)
        Model.objects.all().delete()
        self.model = Model.objects.create(
            name="test_model_v1", path="/path/to/model_v1"
        )
        TrainingRun.objects.create(model=self.model, source="redactions")
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        zip_buffer.seek(0)
        self.docx_file = SimpleUploadedFile(
            "test.docx",
            zip_buffer.read(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )


class ModelViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_to_model_views_fails(self):
        """Unauthenticated users get 401 on model views."""
        list_url = reverse("model-list-create")
        detail_url = reverse("model-detail", kwargs={"pk": self.model.pk})
        set_active_url = reverse(
            "model-set-active", kwargs={"pk": self.model.pk}
        )

        self.assertEqual(
            self.client.get(list_url).status_code, status.HTTP_401_UNAUTHORIZED
        )
        self.assertEqual(
            self.client.get(detail_url).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(set_active_url).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_regular_user_access_to_model_views_fails(self):
        """Non-admin users get 403 on model views."""
        self.client.force_authenticate(user=self.regular_user)
        list_url = reverse("model-list-create")
        detail_url = reverse("model-detail", kwargs={"pk": self.model.pk})
        set_active_url = reverse(
            "model-set-active", kwargs={"pk": self.model.pk}
        )

        self.assertEqual(
            self.client.get(list_url).status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(
            self.client.get(detail_url).status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(
            self.client.post(set_active_url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    @patch("training.loader._load_spancat_model")
    def test_set_active_marks_model_active_without_loading_it(self, mock_load):
        """Documents are processed in the worker, so the web process has no
        use for the model; loading it there only costs memory."""
        model_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, model_dir, ignore_errors=True)
        current = Model.objects.create(
            name="current", path="/path/to/current", is_active=True
        )
        target = Model.objects.create(name="target", path=model_dir)
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(
            reverse("model-set-active", kwargs={"pk": target.pk})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        target.refresh_from_db()
        current.refresh_from_db()
        self.assertTrue(target.is_active)
        self.assertFalse(current.is_active)
        mock_load.assert_not_called()

    def test_set_active_rejects_model_whose_files_are_missing(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(
            reverse("model-set-active", kwargs={"pk": self.model.pk})
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.model.refresh_from_db()
        self.assertFalse(self.model.is_active)

    def test_list_models_as_admin(self):
        """Admin can list all models."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("model-list-create")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["name"], self.model.name)

    def test_create_model_as_admin(self):
        """Admin can create a new model entry."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("model-list-create")
        data = {"name": "new-model-v2"}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Model.objects.count(), 2)

    def test_delete_model_as_admin(self):
        """Admin can delete a model entry not referenced by any documents."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("model-detail", kwargs={"pk": self.model.pk})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(Model.objects.count(), 0)

    def test_delete_model_blocked_when_used_by_documents(self):
        """Admin cannot delete a model that has been used to process documents."""
        case = Case.objects.create(
            case_reference="T001",
            data_subject_name="Test Subject",
            created_by=self.admin_user,
        )
        Document.objects.create(
            case=case,
            original_file=SimpleUploadedFile("doc.docx", b"content"),
            spacy_model=self.model,
        )
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("model-detail", kwargs={"pk": self.model.pk})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("Cannot delete", response.data["detail"])
        self.assertEqual(Model.objects.count(), 1)

    def test_set_active_model_not_found(self):
        """Setting a non-existent model as active returns 404."""
        self.client.force_authenticate(user=self.admin_user)
        non_existent_pk = "11111111-1111-1111-1111-111111111111"
        url = reverse("model-set-active", kwargs={"pk": non_existent_pk})
        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class TrainingDocumentViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        """Unauthenticated users get 401."""
        url = reverse("training-document-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED
        )

    def test_regular_user_access_fails(self):
        """Non-admin users get 403."""
        self.client.force_authenticate(user=self.regular_user)
        url = reverse("training-document-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_403_FORBIDDEN
        )

    def test_create_training_doc_as_admin(self):
        """Admin can upload a .docx training document."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-document-list")
        data = {"name": "test.docx", "original_file": self.docx_file}
        response = self.client.post(url, data, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(TrainingDocument.objects.count(), 1)
        doc = TrainingDocument.objects.first()
        self.assertEqual(doc.created_by, self.admin_user)
        self.assertRegex(doc.original_file.name, r"/test(_\w+)?\.docx$")

    def test_create_training_doc_without_file_returns_400(self):
        """Omitting the file must return 400, not crash with a 500."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-document-list")
        response = self.client.post(
            url, {"name": "test.docx"}, format="multipart"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(TrainingDocument.objects.count(), 0)

    def test_create_training_doc_wrong_file_type(self):
        """Uploading a non-docx file should fail with a 400 error."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-document-list")
        txt_file = SimpleUploadedFile("test.txt", b"file_content")
        data = {"name": "test.txt", "original_file": txt_file}
        response = self.client.post(url, data, format="multipart")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Only .docx files are supported.", str(response.data))
        self.assertEqual(TrainingDocument.objects.count(), 0)


class TrainingScheduleViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        """Unauthenticated users get 401."""
        url = reverse("schedule-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED
        )

    def test_regular_user_access_fails(self):
        """Non-admin users get 403."""
        self.client.force_authenticate(user=self.regular_user)
        url = reverse("schedule-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_403_FORBIDDEN
        )

    def test_list_schedules_as_admin(self):
        """Admin can list training schedules."""
        Schedule.objects.create(
            func="training.tasks.train_model", schedule_type=Schedule.DAILY
        )
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("schedule-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            response.data[0]["func"], "training.tasks.train_model"
        )

    def test_create_schedule_as_admin(self):
        """Admin can create a new training schedule."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("schedule-list")
        data = {
            "func": "training.tasks.train_model",
            "schedule_type": Schedule.WEEKLY,
            "kwargs": "redactions",
        }
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Schedule.objects.filter(func="training.tasks.train_model").exists()
        )

    def test_create_ignores_a_posted_func(self):
        """A schedule can only ever run training, whatever func is posted."""
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("schedule-list"),
            {"func": "os.system", "schedule_type": Schedule.WEEKLY},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        schedule = Schedule.objects.get(pk=response.data["id"])
        self.assertEqual(schedule.func, "training.tasks.train_model")

    def test_update_cannot_change_func(self):
        """Editing a training schedule cannot point it at another function."""
        schedule = Schedule.objects.create(
            func="training.tasks.train_model", schedule_type=Schedule.DAILY
        )
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.put(
            reverse("schedule-detail", args=[schedule.pk]),
            {"func": "os.system", "schedule_type": Schedule.DAILY},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        schedule.refresh_from_db()
        self.assertEqual(schedule.func, "training.tasks.train_model")

    # The scheduler closes stale connections first, which would close the
    # test's own connection and leave its query to fail silently.
    @patch("django_q.scheduler.close_old_django_connections")
    @patch("django_q.scheduler.async_task")
    def test_scheduled_run_trains_on_the_requested_source(
        self, mock_async, _mock_close
    ):
        """A schedule posted as the card sends it queues training on its source."""
        from django_q.scheduler import scheduler

        # migrate registers the app's own recurring jobs (cases/schedules.py),
        # some due at once; only the training schedule is under test here.
        Schedule.objects.all().delete()

        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("schedule-list"),
            {
                "func": "training.tasks.train_model",
                "kwargs": {"source": "redactions"},
                "schedule_type": Schedule.WEEKLY,
                "repeats": -1,
                "next_run": (
                    timezone.now() - timedelta(minutes=1)
                ).isoformat(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        scheduler(broker=MagicMock())

        mock_async.assert_called_once()
        func, *_ = mock_async.call_args.args
        self.assertEqual(func, "training.tasks.train_model")
        self.assertEqual(mock_async.call_args.kwargs["source"], "redactions")


class RunManualTrainingViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        """Unauthenticated users get 401."""
        url = reverse("training-run-now")
        self.assertEqual(
            self.client.post(url).status_code, status.HTTP_401_UNAUTHORIZED
        )

    def test_regular_user_cannot_trigger_training(self):
        """Any authenticated user can trigger manual training."""
        TrainingDocument.objects.create(
            name="doc1",
            original_file=self.docx_file,
            created_by=self.regular_user,
        )
        self.client.force_authenticate(user=self.regular_user)
        url = reverse("training-run-now")
        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @patch("django_q.tasks.async_task")
    def test_run_manual_training_triggers_task(self, mock_async_task):
        """POST to run-now triggers the async_task."""
        TrainingDocument.objects.create(
            name="doc1",
            original_file=self.docx_file,
            created_by=self.admin_user,
        )
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-run-now")
        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data["status"], "training started")
        self.assertEqual(response.data["documents"], 1)
        mock_async_task.assert_called_once_with(
            "training.tasks.train_model",
            source="training_docs",
            user=self.admin_user,
            timeout=7200,
        )

    def test_run_manual_training_no_docs(self):
        """POST to run-now returns 400 if no unprocessed docs exist."""
        TrainingDocument.objects.all().delete()
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-run-now")
        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["detail"], "No unprocessed training documents found."
        )


class TrainingRunViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        """Unauthenticated users get 401."""
        url = reverse("training-run-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED
        )

    def test_regular_user_access_fails(self):
        """Non-admin users get 403."""
        self.client.force_authenticate(user=self.regular_user)
        url = reverse("training-run-list")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_403_FORBIDDEN
        )

    def test_list_training_runs_as_admin(self):
        """Admin can list all training runs."""
        self.client.force_authenticate(user=self.admin_user)
        url = reverse("training-run-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class TrainingStatusViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        url = reverse("training-status")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED
        )

    def test_regular_user_access_fails(self):
        self.client.force_authenticate(user=self.regular_user)
        url = reverse("training-status")
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_403_FORBIDDEN
        )

    @patch("django_q.models.OrmQ")
    def test_returns_not_running_when_no_tasks(self, mock_ormq):
        mock_ormq.objects.all.return_value = []
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(reverse("training-status"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["is_running"])

    @patch("django_q.models.OrmQ")
    def test_returns_running_when_task_in_progress(self, mock_ormq):
        mock_entry = MagicMock()
        mock_entry.func.return_value = "training.tasks.train_model"
        mock_ormq.objects.all.return_value = [mock_entry]
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(reverse("training-status"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_running"])

    def test_a_run_is_reported_from_its_heartbeat_not_the_queue(self):
        """
        The queue empties when django-q reaps a task at its timeout, while
        the process carries on training — which is exactly when the reviewer
        most needs the banner and the Stop button.
        """
        control = TrainingControl.get()
        control.started_at = timezone.now()
        control.heartbeat_at = timezone.now()
        control.pid = 321
        control.save()
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertTrue(response.data["is_running"])
        self.assertFalse(response.data["is_stale"])

    def test_an_abandoned_run_is_reported_as_stale_not_running(self):
        control = TrainingControl.get()
        control.started_at = timezone.now() - timedelta(hours=3)
        control.heartbeat_at = timezone.now() - timedelta(hours=3)
        control.pid = 321
        control.save()
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertFalse(response.data["is_running"])
        self.assertTrue(response.data["is_stale"])

    def test_a_dead_runs_leftover_task_doesnt_count_as_running(self):
        """Otherwise the banner says training is in progress until someone
        presses Stop, long after the run died."""
        started = timezone.now() - timedelta(hours=1)
        control = TrainingControl.get()
        control.started_at = started
        control.heartbeat_at = timezone.now() - timedelta(minutes=40)
        control.pid = 321
        control.save()
        _queue_training_run(_picked_up_at(started - timedelta(seconds=1)))
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertFalse(response.data["is_running"])
        self.assertTrue(response.data["is_stale"])

    def test_a_run_waiting_for_a_free_worker_counts_as_running(self):
        """Taken from the queue but not started: every worker is busy."""
        _queue_training_run(_picked_up_at(timezone.now()))
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertTrue(response.data["is_running"])

    def test_reports_a_pending_stop_request(self):
        control = TrainingControl.get()
        control.cancel_requested = True
        control.save()
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertTrue(response.data["stop_requested"])

    def test_latest_run_is_null_when_there_are_no_runs(self):
        TrainingRun.objects.all().delete()
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertIsNone(response.data["latest_run"])

    def test_reports_how_the_latest_run_ended(self):
        TrainingRun.objects.all().delete()
        with freeze_time(timezone.now() - timedelta(days=1)):
            TrainingRun.objects.create(
                source="redactions", status=TrainingRun.Status.SUCCEEDED
            )
        latest = TrainingRun.objects.create(
            source="redactions",
            status=TrainingRun.Status.FAILED,
            error="Ran out of memory.",
        )
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(reverse("training-status"))

        self.assertEqual(
            response.json()["latest_run"],
            {
                "id": str(latest.id),
                "status": "failed",
                "error": "Ran out of memory.",
            },
        )


class TrainingWindowViewTests(BaseTrainingAPITestCase):
    """The case page's banner reads this, so every signed-in user can."""

    def _run(self, heartbeat_at):
        control = TrainingControl.get()
        control.started_at = heartbeat_at
        control.heartbeat_at = heartbeat_at
        control.pid = 321
        control.save()

    def test_anonymous_users_are_refused(self):
        response = self.client.get(reverse("training-window"))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_a_regular_user_can_read_it(self):
        self.client.force_authenticate(user=self.regular_user)

        response = self.client.get(reverse("training-window"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"is_open": False})

    def test_open_while_a_run_is_live(self):
        self._run(timezone.now())
        self.client.force_authenticate(user=self.regular_user)

        response = self.client.get(reverse("training-window"))

        self.assertTrue(response.data["is_open"])

    def test_closed_when_the_run_has_died(self):
        """A stale run no longer holds documents, so the banner mustn't
        say they're waiting for it."""
        self._run(timezone.now() - timedelta(hours=3))
        self.client.force_authenticate(user=self.regular_user)

        response = self.client.get(reverse("training-window"))

        self.assertFalse(response.data["is_open"])


class StopTrainingViewTests(BaseTrainingAPITestCase):
    def test_unauthenticated_access_fails(self):
        self.assertEqual(
            self.client.post(reverse("training-stop")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_regular_user_access_fails(self):
        self.client.force_authenticate(user=self.regular_user)
        self.assertEqual(
            self.client.post(reverse("training-stop")).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_raises_the_stop_flag_for_a_run_already_in_progress(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(reverse("training-stop"))

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertTrue(TrainingControl.get().cancel_requested)

    def test_the_request_is_logged_when_it_is_made(self):
        """
        The worker only speaks when its loop next checks the flag, so the
        console would otherwise be silent at the moment of the request.
        """
        self.client.force_authenticate(user=self.admin_user)

        with self.assertLogs("training.views", level="INFO") as logs:
            self.client.post(reverse("training-stop"))

        self.assertTrue(
            any("Training stop requested by admin" in m for m in logs.output),
            logs.output,
        )

    def test_removes_a_queued_run_so_no_worker_picks_it_up(self):
        """
        A run still on the broker has no process to signal, so the queue entry
        itself has to go — otherwise stopping it just delays it.
        """
        from django_q.models import OrmQ
        from django_q.signing import SignedPackage

        OrmQ.objects.create(
            key="t1",
            payload=SignedPackage.dumps(
                {"id": "1", "func": "training.tasks.train_model"}
            ),
        )
        OrmQ.objects.create(
            key="t2",
            payload=SignedPackage.dumps(
                {
                    "id": "2",
                    "func": "cases.tasks.process_document_and_create_redactions",
                }
            ),
        )
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(reverse("training-stop"))

        self.assertEqual(response.data["dequeued"], 1)
        # The unrelated task is left alone.
        remaining = [q.func() for q in OrmQ.objects.all()]
        self.assertEqual(
            remaining, ["cases.tasks.process_document_and_create_redactions"]
        )


class LLMPromptSettingsViewTests(BaseTrainingAPITestCase):
    def test_get_returns_prompt_and_default(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(reverse("llm-prompt-settings"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("system_prompt", response.data)
        self.assertIn("default_system_prompt", response.data)

    def test_patch_updates_system_prompt(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.patch(
            reverse("llm-prompt-settings"),
            {"system_prompt": "custom prompt"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["system_prompt"], "custom prompt")

    def test_non_admin_gets_403(self):
        self.client.force_authenticate(user=self.regular_user)
        self.assertEqual(
            self.client.get(reverse("llm-prompt-settings")).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(
                reverse("llm-prompt-settings"),
                {"system_prompt": "x"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_default_system_prompt_is_read_only(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.patch(
            reverse("llm-prompt-settings"),
            {"default_system_prompt": "hacked"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotEqual(response.data["default_system_prompt"], "hacked")


class CustomRecognizerViewTests(BaseTrainingAPITestCase):
    def _create_payload(self, **overrides):
        data = {
            "name": "Test Recognizer",
            "description": "A test recognizer",
            "entity_type": "THIRD_PARTY",
            "patterns": [
                {"name": "test_pat", "regex": r"\d{4}", "score": 0.8}
            ],
            "deny_list": [],
        }
        data.update(overrides)
        return data

    def test_unauthenticated_access_denied(self):
        response = self.client.get(reverse("custom-recognizer-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_returns_all_recognizers(self):
        from training.models import CustomPattern, CustomRecognizer

        rec = CustomRecognizer.objects.create(
            name="Rec A", entity_type="THIRD_PARTY"
        )
        CustomPattern.objects.create(recognizer=rec, regex=r"\d+", score=0.9)
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(reverse("custom-recognizer-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_create_recognizer(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("custom-recognizer-list"),
            self._create_payload(),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], "Test Recognizer")
        self.assertEqual(len(response.data["patterns"]), 1)

    def test_create_with_invalid_regex_returns_400(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("custom-recognizer-list"),
            self._create_payload(
                patterns=[{"name": "bad", "regex": "[invalid", "score": 0.9}]
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_retrieve_recognizer(self):
        from training.models import CustomPattern, CustomRecognizer

        rec = CustomRecognizer.objects.create(
            name="Retrieve Me", entity_type="OPERATIONAL"
        )
        CustomPattern.objects.create(recognizer=rec, regex=r"\w+", score=0.7)
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(
            reverse("custom-recognizer-detail", kwargs={"pk": rec.pk})
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "Retrieve Me")

    def test_update_recognizer(self):
        from training.models import CustomPattern, CustomRecognizer

        rec = CustomRecognizer.objects.create(
            name="Update Me", entity_type="THIRD_PARTY"
        )
        CustomPattern.objects.create(recognizer=rec, regex=r"\d+", score=0.8)
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.patch(
            reverse("custom-recognizer-detail", kwargs={"pk": rec.pk}),
            {"is_active": False},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rec.refresh_from_db()
        self.assertFalse(rec.is_active)

    def test_delete_recognizer(self):
        from training.models import CustomPattern, CustomRecognizer

        rec = CustomRecognizer.objects.create(
            name="Delete Me", entity_type="THIRD_PARTY"
        )
        CustomPattern.objects.create(recognizer=rec, regex=r"\d+", score=0.8)
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.delete(
            reverse("custom-recognizer-detail", kwargs={"pk": rec.pk})
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(CustomRecognizer.objects.filter(pk=rec.pk).exists())

    def test_non_admin_gets_403(self):
        from training.models import CustomRecognizer

        rec = CustomRecognizer.objects.create(
            name="Keep Me", entity_type="THIRD_PARTY"
        )
        list_url = reverse("custom-recognizer-list")
        detail_url = reverse("custom-recognizer-detail", kwargs={"pk": rec.pk})
        self.client.force_authenticate(user=self.regular_user)
        responses = {
            "list": self.client.get(list_url),
            "create": self.client.post(
                list_url, self._create_payload(), format="json"
            ),
            "retrieve": self.client.get(detail_url),
            "update": self.client.patch(
                detail_url, {"is_active": False}, format="json"
            ),
            "delete": self.client.delete(detail_url),
        }
        for action, response in responses.items():
            with self.subTest(action=action):
                self.assertEqual(
                    response.status_code, status.HTTP_403_FORBIDDEN
                )
        rec.refresh_from_db()
        self.assertTrue(rec.is_active)
        self.assertEqual(CustomRecognizer.objects.count(), 1)


class ValidateRegexViewTests(BaseTrainingAPITestCase):
    @patch("training.views.multiprocessing.Queue")
    @patch("training.views.multiprocessing.Process")
    def test_valid_pattern_with_matches(
        self, mock_process_cls, mock_queue_cls
    ):
        expected_matches = [
            {"start": 5, "end": 9, "text": "1234"},
            {"start": 13, "end": 17, "text": "5678"},
        ]
        mock_q = MagicMock()
        mock_q.empty.return_value = False
        mock_q.get.return_value = expected_matches
        mock_queue_cls.return_value = mock_q

        mock_proc = MagicMock()
        mock_proc.is_alive.return_value = False
        mock_process_cls.return_value = mock_proc

        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("validate-regex"),
            {"pattern": r"\d{4}", "sample_text": "Call 1234 or 5678"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["valid"])
        self.assertEqual(len(response.data["matches"]), 2)
        self.assertEqual(response.data["matches"][0]["text"], "1234")

    def test_valid_pattern_no_matches(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("validate-regex"),
            {"pattern": r"\d{4}", "sample_text": "no digits here"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["valid"])
        self.assertEqual(response.data["matches"], [])

    def test_invalid_pattern_returns_400(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("validate-regex"),
            {"pattern": "[invalid", "sample_text": "test"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data["valid"])
        self.assertIn("error", response.data)

    def test_missing_pattern_returns_400(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            reverse("validate-regex"),
            {"sample_text": "test"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_access_denied(self):
        response = self.client.post(
            reverse("validate-regex"),
            {"pattern": r"\d+", "sample_text": "123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_non_admin_gets_403(self):
        self.client.force_authenticate(user=self.regular_user)
        response = self.client.post(
            reverse("validate-regex"),
            {"pattern": r"\d+", "sample_text": "123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class TrainingStatusWaitingCountTests(BaseTrainingAPITestCase):
    """Before a run begins it waits for documents a worker is processing,
    and the Training page says how many."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(user=self.admin_user)
        case = Case.objects.create(
            case_reference="202614", data_subject_name="Count Test"
        )
        with patch("cases.models.async_task", return_value="task-id"):
            started, self.queued = (
                Document.objects.create(
                    case=case,
                    original_file=SimpleUploadedFile(f"{n}.txt", b"text"),
                )
                for n in ("started", "queued")
            )
        Document.objects.filter(pk=started.pk).update(
            processing_started_at=timezone.now()
        )

    def test_a_live_run_reports_the_documents_still_processing(self):
        control = TrainingControl.get()
        control.started_at = control.heartbeat_at = timezone.now()
        control.save()

        response = self.client.get(reverse("training-status"))

        # The queued one has no start time, so isn't waited for.
        self.assertEqual(response.data["waiting_for_documents"], 1)

    def test_no_run_reports_nothing_to_wait_for(self):
        response = self.client.get(reverse("training-status"))

        self.assertEqual(response.data["waiting_for_documents"], 0)
