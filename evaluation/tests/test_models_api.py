import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework import status

from cases.models import Case, Document
from detection.models import Model
from detection.tests.test_views import BaseDetectionAPITestCase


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

    @patch("detection.loader.load_spancat_model")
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
