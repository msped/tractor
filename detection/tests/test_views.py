import shutil
import tempfile
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from cases.models import Case, Document
from training.models import TrainingRun
from training.tests.base import NetworkBlockerMixin

from ..models import Model

User = get_user_model()


class BaseDetectionAPITestCase(NetworkBlockerMixin, APITestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin_user = User.objects.create_superuser(
            "admin", "admin@example.com", "password"
        )
        self.regular_user = User.objects.create_user(
            "user", "user@example.com", "password"
        )
        self.model = Model.objects.create(
            name="test_model_v1", path="/path/to/model_v1"
        )
        TrainingRun.objects.create(model=self.model, source="redactions")


class ModelViewTests(BaseDetectionAPITestCase):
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

    @patch("detection.loader._load_spancat_model")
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


class LLMPromptSettingsViewTests(BaseDetectionAPITestCase):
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


class CustomRecognizerViewTests(BaseDetectionAPITestCase):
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
        from detection.models import CustomPattern, CustomRecognizer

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
        from detection.models import CustomPattern, CustomRecognizer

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
        from detection.models import CustomPattern, CustomRecognizer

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
        from detection.models import CustomPattern, CustomRecognizer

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
        from detection.models import CustomRecognizer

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


class ValidateRegexViewTests(BaseDetectionAPITestCase):
    @patch("detection.views.multiprocessing.Queue")
    @patch("detection.views.multiprocessing.Process")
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
