from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from docx.enum.text import WD_COLOR_INDEX
from rest_framework import status

from cases.models import Case, Document, Redaction
from evaluation.models import ControlDocument
from training.models import (
    TrainingDocument,
    TrainingRun,
    TrainingRunCaseDoc,
)
from training.tasks import collect_training_data_detailed

from .test_control_documents import ControlDocumentTestCase, highlighted_docx

TEXT = "Officer 4417 closed log MP-88."
CONTROL = highlighted_docx(
    ("Officer 4417", WD_COLOR_INDEX.TURQUOISE), (" closed log MP-88.", None)
)
# The same words, in another case and with other spacing.
SAME_TEXT = highlighted_docx(
    ("OFFICER  4417 ", WD_COLOR_INDEX.TURQUOISE), (" Closed log mp-88. ", None)
)
OTHER = highlighted_docx(
    ("Officer 4418", WD_COLOR_INDEX.TURQUOISE), (" closed log MP-89.", None)
)


class OverlapTestCase(ControlDocumentTestCase):
    def upload_training(self, content, name="training.docx"):
        return self.client.post(
            reverse("training-document-list"),
            {"name": name, "original_file": SimpleUploadedFile(name, content)},
            format="multipart",
        )

    def stored_training_document(self, content, **fields):
        """A training document from before hashes: stored with none."""
        return TrainingDocument.objects.create(
            name="old.docx",
            original_file=SimpleUploadedFile("old.docx", content),
            created_by=self.admin,
            **fields,
        )

    def completed_case_document(self, text):
        case, _ = Case.objects.get_or_create(case_reference="C1")
        document = Document.objects.create(
            case=case,
            extracted_text=text,
            status=Document.Status.COMPLETED,
        )
        Redaction.objects.create(
            document=document,
            start_char=0,
            end_char=12,
            text=text[:12],
            is_accepted=True,
            decided_by=Redaction.DecidedBy.HUMAN,
            redaction_type=Redaction.RedactionType.OPERATIONAL_DATA,
        )
        return document

    def assertRefused(self, response, reason):
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(reason, response.data["detail"])


class RefusedControlDocumentTests(OverlapTestCase):
    def test_one_uploaded_for_training_is_refused(self):
        self.upload_training(CONTROL)

        for content in (CONTROL, SAME_TEXT):
            self.assertRefused(
                self.upload(content), "has been uploaded for training"
            )
        self.assertEqual(
            self.upload(OTHER).status_code, status.HTTP_201_CREATED
        )

    def test_training_documents_from_before_hashes_are_checked(self):
        for description, fields in {
            "never trained on, so its file is read": {},
            "trained on, so its text is stored": {"extracted_text": TEXT},
        }.items():
            with self.subTest(description):
                document = self.stored_training_document(CONTROL, **fields)

                self.assertRefused(
                    self.upload(SAME_TEXT), "has been uploaded for training"
                )
                document.delete()

    def test_an_unreadable_training_document_does_not_stop_uploads(self):
        self.stored_training_document(b"not a Word file")

        self.assertEqual(
            self.upload(CONTROL).status_code, status.HTTP_201_CREATED
        )

    def test_a_case_document_counts_once_a_run_has_learned_from_it(self):
        document = self.completed_case_document(TEXT.upper())
        run = TrainingRun.objects.create(
            source="redactions", status=TrainingRun.Status.SKIPPED
        )
        TrainingRunCaseDoc.objects.create(training_run=run, document=document)
        learned = {
            TrainingRun.Status.SUCCEEDED,
            TrainingRun.Status.RUNNING,
        }
        for run_status in TrainingRun.Status:
            with self.subTest(run_status):
                TrainingRun.objects.update(status=run_status)

                response = self.upload(CONTROL)

                if run_status in learned:
                    self.assertRefused(
                        response, "that a training run has used"
                    )
                else:
                    self.assertEqual(
                        response.status_code, status.HTTP_201_CREATED
                    )
                ControlDocument.objects.all().delete()

    def test_a_second_copy_is_refused(self):
        self.upload(CONTROL)

        self.assertRefused(
            self.upload(SAME_TEXT), "already in the control set"
        )
        self.assertEqual(ControlDocument.objects.count(), 1)


class RefusedTrainingDocumentTests(OverlapTestCase):
    def setUp(self):
        super().setUp()
        self.upload(CONTROL)

    def test_one_in_the_control_set_is_refused(self):
        self.assertRefused(
            self.upload_training(SAME_TEXT), "is in the control set"
        )
        self.assertEqual(
            self.upload_training(OTHER).status_code, status.HTTP_201_CREATED
        )

    def test_a_file_cannot_be_swapped_for_a_control_document(self):
        self.upload_training(OTHER)
        document = TrainingDocument.objects.get()
        url = reverse("training-document-detail", args=[document.pk])

        response = self.client.patch(
            url,
            {"original_file": SimpleUploadedFile("new.docx", SAME_TEXT)},
            format="multipart",
        )

        self.assertRefused(response, "is in the control set")
        renamed = self.client.patch(url, {"name": "renamed.docx"})
        self.assertEqual(renamed.status_code, status.HTTP_200_OK)
        with TrainingDocument.objects.get().original_file.open("rb") as kept:
            self.assertEqual(kept.read(), OTHER)

    def test_a_control_document_from_before_hashes_is_checked(self):
        ControlDocument.objects.update(text_hash="")

        self.assertRefused(
            self.upload_training(SAME_TEXT), "is in the control set"
        )


class TrainingSkipsControlDocumentsTests(OverlapTestCase):
    """The check that counts, however a matching document got in."""

    def setUp(self):
        super().setUp()
        self.upload(CONTROL, "secret-name.docx")
        self.stored_training_document(SAME_TEXT)
        self.kept_training = self.stored_training_document(OTHER)
        self.completed_case_document(TEXT.upper())
        self.kept_case = self.completed_case_document("Officer 9 attended.")

    def test_matching_documents_are_left_out_of_both_sources(self):
        for source, training, case in (
            ("training_docs", [self.kept_training], []),
            ("redactions", [], [self.kept_case]),
            ("both", [self.kept_training], [self.kept_case]),
        ):
            with self.subTest(source):
                examples, training_docs, case_docs = (
                    collect_training_data_detailed(source=source)
                )

                self.assertEqual(training_docs, training)
                self.assertEqual(case_docs, case)
                self.assertEqual(len(examples), len(training) + len(case))

    def test_the_log_gives_a_count_and_nothing_else(self):
        with self.assertLogs("training", "INFO") as logs:
            collect_training_data_detailed(source="both")

        self.assertEqual(
            [record.getMessage() for record in logs.records],
            [
                "Left 2 document(s) out of training: they match a control "
                "document."
            ],
        )

    def test_with_no_control_set_everything_is_used(self):
        ControlDocument.objects.all().delete()

        with self.assertNoLogs("training", "INFO"):
            examples, _, _ = collect_training_data_detailed(source="both")

        self.assertEqual(len(examples), 4)
