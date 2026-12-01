import shutil
import tempfile

from auditlog.models import LogEntry
from django.contrib.admin.models import CHANGE
from django.contrib.admin.models import LogEntry as AdminLogEntry
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings

from training.models import Model, TrainingRun, TrainingRunCaseDoc
from training.tests.base import NetworkBlockerMixin

from ..admin import CaseAdmin
from ..audit import log_access
from ..models import (
    Case,
    Document,
    Export,
    InternalReview,
    Redaction,
    RedactionContext,
)

User = get_user_model()
MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class CaseDeletionPurgesAuditLogTests(NetworkBlockerMixin, TestCase):
    """
    A deleted case takes its audit history with it: the entries hold the
    data subject's details and the redacted text.
    """

    def setUp(self):
        self.admin = User.objects.create_superuser(username="admin")
        self.other_case = self._case("100002")
        # Everything logged before this case exists must survive its delete.
        self.other_entries = self._entry_ids()

        self.case = self._case("100001")

        self.document = self._document(self.case)
        self.redaction = self._redaction(self.document)

    def tearDown(self):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def _case(self, reference):
        return Case.objects.create(
            case_reference=reference, data_subject_name="Jane Doe"
        )

    def _document(self, case):
        return Document.objects.create(
            case=case, original_file=SimpleUploadedFile("d.txt", b"content")
        )

    def _redaction(self, document, text="Bob Smith"):
        return Redaction.objects.create(
            document=document,
            start_char=0,
            end_char=len(text),
            text=text,
            redaction_type=Redaction.RedactionType.THIRD_PARTY_PII,
        )

    def _entry_ids(self):
        return set(LogEntry.objects.values_list("id", flat=True))

    def _assert_only_other_case_entries_remain(self):
        self.assertEqual(self._entry_ids(), self.other_entries)

    def test_deleting_a_case_removes_its_records_entries(self):
        RedactionContext.objects.create(
            redaction=self.redaction, text="Witness"
        )
        Redaction.objects.filter(pk=self.redaction.pk).accept(
            by=Redaction.DecidedBy.HUMAN
        )
        InternalReview.objects.create(case=self.case)
        Export.objects.create(
            case=self.case,
            export_file=SimpleUploadedFile("e.zip", b"zip"),
            sequence=1,
        )
        model = Model.objects.create(name="m", path="/models/m")
        run = TrainingRun.objects.create(model=model, source="redactions")
        TrainingRunCaseDoc.objects.create(
            training_run=run, document=self.document
        )
        # The model and the run aren't the case's; their entries stay.
        self.other_entries |= set(
            LogEntry.objects.filter(
                object_pk__in=[str(model.pk), str(run.pk)]
            ).values_list("id", flat=True)
        )

        self.case.delete()

        self._assert_only_other_case_entries_remain()

    def test_views_and_downloads_of_its_records_are_purged(self):
        log_access(self.document, "view", self.admin)
        export = Export.objects.create(
            case=self.case,
            export_file=SimpleUploadedFile("e.zip", b"zip"),
            sequence=1,
        )
        log_access(export, "download", self.admin)
        export.delete()

        self.case.delete()

        self._assert_only_other_case_entries_remain()

    def test_records_deleted_earlier_are_purged_too(self):
        self.redaction.delete()
        self.document.delete()

        self.case.delete()

        self._assert_only_other_case_entries_remain()

    def test_entries_written_before_tagging_are_purged(self):
        LogEntry.objects.update(additional_data=None)

        self.case.delete()

        # Matched by the ids of the case's records instead.
        self._assert_only_other_case_entries_remain()

    def test_the_other_cases_records_keep_their_entries(self):
        other_document = self._document(self.other_case)
        self._redaction(other_document)
        kept = self._entry_ids() - self._case_entry_ids()

        self.case.delete()

        self.assertEqual(self._entry_ids(), kept)

    def _case_entry_ids(self):
        return set(
            LogEntry.objects.filter(
                object_pk__in=[
                    str(self.case.pk),
                    str(self.document.pk),
                    str(self.redaction.pk),
                ]
            ).values_list("id", flat=True)
        )

    def test_admin_history_for_the_case_is_purged(self):
        for obj in (self.case, self.document, self.redaction):
            AdminLogEntry.objects.create(
                user=self.admin,
                content_type=ContentType.objects.get_for_model(obj),
                object_id=str(obj.pk),
                object_repr=str(obj),
                action_flag=CHANGE,
            )

        self.case.delete()

        self.assertFalse(AdminLogEntry.objects.exists())

    def test_admin_bulk_delete_purges_each_case(self):
        request = RequestFactory().post("/")
        request.user = self.admin

        CaseAdmin(Case, AdminSite()).delete_queryset(
            request, Case.objects.filter(pk=self.case.pk)
        )

        self.assertFalse(Case.objects.filter(pk=self.case.pk).exists())
        self._assert_only_other_case_entries_remain()
