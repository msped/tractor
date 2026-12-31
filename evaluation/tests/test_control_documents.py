import io
import json
import zipfile

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from docx import Document as DocxDocument
from docx.enum.text import WD_COLOR_INDEX
from rest_framework import status
from rest_framework.test import (
    APIRequestFactory,
    APITestCase,
    force_authenticate,
)

from backend.views import MediaServeView
from evaluation.models import ControlDocument
from training.tests.base import NetworkBlockerMixin

User = get_user_model()

LIST_URL = reverse("control-document-list")


def highlighted_docx(*runs, table_cell=None):
    """The bytes of a Word file whose one paragraph is *runs* of (text, colour)."""
    doc = DocxDocument()
    paragraph = doc.add_paragraph()
    for text, colour in runs:
        run = paragraph.add_run(text)
        if colour is not None:
            run.font.highlight_color = colour
    if table_cell is not None:
        text, colour = table_cell
        cell = doc.add_table(rows=1, cols=1).cell(0, 0)
        run = cell.paragraphs[0].add_run(text)
        run.font.highlight_color = colour
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


SAMPLE = highlighted_docx(
    ("Officer 4417 ", WD_COLOR_INDEX.TURQUOISE),
    ("spoke to ", None),
    ("Kyle Bexley", WD_COLOR_INDEX.BRIGHT_GREEN),
    (" about ", None),
    ("log MP-88", WD_COLOR_INDEX.TURQUOISE),
    ("  ", None),
    ("  ", WD_COLOR_INDEX.TURQUOISE),
    table_cell=("Beat 14", WD_COLOR_INDEX.TURQUOISE),
)


class ControlDocumentTestCase(NetworkBlockerMixin, APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            "admin", password="password", is_staff=True
        )
        self.reviewer = User.objects.create_user(
            "reviewer", password="password"
        )
        self.client.force_authenticate(self.admin)

    def upload(self, content=SAMPLE, name="log.docx"):
        return self.client.post(
            LIST_URL,
            {"name": name, "original_file": SimpleUploadedFile(name, content)},
            format="multipart",
        )


class ManageControlDocumentTests(ControlDocumentTestCase):
    def test_upload_reads_the_text_and_highlights(self):
        response = self.upload()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        document = ControlDocument.objects.get()
        self.assertEqual(document.created_by, self.admin)
        self.assertEqual(
            [
                (document.extracted_text[start:end].strip(), label)
                for start, end, label in document.highlights
            ],
            [
                ("Officer 4417", "OPERATIONAL"),
                ("Kyle Bexley", "THIRD_PARTY"),
                ("log MP-88", "OPERATIONAL"),
                ("Beat 14", "OPERATIONAL"),
            ],
        )
        with document.original_file.open("rb") as stored:
            self.assertEqual(stored.read(), SAMPLE)

    def test_list_shows_the_highlight_counts_and_no_text(self):
        self.upload()
        self.upload(highlighted_docx(("Nothing here", None)), "plain.docx")

        rows = {row["name"]: row for row in self.client.get(LIST_URL).data}

        self.assertEqual(rows["log.docx"]["operational_highlights"], 3)
        self.assertEqual(rows["log.docx"]["third_party_highlights"], 1)
        self.assertEqual(rows["plain.docx"]["operational_highlights"], 0)
        self.assertEqual(rows["plain.docx"]["third_party_highlights"], 0)
        self.assertEqual(rows["log.docx"]["created_by_username"], "admin")
        self.assertNotIn("Bexley", json.dumps(rows, default=str))

    def test_delete_removes_the_document_and_its_file(self):
        self.upload()
        document = ControlDocument.objects.get()
        path = document.original_file.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(
                reverse("control-document-detail", args=[document.pk])
            )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(ControlDocument.objects.exists())
        self.assertFalse(default_storage.exists(path))

    def test_the_set_survives_its_uploaders_account(self):
        self.upload()
        self.admin.delete()
        other = User.objects.create_user("other", is_staff=True)
        self.client.force_authenticate(other)

        (row,) = self.client.get(LIST_URL).data

        self.assertIsNone(row["created_by_username"])


