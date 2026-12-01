from datetime import date

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from cases.models import Case
from training.tests.base import NetworkBlockerMixin

from ..models import APIKey

User = get_user_model()


class AuditlogActorTests(NetworkBlockerMixin, APITestCase):
    """
    API requests authenticate inside the DRF view, after every middleware has
    run. The audit log must still record who made the change.
    """

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="reviewer",
            password="password",
            email="reviewer@example.com",
        )
        self.case = Case.objects.create(
            case_reference="AUD001",
            data_subject_name="Test Subject",
            data_subject_dob=date(1990, 1, 1),
            created_by=self.user,
        )
        self.url = reverse("case-detail", args=[self.case.id])

    def _latest_case_entry(self):
        return (
            LogEntry.objects.get_for_object(self.case)
            .filter(action=LogEntry.Action.UPDATE)
            .latest("timestamp")
        )

    def test_jwt_request_records_the_user_as_actor(self):
        token = RefreshToken.for_user(self.user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        response = self.client.patch(
            self.url, {"case_reference": "AUD002"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        entry = self._latest_case_entry()
        self.assertEqual(entry.actor, self.user)
        self.assertEqual(entry.actor_email, "reviewer@example.com")

    def test_api_key_request_records_the_service_account_as_actor(self):
        service_user = User.objects.get(username="api_service")
        _, raw_key = APIKey.generate(
            description="Integration", created_by=self.user, user=service_user
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw_key}")

        response = self.client.patch(
            self.url, {"case_reference": "AUD003"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._latest_case_entry().actor, service_user)

    def test_change_outside_a_request_has_no_actor(self):
        self.case.case_reference = "AUD004"
        self.case.save()

        self.assertIsNone(self._latest_case_entry().actor)
