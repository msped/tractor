import io
import os
import zipfile
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from freezegun import freeze_time

from training.tests.base import NetworkBlockerMixin

from ..models import (
    Case,
    Document,
    ExemptionTemplate,
    Redaction,
    RedactionContext,
)
from ..serializers import (
    BulkByTextSerializer,
    CaseDetailSerializer,
    CaseSerializer,
    DocumentReviewSerializer,
    DocumentSerializer,
    ExemptionTemplateSerializer,
    RedactionContextSerializer,
    RedactionSerializer,
)

User = get_user_model()


def _make_docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "")
    return buf.getvalue()


def _make_pdf_bytes() -> bytes:
    return b"%PDF-1.4 minimal"


def _make_docx_zip_bomb_bytes() -> bytes:
    """A valid ZIP that inflates ~5 MB from a few KB (compression ratio > 200)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "")
        zf.writestr("bomb.bin", b"\0" * (5 * 1024 * 1024))
    return buf.getvalue()


class SerializerTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        """Set up test data for all serializer tests."""
        self.user = User.objects.create_user(
            username="testuser", password="password"
        )
        self.case = Case.objects.create(
            case_reference="202001",
            data_subject_name="John Doe",
            data_subject_dob=date(1990, 1, 1),
            created_by=self.user,
        )
        self.test_file = SimpleUploadedFile(
            "document.pdf", _make_pdf_bytes(), "application/pdf"
        )
        self.document = Document.objects.create(
            case=self.case,
            original_file=self.test_file,
            extracted_text="This is the extracted text with PII.",
        )
        self.redaction = Redaction.objects.create(
            document=self.document,
            start_char=35,
            end_char=38,
            text="PII",
            redaction_type=Redaction.RedactionType.THIRD_PARTY_PII,
        )

    def test_case_serializer_read(self):
        """Test serialization of a Case instance."""
        serializer = CaseSerializer(instance=self.case)
        data = serializer.data

        self.assertEqual(data["id"], str(self.case.id))
        self.assertEqual(data["case_reference"], "202001")
        self.assertEqual(data["data_subject_name"], "John Doe")
        self.assertEqual(data["status"], "OPEN")
        self.assertEqual(data["status_display"], "Open")
        self.assertEqual(data["created_by"], self.user.username)
        self.assertIn("created_at", data)
        self.assertIn("retention_review_date", data)

    def test_case_serializer_create(self):
        """Test deserialization and creation of a Case instance."""
        data = {
            "case_reference": "202002",
            "data_subject_name": "Jane Smith",
            "data_subject_dob": "1985-05-15",
        }
        serializer = CaseSerializer(data=data)
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save(created_by=self.user)

        self.assertEqual(instance.case_reference, "202002")
        self.assertEqual(instance.created_by, self.user)
        self.assertEqual(Case.objects.count(), 2)

    def test_document_serializer_read(self):
        """Test serialization of a Document instance."""
        serializer = DocumentSerializer(instance=self.document)
        data = serializer.data

        self.assertEqual(data["id"], str(self.document.id))
        self.assertEqual(data["filename"], self.document.filename)
        self.assertEqual(data["status"], "Processing")
        self.assertEqual(data["extracted_text"], self.document.extracted_text)
        self.assertIn("uploaded_at", data)
        self.assertIn("redactions", data)
        self.assertEqual(len(data["redactions"]), 1)
        self.assertEqual(data["redactions"][0]["text"], "PII")

    def test_document_serializer_create(self):
        """Test deserialization and creation of a Document instance."""
        new_file = SimpleUploadedFile("report.docx", _make_docx_bytes())
        data = {"case": self.case.pk, "original_file": new_file}

        serializer = DocumentSerializer(data=data)
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertIsInstance(instance, Document)
        self.assertEqual(Document.objects.count(), 2)
        self.assertEqual(instance.case, self.case)
        self.assertEqual(instance.filename, "report.docx")
        self.assertEqual(instance.file_type, ".docx")
        self.assertTrue(os.path.exists(instance.original_file.path))

    @patch("cases.models.async_task", return_value="upload-task")
    def test_document_serializer_create_keeps_the_processing_task_id(self, _):
        """
        Creating the document starts processing and records the task id. The
        upload must not save over it, or the run can't tell a cancel and
        resubmit from its own run.
        """
        new_file = SimpleUploadedFile("report.docx", _make_docx_bytes())
        serializer = DocumentSerializer(
            data={"case": self.case.pk, "original_file": new_file}
        )
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()

        instance.refresh_from_db()
        self.assertEqual(instance.processing_task_id, "upload-task")
        self.assertEqual(instance.status, Document.Status.PROCESSING)

    def test_document_serializer_rejects_doc_files(self):
        """Test that legacy .doc files are rejected during field validation."""
        doc_file = SimpleUploadedFile("statement.doc", b"binary content")
        data = {"case": self.case.pk, "original_file": doc_file}

        serializer = DocumentSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("original_file", serializer.errors)
        self.assertIn(
            "Legacy .doc files are not supported",
            str(serializer.errors["original_file"]),
        )

    def test_document_serializer_rejects_unsupported_extension(self):
        """Test that non-.docx/.pdf/.txt extensions are rejected."""
        csv_file = SimpleUploadedFile("report.csv", b"col1,col2\n1,2")
        data = {"case": self.case.pk, "original_file": csv_file}

        serializer = DocumentSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("original_file", serializer.errors)

    def test_document_serializer_accepts_txt_extension(self):
        """Test that .txt files are accepted."""
        txt_file = SimpleUploadedFile(
            "report.txt", b"Some plain text content."
        )
        data = {"case": self.case.pk, "original_file": txt_file}

        serializer = DocumentSerializer(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_document_serializer_rejects_mismatched_mime(self):
        """Test that a file whose content doesn't match its extension is rejected."""
        # PDF bytes renamed to .docx — MIME check should catch this
        bad_file = SimpleUploadedFile("report.docx", _make_pdf_bytes())
        data = {"case": self.case.pk, "original_file": bad_file}

        serializer = DocumentSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("original_file", serializer.errors)

    def test_document_serializer_rejects_zip_bomb_docx(self):
        """A DOCX that inflates far beyond its compressed size is rejected."""
        bomb = SimpleUploadedFile("report.docx", _make_docx_zip_bomb_bytes())
        data = {"case": self.case.pk, "original_file": bomb}

        serializer = DocumentSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("original_file", serializer.errors)
        self.assertIn(
            "compression ratio", str(serializer.errors["original_file"])
        )

    def test_document_serializer_update_status(self):
        """Test updating a Document's status via the serializer."""
        data = {"new_status": Document.Status.COMPLETED}
        serializer = DocumentSerializer(
            instance=self.document, data=data, partial=True
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertEqual(instance.status, Document.Status.COMPLETED)

    def test_case_detail_serializer_read(self):
        """Test serialization of a Case with its related documents."""
        # Add another document to the case for a more thorough test
        Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile("doc2.txt", b"content"),
        )

        serializer = CaseDetailSerializer(instance=self.case)
        data = serializer.data

        self.assertEqual(data["id"], str(self.case.id))
        self.assertIn("documents", data)
        self.assertEqual(len(data["documents"]), 2)
        self.assertEqual(
            data["documents"][0]["filename"], self.document.filename
        )
        self.assertIn("export_status", data)
        self.assertIn("export_file", data)
        self.assertIn("export_task_id", data)

    def test_redaction_serializer_read(self):
        """Test serialization of a Redaction instance."""
        serializer = RedactionSerializer(instance=self.redaction)
        data = serializer.data

        self.assertEqual(data["id"], str(self.redaction.id))
        self.assertEqual(data["start_char"], 35)
        self.assertEqual(data["end_char"], 38)
        self.assertEqual(data["text"], "PII")
        self.assertEqual(data["redaction_type"], "PII")
        self.assertTrue(data["is_suggestion"])
        self.assertFalse(data["is_accepted"])
        self.assertIn("created_at", data)

    def test_redaction_serializer_includes_source(self):
        serializer = RedactionSerializer(instance=self.redaction)
        self.assertIn("source", serializer.data)
        self.assertEqual(serializer.data["source"], Redaction.Source.NER)

    def test_redaction_serializer_create(self):
        """Test deserialization and creation of a Redaction instance."""
        data = {
            "document": self.document.pk,
            "start_char": 0,
            "end_char": 4,
            "text": "This",
            "redaction_type": Redaction.RedactionType.OPERATIONAL_DATA,
            "is_suggestion": False,
            "is_accepted": True,
        }
        serializer = RedactionSerializer(data=data)
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertEqual(Redaction.objects.count(), 2)
        self.assertEqual(instance.document, self.document)
        self.assertEqual(instance.text, "This")
        self.assertFalse(instance.is_suggestion)
        self.assertTrue(instance.is_accepted)
        # Manual redactions are born human-decided.
        self.assertEqual(instance.decided_by, Redaction.DecidedBy.HUMAN)

    def test_redaction_serializer_update(self):
        """Test updating a Redaction instance."""
        serializer = RedactionSerializer(
            instance=self.redaction, data={"is_accepted": True}, partial=True
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertTrue(instance.is_accepted)
        self.assertEqual(instance.decided_by, Redaction.DecidedBy.HUMAN)

    def test_redaction_serializer_has_no_justification(self):
        self.assertNotIn(
            "justification", RedactionSerializer(instance=self.redaction).data
        )

    def test_redaction_serializer_human_accept_overrides_machine(self):
        """A human re-confirming an auto-accepted redaction makes it trainable."""
        machine_accepted = Redaction.objects.create(
            document=self.document,
            start_char=0,
            end_char=4,
            text="This",
            redaction_type=Redaction.RedactionType.OPERATIONAL_DATA,
            is_accepted=True,
            decided_by=Redaction.DecidedBy.AUTO_ACCEPT,
        )
        self.assertTrue(machine_accepted.auto_accepted)

        serializer = RedactionSerializer(
            instance=machine_accepted,
            data={"is_accepted": True},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertEqual(instance.decided_by, Redaction.DecidedBy.HUMAN)
        self.assertFalse(instance.auto_accepted)
        self.assertIn(instance, Redaction.objects.trainable())

    def test_redaction_serializer_reject_records_human_provenance(self):
        serializer = RedactionSerializer(
            instance=self.redaction,
            data={"is_accepted": False, "rejected": True},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertFalse(instance.is_accepted)
        self.assertEqual(instance.decided_by, Redaction.DecidedBy.HUMAN)
        self.assertIn(instance, Redaction.objects.decided())

    def test_redaction_serializer_withdrawing_decision_returns_to_pending(
        self,
    ):
        self.redaction.is_accepted = True
        self.redaction.decided_by = Redaction.DecidedBy.HUMAN
        self.redaction.save()

        serializer = RedactionSerializer(
            instance=self.redaction,
            data={"is_accepted": False},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertFalse(instance.is_accepted)
        self.assertIsNone(instance.decided_by)
        self.assertIn(instance, Redaction.objects.pending())

    def test_redaction_serializer_auto_accepted_is_read_only(self):
        machine_accepted = Redaction.objects.create(
            document=self.document,
            start_char=0,
            end_char=4,
            text="This",
            redaction_type=Redaction.RedactionType.OPERATIONAL_DATA,
            is_accepted=True,
            decided_by=Redaction.DecidedBy.CASE_PROPAGATION,
        )
        data = RedactionSerializer(instance=machine_accepted).data
        self.assertTrue(data["auto_accepted"])
        # Writes to auto_accepted are ignored, not applied.
        serializer = RedactionSerializer(
            instance=machine_accepted,
            data={"auto_accepted": False},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()
        self.assertTrue(instance.auto_accepted)

    def test_redaction_serializer_exposes_unjustified_rejection_as_decided(
        self,
    ):
        """A rejection with no reason is still a decision, not pending."""
        self.redaction.is_accepted = False
        self.redaction.decided_by = Redaction.DecidedBy.HUMAN
        self.redaction.save()

        data = RedactionSerializer(instance=self.redaction).data

        self.assertEqual(data["decided_by"], "HUMAN")
        self.assertFalse(data["is_accepted"])

    def test_redaction_serializer_decided_by_is_read_only(self):
        serializer = RedactionSerializer(
            instance=self.redaction,
            data={"decided_by": Redaction.DecidedBy.AUTO_ACCEPT},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertIsNone(instance.decided_by)
        self.assertIn(instance, Redaction.objects.pending())

    def test_document_review_serializer_read(self):
        """Test serialization for the document review view."""
        # Add another redaction for a more thorough test
        Redaction.objects.create(
            document=self.document,
            start_char=0,
            end_char=4,
            text="This",
            redaction_type=Redaction.RedactionType.OPERATIONAL_DATA,
        )

        serializer = DocumentReviewSerializer(instance=self.document)
        data = serializer.data

        self.assertEqual(data["id"], str(self.document.id))
        self.assertEqual(data["case"], self.case.pk)
        self.assertEqual(data["filename"], self.document.filename)
        # The review page shows a completed document differently.
        self.assertEqual(data["status"], self.document.get_status_display())
        self.assertEqual(data["extracted_text"], self.document.extracted_text)
        self.assertIn("extracted_tables", data)
        self.assertIn("redactions", data)
        self.assertEqual(len(data["redactions"]), 2)

        # No open review on this case.
        self.assertIsNone(data["active_review"])

        # Check that fields not in the serializer are absent
        self.assertNotIn("uploaded_at", data)
        self.assertNotIn("original_file", data)

    def test_document_review_serializer_reports_auto_accept_mode(self):
        """
        The review UI reads the mode from the setting, not by inferring it from
        machine-accepted rows — the data subject's own details now arrive
        machine-accepted on ordinary documents, which would have looked
        identical to the mode being on.
        """
        from ..models import ReviewWorkflowSettings

        self.assertFalse(
            DocumentReviewSerializer(instance=self.document).data[
                "auto_accept_mode"
            ]
        )

        settings_row = ReviewWorkflowSettings.get()
        settings_row.auto_accept_enabled = True
        settings_row.save()

        self.assertTrue(
            DocumentReviewSerializer(instance=self.document).data[
                "auto_accept_mode"
            ]
        )

    def test_document_review_serializer_exposes_open_review(self):
        from ..models import InternalReview

        InternalReview.objects.create(
            case=self.case, status=InternalReview.Status.OPEN
        )

        data = DocumentReviewSerializer(instance=self.document).data

        self.assertIsNotNone(data["active_review"])
        self.assertEqual(data["active_review"]["status"], "OPEN")

    @freeze_time("2025-01-01")
    def test_case_serializer_fields(self):
        """Ensure all expected fields are present in CaseSerializer."""
        serializer = CaseSerializer(instance=self.case)
        expected_fields = {
            "id",
            "status",
            "status_display",
            "case_reference",
            "data_subject_name",
            "data_subject_dob",
            "created_at",
            "created_by",
            "retention_review_date",
        }
        self.assertEqual(set(serializer.data.keys()), expected_fields)

    def test_redaction_context_serializer_read(self):
        """Test serialization of a RedactionContext instance."""
        context = RedactionContext.objects.create(
            redaction=self.redaction, text="This is context."
        )
        serializer = RedactionContextSerializer(instance=context)
        data = serializer.data

        self.assertEqual(data["redaction"], self.redaction.id)
        self.assertEqual(data["text"], "This is context.")

    def test_redaction_context_serializer_create(self):
        """Test deserialization and creation of a RedactionContext."""
        data = {"text": "New context for redaction."}
        serializer = RedactionContextSerializer(data=data)
        self.assertTrue(serializer.is_valid(raise_exception=True))

        instance = serializer.save(redaction=self.redaction)

        self.assertEqual(RedactionContext.objects.count(), 1)
        self.assertEqual(instance.redaction, self.redaction)
        self.assertEqual(instance.text, "New context for redaction.")

    def test_exemption_template_serializer_read(self):
        """Test serialization of an ExemptionTemplate instance."""
        template = ExemptionTemplate.objects.create(
            name="S.31 - Law Enforcement",
            description="Law enforcement exemption",
        )
        serializer = ExemptionTemplateSerializer(instance=template)
        data = serializer.data

        self.assertEqual(data["id"], template.pk)
        self.assertEqual(data["name"], "S.31 - Law Enforcement")
        self.assertEqual(data["description"], "Law enforcement exemption")
        self.assertIs(data["trainable"], False)
        self.assertEqual(
            set(data.keys()),
            {"id", "name", "description", "trainable", "is_active"},
        )

    def test_exemption_template_serializer_create(self):
        """Test deserialization and creation of an ExemptionTemplate."""
        data = {
            "name": "S.42 - Legal Privilege",
            "description": "Legal advice",
        }
        serializer = ExemptionTemplateSerializer(data=data)
        self.assertTrue(serializer.is_valid(raise_exception=True))
        instance = serializer.save()

        self.assertIsInstance(instance, ExemptionTemplate)
        self.assertEqual(instance.name, "S.42 - Legal Privilege")
        self.assertEqual(instance.description, "Legal advice")
        self.assertTrue(instance.is_active)

    def test_exemption_template_serializer_description_optional(self):
        """Description field is optional — omitting it is valid."""
        data = {"name": "S.43 - National Security"}
        serializer = ExemptionTemplateSerializer(data=data)
        self.assertTrue(serializer.is_valid())
        instance = serializer.save()

        self.assertEqual(instance.description, "")

    def test_exemption_template_serializer_duplicate_name_invalid(self):
        """A duplicate name must fail validation."""
        ExemptionTemplate.objects.create(name="S.31 - Law Enforcement")
        data = {"name": "S.31 - Law Enforcement"}
        serializer = ExemptionTemplateSerializer(data=data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_exemption_template_serializer_missing_name_invalid(self):
        """Name is required — omitting it must fail validation."""
        serializer = ExemptionTemplateSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_redaction_serializer_includes_context(self):
        """
        Test that the RedactionSerializer correctly includes the nested
        RedactionContext data when it exists.
        """
        serializer_no_context = RedactionSerializer(instance=self.redaction)
        self.assertIsNone(serializer_no_context.data["context"])

        RedactionContext.objects.create(
            redaction=self.redaction, text="This is important context."
        )
        self.redaction.refresh_from_db()

        serializer_with_context = RedactionSerializer(instance=self.redaction)
        context_data = serializer_with_context.data["context"]
        self.assertIsNotNone(context_data)
        self.assertEqual(context_data["text"], "This is important context.")


class RedactionExemptionSerializerTests(NetworkBlockerMixin, TestCase):
    """An exemption is a template link, allowed on Operational Data only."""

    def setUp(self):
        self.case = Case.objects.create(
            case_reference="202002", data_subject_name="Jane Doe"
        )
        self.document = Document.objects.create(
            case=self.case,
            original_file=SimpleUploadedFile(
                "document.pdf", _make_pdf_bytes(), "application/pdf"
            ),
            extracted_text="Ref 1234 and Jane Doe.",
        )
        self.template = ExemptionTemplate.objects.create(
            name="S.42 - Legal Privilege"
        )

    def _make_redaction(self, **kwargs):
        defaults = {
            "document": self.document,
            "start_char": 4,
            "end_char": 8,
            "text": "1234",
            "redaction_type": Redaction.RedactionType.OPERATIONAL_DATA,
        }
        defaults.update(kwargs)
        return Redaction.objects.create(**defaults)

    def _save(self, instance, data):
        serializer = RedactionSerializer(
            instance=instance, data=data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    def test_accept_with_exemption_links_the_template(self):
        r = self._save(
            self._make_redaction(),
            {"is_accepted": True, "exemption": self.template.pk},
        )
        self.assertTrue(r.is_accepted)
        self.assertEqual(r.exemption, self.template)
        self.assertEqual(r.decided_by, Redaction.DecidedBy.HUMAN)

    def test_read_returns_the_exemption_id_and_name(self):
        r = self._make_redaction(
            is_accepted=True,
            decided_by=Redaction.DecidedBy.HUMAN,
            exemption=self.template,
        )
        data = RedactionSerializer(instance=r).data
        self.assertEqual(data["exemption"], self.template.pk)
        self.assertEqual(data["exemption_name"], "S.42 - Legal Privilege")

    def test_read_without_an_exemption_returns_nulls(self):
        data = RedactionSerializer(instance=self._make_redaction()).data
        self.assertIsNone(data["exemption"])
        self.assertIsNone(data["exemption_name"])

    def test_exemption_off_operational_data_is_refused(self):
        for redaction_type in (
            Redaction.RedactionType.THIRD_PARTY_PII,
            Redaction.RedactionType.DS_INFORMATION,
        ):
            with self.subTest(redaction_type=redaction_type):
                serializer = RedactionSerializer(
                    instance=self._make_redaction(
                        redaction_type=redaction_type
                    ),
                    data={"is_accepted": True, "exemption": self.template.pk},
                    partial=True,
                )
                self.assertFalse(serializer.is_valid())
                self.assertIn("exemption", serializer.errors)

    def test_exemption_with_a_type_change_off_operational_data_is_refused(
        self,
    ):
        serializer = RedactionSerializer(
            instance=self._make_redaction(),
            data={
                "redaction_type": Redaction.RedactionType.THIRD_PARTY_PII,
                "is_accepted": True,
                "exemption": self.template.pk,
            },
            partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("exemption", serializer.errors)

    def test_type_change_off_operational_data_clears_the_exemption(self):
        r = self._save(
            self._make_redaction(
                is_accepted=True,
                decided_by=Redaction.DecidedBy.HUMAN,
                exemption=self.template,
            ),
            {"redaction_type": Redaction.RedactionType.DS_INFORMATION},
        )
        self.assertEqual(
            r.redaction_type, Redaction.RedactionType.DS_INFORMATION
        )
        self.assertIsNone(r.exemption)

    def test_withdrawing_the_decision_clears_the_exemption(self):
        r = self._save(
            self._make_redaction(
                is_accepted=True,
                decided_by=Redaction.DecidedBy.HUMAN,
                exemption=self.template,
            ),
            {"is_accepted": False},
        )
        self.assertIsNone(r.decided_by)
        self.assertIsNone(r.exemption)

    def test_reject_clears_the_exemption(self):
        r = self._save(
            self._make_redaction(
                is_accepted=True,
                decided_by=Redaction.DecidedBy.HUMAN,
                exemption=self.template,
            ),
            {"is_accepted": False, "rejected": True},
        )
        self.assertEqual(r.decided_by, Redaction.DecidedBy.HUMAN)
        self.assertIsNone(r.exemption)

    def test_manual_redaction_created_with_an_exemption(self):
        """Undoing the Remove of a manual row recreates it with its exemption."""
        serializer = RedactionSerializer(
            data={
                "document": self.document.pk,
                "start_char": 4,
                "end_char": 8,
                "text": "1234",
                "redaction_type": Redaction.RedactionType.OPERATIONAL_DATA,
                "is_suggestion": False,
                "is_accepted": True,
                "exemption": self.template.pk,
            }
        )
        serializer.is_valid(raise_exception=True)
        self.assertEqual(serializer.save().exemption, self.template)


class BulkByTextSerializerTests(TestCase):
    def _valid_data(self, **overrides):
        data = {
            "text": "John Smith",
            "redaction_type": "PII",
            "status": "ACCEPTED",
        }
        data.update(overrides)
        return data

    def test_valid_accept_payload(self):
        serializer = BulkByTextSerializer(data=self._valid_data())
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_valid_reject_payload_takes_no_reason(self):
        serializer = BulkByTextSerializer(
            data=self._valid_data(
                status="REJECTED", rejection_reason="Not relevant"
            )
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn("rejection_reason", serializer.validated_data)

    def test_missing_text_is_invalid(self):
        data = self._valid_data()
        del data["text"]
        serializer = BulkByTextSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("text", serializer.errors)

    def test_invalid_status_is_rejected(self):
        serializer = BulkByTextSerializer(
            data=self._valid_data(status="PENDING")
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("status", serializer.errors)

    def test_invalid_redaction_type_is_rejected(self):
        serializer = BulkByTextSerializer(
            data=self._valid_data(redaction_type="UNKNOWN")
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("redaction_type", serializer.errors)

    def test_all_valid_redaction_types(self):
        for rtype in ["PII", "OP_DATA", "DS_INFO"]:
            with self.subTest(redaction_type=rtype):
                serializer = BulkByTextSerializer(
                    data=self._valid_data(redaction_type=rtype)
                )
                self.assertTrue(serializer.is_valid(), serializer.errors)


@override_settings(MEDIA_URL="/media/", ALLOWED_HOSTS=["*"])
class MediaFileUrlTests(NetworkBlockerMixin, TestCase):
    """
    File fields come back as the storage's own URL. DRF would otherwise put
    the request's host in front of a local path, and the frontend's
    server-side fetches reach Django as http://backend:8000, a host the
    browser can't resolve.
    """

    INTERNAL_HOST = "backend:8000"
    PRESIGNED = (
        "https://bucket.s3.eu-west-2.amazonaws.com/exports/pkg.zip"
        "?X-Amz-Signature=abc"
    )

    def setUp(self):
        self.user = User.objects.create_user(
            username="mediauser", password="password"
        )
        self.case = Case.objects.create(
            case_reference="202002",
            data_subject_name="Jane Doe",
            data_subject_dob=date(1990, 1, 1),
            created_by=self.user,
            export_file="exports/case/pkg.zip",
        )

    def _context(self, host=INTERNAL_HOST):
        from rest_framework.request import Request
        from rest_framework.test import APIRequestFactory

        request = APIRequestFactory().get("/api/cases", HTTP_HOST=host)
        return {"request": Request(request)}

    def test_local_file_url_is_a_path_whatever_the_request_host(self):
        for host in (self.INTERNAL_HOST, "redactor.example.org"):
            with self.subTest(host=host):
                data = CaseDetailSerializer(
                    self.case, context=self._context(host)
                ).data

                self.assertEqual(
                    data["export_file"], "/media/exports/case/pkg.zip"
                )

    def test_cloud_storage_file_is_still_a_media_path(self):
        # A presigned link would let anyone holding it download the file
        # without signing in, and the download wouldn't be audited.
        with patch(
            "django.core.files.storage.FileSystemStorage.url",
            return_value=self.PRESIGNED,
        ):
            data = CaseDetailSerializer(
                self.case, context=self._context()
            ).data

        self.assertEqual(data["export_file"], "/media/exports/case/pkg.zip")

    def test_file_path_is_url_encoded(self):
        self.case.export_file = "exports/case/Jane Doe #1.zip"
        self.case.save()

        data = CaseDetailSerializer(self.case, context=self._context()).data

        self.assertEqual(
            data["export_file"], "/media/exports/case/Jane%20Doe%20%231.zip"
        )

    def test_missing_file_is_null(self):
        self.case.export_file = None
        self.case.save()

        data = CaseDetailSerializer(self.case, context=self._context()).data

        self.assertIsNone(data["export_file"])

    def test_every_api_file_field_is_a_path(self):
        from evaluation.models import ControlDocument
        from evaluation.serializers import ControlDocumentSerializer
        from training.models import TrainingDocument
        from training.serializers import (
            TrainingDocumentSerializer,
            TrainingRunTrainingDocSerializer,
        )

        from ..models import Export
        from ..serializers import ExportSerializer

        document = Document.objects.create(
            case=self.case, original_file="cases/doc.pdf", extracted_text="x"
        )
        export = Export.objects.create(
            case=self.case,
            export_file="exports/case/1/pkg.zip",
            sequence=1,
            label="Original disclosure",
        )
        training_doc = TrainingDocument.objects.create(
            name="Doc",
            original_file="training_docs/doc.docx",
            extracted_text="x",
            created_by=self.user,
        )
        control_doc = ControlDocument.objects.create(
            name="Doc",
            original_file="control_docs/doc.docx",
            extracted_text="x",
        )
        cases = [
            (
                DocumentSerializer,
                document,
                "original_file",
                "/media/cases/doc.pdf",
            ),
            (
                ExportSerializer,
                export,
                "export_file",
                "/media/exports/case/1/pkg.zip",
            ),
            (
                TrainingDocumentSerializer,
                training_doc,
                "original_file",
                "/media/training_docs/doc.docx",
            ),
            (
                TrainingRunTrainingDocSerializer,
                training_doc,
                "original_file",
                "/media/training_docs/doc.docx",
            ),
            (
                ControlDocumentSerializer,
                control_doc,
                "original_file",
                "/media/control_docs/doc.docx",
            ),
        ]
        for serializer_class, instance, field, expected in cases:
            with self.subTest(serializer=serializer_class.__name__):
                data = serializer_class(instance, context=self._context()).data

                self.assertEqual(data[field], expected)
