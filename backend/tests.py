import tempfile
from pathlib import Path

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate

from cases.models import Case, Document, Export
from training.models import TrainingDocument

from .exception_handler import api_exception_handler
from .views import MediaServeView

User = get_user_model()


class TestMediaFolderTests(SimpleTestCase):
    def test_uploads_go_to_a_temporary_folder(self):
        media = Path(default_storage.location).resolve()

        self.assertTrue(
            media.is_relative_to(Path(tempfile.gettempdir()).resolve())
        )


class MediaServeViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="mediauser", password="password"
        )

    def setUp(self):
        self.factory = APIRequestFactory()
        self.file_path = default_storage.save(
            "exports/test-case/package.zip", ContentFile(b"zip-bytes")
        )

    def _get(self, path, user=None):
        request = self.factory.get(f"/media/{path}")
        if user:
            force_authenticate(request, user=user)
        return MediaServeView.as_view()(request, path=path)

    def test_unauthenticated_request_is_rejected(self):
        response = self._get(self.file_path)
        self.assertEqual(response.status_code, 401)

    def test_authenticated_request_returns_file(self):
        response = self._get(self.file_path, user=self.user)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"zip-bytes")
        self.assertIn("package.zip", response.headers["Content-Disposition"])

    def test_missing_file_returns_404(self):
        response = self._get("exports/nope/missing.zip", user=self.user)
        self.assertEqual(response.status_code, 404)

    def test_path_traversal_returns_404(self):
        response = self._get("../../etc/passwd", user=self.user)
        self.assertEqual(response.status_code, 404)

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "django.core.files.storage.InMemoryStorage"
            },
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
            },
        }
    )
    def test_file_in_non_local_storage_is_streamed(self):
        # S3 and Azure reach the browser the same way: through this view,
        # read from the storage, never by a direct link to it.
        path = default_storage.save(
            "exports/cloud/package.zip", ContentFile(b"cloud")
        )

        response = self._get(path, user=self.user)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"cloud")

    def test_directory_path_returns_404(self):
        # A directory (or empty) path must 404, not 500 on IsADirectoryError.
        for path in ("exports/test-case", "exports/test-case/", ""):
            response = self._get(path, user=self.user)
            self.assertEqual(response.status_code, 404)


class MediaDownloadAuditTests(TestCase):
    """Downloading an original document or a disclosure package is audited."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="downloader", password="password"
        )
        self.case = Case.objects.create(
            case_reference="300001", data_subject_name="Jane Doe"
        )

    def _download(self, path):
        request = APIRequestFactory().get(f"/media/{path}")
        force_authenticate(request, user=self.user)
        return MediaServeView.as_view()(request, path=path)

    def _downloads(self, obj):
        return LogEntry.objects.get_for_object(obj).filter(
            action=LogEntry.Action.ACCESS
        )

    def test_original_document_download_is_audited(self):
        document = Document.objects.create(
            case=self.case,
            original_file=ContentFile(b"original", name="statement.txt"),
        )

        self._download(document.original_file.name)

        entry = self._downloads(document).get()
        self.assertEqual(entry.actor, self.user)
        self.assertEqual(entry.additional_data["event"], "download")

    def test_disclosure_package_download_is_audited(self):
        export = Export.objects.create(
            case=self.case,
            export_file=ContentFile(b"zip", name="disclosure.zip"),
            sequence=1,
        )

        self._download(export.export_file.name)

        self.assertEqual(self._downloads(export).count(), 1)

    def test_a_training_document_is_for_administrators_only(self):
        document = TrainingDocument.objects.create(
            name="highlighted.docx",
            original_file=ContentFile(b"docx", name="highlighted.docx"),
            created_by=self.user,
        )

        refused = self._download(document.original_file.name)

        self.assertEqual(refused.status_code, 403)
        self.assertFalse(self._downloads(document).exists())

        self.user.is_staff = True
        allowed = self._download(document.original_file.name)

        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(self._downloads(document).count(), 1)

    def test_a_file_no_record_owns_logs_nothing(self):
        path = default_storage.save("stray/file.txt", ContentFile(b"x"))
        before = LogEntry.objects.filter(action=LogEntry.Action.ACCESS)

        self._download(path)

        self.assertFalse(before.exists())

    def test_a_missing_file_logs_nothing(self):
        self._download("originals/missing.txt")

        self.assertFalse(
            LogEntry.objects.filter(action=LogEntry.Action.ACCESS).exists()
        )


class ApiExceptionHandlerTests(TestCase):
    """The handler guarantees a `detail` key so the frontend can always show a
    real reason instead of its generic fallback."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.context = {
            "view": MediaServeView(),
            "request": self.factory.get("/api/thing"),
        }

    def test_unhandled_exception_returns_500_with_reference(self):
        with self.assertLogs("backend.exception_handler", "ERROR") as logs:
            response = api_exception_handler(
                RuntimeError("boom"), self.context
            )

        self.assertEqual(response.status_code, 500)
        reference = response.data["reference"]
        self.assertEqual(len(reference), 8)
        # The reference ties the user-facing message to the logged traceback.
        self.assertIn(reference, response.data["detail"])
        self.assertIn(reference, logs.output[0])
        self.assertIn("RuntimeError: boom", logs.output[0])

    def test_handled_4xx_keeps_detail_and_logs_at_info(self):
        with self.assertLogs("backend.exception_handler", "INFO") as logs:
            response = api_exception_handler(
                NotFound("No such case."), self.context
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["detail"], "No such case.")
        self.assertIn("404", logs.output[0])

    def test_field_validation_error_gains_detail(self):
        with self.assertLogs("backend.exception_handler", "INFO"):
            response = api_exception_handler(
                ValidationError({"name": ["This field is required."]}),
                self.context,
            )

        self.assertEqual(response.status_code, 400)
        # Per-field data is preserved for forms; `detail` is added alongside.
        self.assertEqual(response.data["name"], ["This field is required."])
        self.assertEqual(response.data["detail"], "This field is required.")

    def test_non_dict_error_body_is_left_alone(self):
        with self.assertLogs("backend.exception_handler", "INFO"):
            response = api_exception_handler(
                ValidationError(["Bad request."]), self.context
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data, ["Bad request."])

    def test_handled_5xx_logs_with_traceback(self):
        with self.assertLogs("backend.exception_handler", "ERROR") as logs:
            response = api_exception_handler(
                APIException("Upstream is down."), self.context
            )

        self.assertEqual(response.status_code, 500)
        self.assertIn("Upstream is down.", logs.output[0])