class DataSubjectTests(ControlDocumentTestCase):
    def setUp(self):
        super().setUp()
        self.upload()
        self.document = ControlDocument.objects.get()
        self.url = reverse("control-document-detail", args=[self.document.pk])

    def test_it_can_be_set_changed_and_cleared(self):
        (row,) = self.client.get(LIST_URL).data
        self.assertEqual(row["data_subject_name"], "")
        self.assertIsNone(row["data_subject_dob"])

        for name, dob in (
            ("Nadia Farrow", "1979-05-22"),
            ("Callum Reeve", None),
            ("", None),
        ):
            with self.subTest(name=name):
                sent = {"data_subject_name": name, "data_subject_dob": dob}
                response = self.client.patch(self.url, sent, format="json")

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                (row,) = self.client.get(LIST_URL).data
                self.assertEqual(response.data, row)
                self.assertEqual({key: row[key] for key in sent}, sent)

    def test_nothing_else_can_be_changed(self):
        before = ControlDocument.objects.values().get()

        for data, format in (
            (
                {
                    "name": "new.docx",
                    "extracted_text": "new",
                    "highlights": [],
                    "text_hash": "new",
                },
                "json",
            ),
            (
                {"original_file": SimpleUploadedFile("new.docx", SAMPLE)},
                "multipart",
            ),
        ):
            self.client.patch(self.url, data, format=format)

            self.assertEqual(ControlDocument.objects.values().get(), before)

        self.assertEqual(
            self.client.put(self.url, {"name": "new.docx"}).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def test_changing_it_leaves_the_models_scores_up_to_date(self):
        before = ControlDocument.current_fingerprints()

        self.client.patch(self.url, {"data_subject_name": "Nadia Farrow"})

        after = ControlDocument.current_fingerprints()
        self.assertEqual(after.control_set, before.control_set)
        # Only the whole process uses it.
        self.assertNotEqual(after.whole_process, before.whole_process)


class RefusedUploadTests(ControlDocumentTestCase):
    def test_a_file_that_is_not_a_readable_word_file_is_refused(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("notes.txt", "not a Word file")
        cases = {
            "another file type": (
                b"plain text",
                "notes.txt",
                "Only .docx files are supported.",
            ),
            "text renamed to .docx": (
                b"plain text",
                "notes.docx",
                "File content does not match a valid .docx file.",
            ),
            "a zip archive renamed to .docx": (
                archive.getvalue(),
                "notes.docx",
                "The file couldn't be read as a Word file.",
            ),
            "a Word file with no text": (
                highlighted_docx(),
                "empty.docx",
                "The file has no text in it.",
            ),
        }
        for description, (content, name, reason) in cases.items():
            with self.subTest(description):
                response = self.upload(content, name)

                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )
                self.assertEqual(response.data["detail"], reason)
        self.assertFalse(ControlDocument.objects.exists())

    def test_a_missing_file_is_refused(self):
        response = self.client.post(
            LIST_URL, {"name": "x"}, format="multipart"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class ControlDocumentAccessTests(ControlDocumentTestCase):
    def setUp(self):
        super().setUp()
        self.upload()
        self.document = ControlDocument.objects.get()
        self.detail_url = reverse(
            "control-document-detail", args=[self.document.pk]
        )

    def download(self, user):
        path = self.document.original_file.name
        request = APIRequestFactory().get(f"/media/{path}")
        force_authenticate(request, user=user)
        return MediaServeView.as_view()(request, path=path)

    def downloads(self):
        return LogEntry.objects.get_for_object(self.document).filter(
            action=LogEntry.Action.ACCESS
        )

    def test_every_endpoint_is_refused_to_everyone_else(self):
        for user, expected in (
            (self.reviewer, status.HTTP_403_FORBIDDEN),
            (None, status.HTTP_401_UNAUTHORIZED),
        ):
            self.client.force_authenticate(user)
            for description, response in {
                "list": self.client.get(LIST_URL),
                "upload": self.upload(),
                "retrieve": self.client.get(self.detail_url),
                "update": self.client.patch(
                    self.detail_url, {"data_subject_name": "Someone"}
                ),
                "delete": self.client.delete(self.detail_url),
            }.items():
                with self.subTest(description, user=user):
                    self.assertEqual(response.status_code, expected)
        self.assertEqual(ControlDocument.objects.get().data_subject_name, "")

    def test_an_administrators_download_is_logged(self):
        response = self.download(self.admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(b"".join(response.streaming_content), SAMPLE)
        entry = self.downloads().get()
        self.assertEqual(entry.actor, self.admin)
        self.assertEqual(entry.additional_data["event"], "download")

    def test_a_download_is_refused_to_anyone_else(self):
        response = self.download(self.reviewer)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(self.downloads().exists())

    def test_the_audit_log_never_holds_what_is_in_the_document(self):
        pk = str(self.document.pk)
        self.client.patch(
            self.detail_url,
            {
                "data_subject_name": "Nadia Farrow",
                "data_subject_dob": "1979-05-22",
            },
        )
        self.client.delete(self.detail_url)

        entries = LogEntry.objects.filter(object_pk=pk)

        self.assertEqual(
            set(entries.values_list("action", flat=True)),
            {LogEntry.Action.CREATE, LogEntry.Action.DELETE},
        )
        for entry in entries:
            recorded = json.dumps([entry.changes, entry.serialized_data])
            self.assertIn("log.docx", recorded)
            for private in (
                "Bexley",
                "4417",
                "OPERATIONAL",
                "Farrow",
                "1979",
            ):
                self.assertNotIn(private, recorded)
