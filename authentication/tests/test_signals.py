from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from training.tests.base import NetworkBlockerMixin

User = get_user_model()


class SignInAuditTests(NetworkBlockerMixin, APITestCase):
    """Every sign-in, and every failed one, is in the audit log."""

    def setUp(self):
        cache.clear()  # the login throttle counts attempts in the cache
        self.client = APIClient()
        self.url = reverse("rest_login")
        self.user = User.objects.create_user(
            username="alice", password="correct-horse"
        )

    def tearDown(self):
        cache.clear()

    def _sign_ins(self):
        return LogEntry.objects.filter(action=LogEntry.Action.ACCESS)

    def test_a_sign_in_is_logged_against_the_user(self):
        response = self.client.post(
            self.url, {"username": "alice", "password": "correct-horse"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        entry = self._sign_ins().get()
        self.assertEqual(entry.object_pk, str(self.user.pk))
        self.assertEqual(entry.actor, self.user)
        self.assertEqual(entry.additional_data, {"event": "login"})

    def test_a_failed_sign_in_is_logged_against_the_account(self):
        self.client.post(self.url, {"username": "alice", "password": "wrong"})

        entry = self._sign_ins().get()
        self.assertEqual(entry.object_pk, str(self.user.pk))
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.additional_data, {"event": "login_failed"})

    def test_a_failed_sign_in_to_an_unknown_account_records_the_username(
        self,
    ):
        self.client.post(
            self.url, {"username": "mallory", "password": "guess"}
        )

        entry = self._sign_ins().get()
        self.assertEqual(entry.object_pk, "")
        self.assertEqual(entry.object_repr, "mallory")
        self.assertEqual(entry.additional_data, {"event": "login_failed"})

    def test_the_password_is_never_logged(self):
        self.client.post(
            self.url, {"username": "alice", "password": "wrong-secret"}
        )
        self.client.post(
            self.url, {"username": "alice", "password": "correct-horse"}
        )

        for entry in self._sign_ins():
            self.assertNotIn("wrong-secret", str(entry.__dict__))
            self.assertNotIn("correct-horse", str(entry.__dict__))
