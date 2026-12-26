from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from training.tests.base import NetworkBlockerMixin

from ..models import Case, Document, Export
from ..reviews import complete_review, open_review
from ..services import delete_cases_past_retention_date

User = get_user_model()


class CaseDeletionTests(NetworkBlockerMixin, APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="u", password="p")
        self.admin = User.objects.create_superuser(username="a", password="p")
        self.client.force_authenticate(user=self.user)
        self.today = timezone.now().date()

    def _case(
        self,
        reference="250001",
        case_status=Case.Status.OPEN,
        disclosed=False,
        documents=0,
        days_left=365,
    ):
        case = Case.objects.create(
            case_reference=reference,
            data_subject_name="Test Subject",
            status=case_status,
            retention_review_date=self.today + timedelta(days=days_left),
        )
        for _ in range(documents):
            Document.objects.create(
                case=case, original_file=ContentFile(b"x", name="a.pdf")
            )
        if disclosed:
            Export.objects.create(
                case=case,
                export_file=ContentFile(b"x", name="a.zip"),
                sequence=1,
                label="Original disclosure",
            )
        return case

    def _url(self, case):
        return reverse("case-detail", kwargs={"case_id": case.id})

    def _bulk_delete(self, *cases):
        self.client.force_authenticate(user=self.admin)
        return self.client.post(
            reverse("bulk-case-delete"),
            {"ids": [str(case.id) for case in cases]},
            format="json",
        )

    def _assert_deletable(self, expected, reason=None, **details):
        """The case page and the delete itself agree, in every status."""
        for index, case_status in enumerate(Case.Status.values):
            with self.subTest(case_status):
                case = self._case(f"{index}", case_status, **details)

                shown = self.client.get(self._url(case)).data["delete_refusal"]
                response = self.client.delete(self._url(case))

                exists = Case.objects.filter(id=case.id).exists()
                self.assertEqual(exists, not expected)
                if expected:
                    self.assertIsNone(shown)
                    self.assertEqual(
                        response.status_code, status.HTTP_204_NO_CONTENT
                    )
                else:
                    self.assertEqual(
                        response.status_code, status.HTTP_409_CONFLICT
                    )
                    self.assertIn(reason, response.data["detail"])
                    self.assertEqual(shown, response.data["detail"])

    def test_disclosed_case_is_kept_until_its_retention_date(self):
        for documents in (0, 1):
            with self.subTest(documents=documents):
                self._assert_deletable(
                    False, "disclosed", disclosed=True, documents=documents
                )
                Case.objects.all().delete()

    def test_disclosed_case_can_be_deleted_from_its_retention_date(self):
        for days_left in (0, -1):
            for documents in (0, 1):
                with self.subTest(days_left=days_left, documents=documents):
                    self._assert_deletable(
                        True,
                        disclosed=True,
                        documents=documents,
                        days_left=days_left,
                    )

    def test_undisclosed_case_with_documents_cannot_be_deleted(self):
        self._assert_deletable(False, "still has documents", documents=1)

    def test_undisclosed_case_without_documents_can_be_deleted(self):
        self._assert_deletable(True)

    def test_refusal_gives_the_retention_date(self):
        case = self._case(disclosed=True)
        case.retention_review_date = case.retention_review_date.replace(
            year=2099, month=3, day=4
        )
        case.save()

        response = self.client.delete(self._url(case))

        self.assertIn("4 March 2099", response.data["detail"])

    def test_deleting_a_missing_case_returns_404(self):
        case = self._case()
        url = self._url(case)
        case.delete()

        self.assertEqual(
            self.client.delete(url).status_code, status.HTTP_404_NOT_FOUND
        )

    def test_bulk_delete_refuses_them_all_if_one_must_be_kept(self):
        due = self._case("DUE", disclosed=True, days_left=-1)
        kept = self._case("KEPT", disclosed=True, days_left=1)

        response = self._bulk_delete(due, kept)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("KEPT", response.data["detail"])
        self.assertNotIn("DUE", response.data["detail"])
        self.assertEqual(Case.objects.count(), 2)

    def test_bulk_delete_refuses_cases_never_disclosed(self):
        """Due or not, with documents or without."""
        due = self._case("DUE", disclosed=True, days_left=-1)
        for index, (documents, days_left) in enumerate(
            ((0, -1), (1, -1), (0, 1), (1, 1))
        ):
            with self.subTest(documents=documents, days_left=days_left):
                undisclosed = self._case(
                    f"UND{index}", documents=documents, days_left=days_left
                )

                response = self._bulk_delete(due, undisclosed)

                self.assertEqual(
                    response.status_code, status.HTTP_409_CONFLICT
                )
                self.assertIn("never disclosed", response.data["detail"])
                self.assertIn(f"UND{index}", response.data["detail"])
                self.assertNotIn("DUE", response.data["detail"])
                self.assertTrue(Case.objects.filter(id=due.id).exists())

    def test_bulk_delete_takes_disclosed_cases_that_are_due(self):
        response = self._bulk_delete(
            self._case("1", disclosed=True, documents=1, days_left=-1),
            self._case("2", disclosed=True, days_left=0),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["deleted"], 2)
        self.assertFalse(Case.objects.exists())

    def _move_date(self, case, days=-1, **others):
        """Try to move *case*'s retention date as the signed-in user, and
        return the response and whether it moved."""
        before = case.retention_review_date
        response = self.client.patch(
            self._url(case),
            {
                "retention_review_date": before + timedelta(days=days),
                **others,
            },
            format="json",
        )
        case.refresh_from_db()
        return response, case.retention_review_date != before

    def test_only_an_administrator_can_move_a_disclosed_cases_date(self):
        for index, case_status in enumerate(Case.Status.values):
            for days in (-1, 1):
                with self.subTest(case_status, days=days):
                    case = self._case(
                        f"{index}{days}", case_status, disclosed=True
                    )

                    self.client.force_authenticate(user=self.user)
                    response, moved = self._move_date(
                        case, days, data_subject_name="Changed"
                    )
                    self.assertEqual(
                        response.status_code, status.HTTP_403_FORBIDDEN
                    )
                    self.assertIn("administrator", response.data["detail"])
                    self.assertFalse(moved)
                    self.assertEqual(case.data_subject_name, "Test Subject")

                    self.client.force_authenticate(user=self.admin)
                    response, moved = self._move_date(case, days)
                    self.assertEqual(response.status_code, status.HTTP_200_OK)
                    self.assertTrue(moved)

    def test_anyone_can_move_the_date_of_a_case_never_disclosed(self):
        response, moved = self._move_date(self._case())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(moved)

    def test_date_is_held_while_the_first_export_is_generated(self):
        case = self._case()
        case.export_status = Case.ExportStatus.PROCESSING
        case.save()

        response, moved = self._move_date(case)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("being exported", response.data["detail"])
        self.assertFalse(moved)

        self.client.force_authenticate(user=self.admin)
        _, moved = self._move_date(case)
        self.assertTrue(moved)

    def _export(self, case):
        """Ask for *case*'s export, and return the response and whether one
        was started."""
        case.documents.update(status=Document.Status.COMPLETED)
        with patch("cases.models.async_task", return_value="id") as task:
            response = self.client.post(
                reverse("case-export", kwargs={"case_id": case.id})
            )
        case.refresh_from_db()
        started = case.export_status == Case.ExportStatus.PROCESSING
        self.assertEqual(task.called, started)
        return response, started

    def test_first_export_needs_a_retention_date_still_to_come(self):
        for days_left, allowed in ((-1, False), (0, False), (1, True)):
            with self.subTest(days_left=days_left):
                case = self._case(
                    f"{days_left}",
                    Case.Status.COMPLETED,
                    documents=1,
                    days_left=days_left,
                )

                response, started = self._export(case)

                self.assertEqual(started, allowed)
                self.assertEqual(
                    response.status_code,
                    status.HTTP_202_ACCEPTED
                    if allowed
                    else status.HTTP_400_BAD_REQUEST,
                )

    def test_export_refusal_gives_the_retention_date(self):
        case = self._case(documents=1)
        case.retention_review_date = date(2020, 3, 4)
        case.save()

        response, _ = self._export(case)

        self.assertIn("4 March 2020", response.data["detail"])

    def test_first_export_can_be_retried_once_the_date_is_corrected(self):
        """On a finalised case, as that is when exports are generated."""
        case = self._case(
            case_status=Case.Status.COMPLETED, documents=1, days_left=0
        )
        self.assertFalse(self._export(case)[1])

        _, moved = self._move_date(case, days=1)

        self.assertTrue(moved)
        self.assertTrue(self._export(case)[1])

    def test_disclosed_case_can_be_exported_again_after_its_date(self):
        for days_left in (-1, 0, 1):
            with self.subTest(days_left=days_left):
                case = self._case(
                    f"{days_left}",
                    Case.Status.COMPLETED,
                    disclosed=True,
                    documents=1,
                    days_left=days_left,
                )
                self.assertTrue(self._export(case)[1])

    def test_internal_review_re_exports_after_the_retention_date(self):
        for days_left in (-1, 0, 1):
            with self.subTest(days_left=days_left):
                case = self._case(
                    f"{days_left}",
                    Case.Status.COMPLETED,
                    disclosed=True,
                    documents=1,
                    days_left=days_left,
                )
                case.documents.update(status=Document.Status.COMPLETED)
                review = open_review(case, by=self.user)

                with patch("cases.models.async_task", return_value="id") as t:
                    complete_review(review, outcome="Amended", by=self.user)

                t.assert_called_once()

    def test_disclosed_case_can_be_edited_with_its_date_unchanged(self):
        """The case edit form sends every field."""
        case = self._case(disclosed=True)

        response, _ = self._move_date(
            case, days=0, data_subject_name="Changed"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(case.data_subject_name, "Changed")

    @override_settings(AUTO_CASE_DELETION_ENABLED=True)
    def test_automatic_deletion_ignores_the_rules_for_people(self):
        self._case("1", disclosed=True, documents=1, days_left=-1)
        self._case("2", documents=1, days_left=-1)
        self._case("KEPT", disclosed=True, days_left=1)

        delete_cases_past_retention_date()

        self.assertEqual(Case.objects.get().case_reference, "KEPT")
