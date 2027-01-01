from datetime import date

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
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


class AuditlogAddressTests(NetworkBlockerMixin, APITestCase):
    """
    The address and port come from headers a client can set. One that can't be
    stored must not stop the request, or the entry, being recorded.
    """

    def _failed_sign_in(self, **headers):
        cache.clear()  # sign-ins are limited by address
        response = self.client.post(
            reverse("rest_login"),
            {"username": "nobody", "password": "wrong"},
            headers=headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        return LogEntry.objects.get(
            additional_data__event="login_failed", object_repr="nobody"
        )

    def test_the_address_is_recorded(self):
        for header, recorded in (
            ("203.0.113.5, 10.0.0.1", "203.0.113.5"),
            ("203.0.113.5:4711", "203.0.113.5"),
            ("[2001:db8::1]:4711", "2001:db8::1"),
            ("fe80::1%eth0", "fe80::1"),
        ):
            with self.subTest(header), transaction.atomic():
                entry = self._failed_sign_in(x_forwarded_for=header)
                self.assertEqual(entry.remote_addr, recorded)
                entry.delete()

    def test_an_address_that_is_not_one_is_left_out(self):
        for header in ("not-an-address", "10.0.999.1", ", 10.0.0.1"):
            with self.subTest(header), transaction.atomic():
                entry = self._failed_sign_in(x_forwarded_for=header)
                self.assertIsNone(entry.remote_addr)
                entry.delete()

    def test_a_port_that_is_not_one_is_left_out(self):
        for header, recorded in (
            ("443", 443),
            ("-1", None),
            ("99999999999", None),
        ):
            with self.subTest(header), transaction.atomic():
                entry = self._failed_sign_in(x_forwarded_port=header)
                self.assertEqual(entry.remote_port, recorded)
                entry.delete()
