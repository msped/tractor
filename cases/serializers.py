import os
import zipfile

import filetype
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from .deletion import delete_refusal
from .models import (
    Case,
    Document,
    DocumentExportSettings,
    DocumentProcessingIssue,
    ExemptionTemplate,
    Export,
    InternalReview,
    Redaction,
    RedactionContext,
    ReviewWorkflowSettings,
)
from .processing_errors import processing_error
from .processing_list import processing_state
from .serializer_fields import MediaFileFieldsMixin
from .span_merging import serialize_merge_structure


class CaseSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )
    created_by = serializers.CharField(
        source="created_by.username", read_only=True
    )

    class Meta:
        model = Case
        fields = [
            "id",
            "status",
            "status_display",
            "case_reference",
            "data_subject_name",
            "data_subject_dob",
            "created_at",
            "created_by",
            "retention_review_date",
        ]

    def validate_status(self, value):
        """
        Keep the case status in step with its Internal Reviews.

        Status changes are rejected while a review is open: the review must be
        completed or abandoned first, or it would be left open on a case that
        has moved on. ``UNDER_REVIEW`` cannot be set here at all; only opening
        a review moves a case into it. Resending the current status (as the
        case edit form does) is allowed.
        """
        case = self.instance
        current = case.status if case is not None else None
        if value == Case.Status.UNDER_REVIEW and value != current:
            raise serializers.ValidationError(
                "A case is put under review by opening an Internal Review, "
                "not by setting its status."
            )
        if (
            case is not None
            and value != case.status
            and case.reviews.filter(status=InternalReview.Status.OPEN).exists()
        ):
            raise serializers.ValidationError(
                "The case status cannot be changed while an Internal Review "
                "is open. Complete or abandon the review first."
            )
        return value

    def validate_retention_review_date(self, value):
        """
        Only an administrator can move a disclosed case's retention date, as
        the case can't be deleted before it (see ``cases.deletion``). That
        starts with the first export, which checked the date, not when it
        finishes.
        Resending the current date (as the case edit form does) is allowed.
        """
        case = self.instance
        if case is None or value == case.retention_review_date:
            return value
        is_exporting = case.export_status == Case.ExportStatus.PROCESSING
        if not is_exporting and not case.exports.exists():
            return value
        request = self.context.get("request")
        if request is None or not request.user.is_staff:
            state = (
                "is being exported" if is_exporting else "has been disclosed"
            )
            raise PermissionDenied(
                f"This case {state}, so only an administrator can change its "
                "retention date."
            )
        return value


_ALLOWED_EXTENSIONS = {".docx", ".pdf", ".txt"}
# DOCX is a ZIP container — filetype identifies it as application/zip
_MIME_TO_EXT = {
    "application/pdf": ".pdf",
    "application/zip": ".docx",
}
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB
# A DOCX is a ZIP: a small compressed upload can declare gigabytes of inflated
# content (zip bomb) that would OOM the worker during text extraction. Cap the
# total declared uncompressed size and the compression ratio.
_MAX_DOCX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MB inflated
_MAX_DOCX_COMPRESSION_RATIO = 200


def _validate_docx_not_zip_bomb(file):
    """Reject DOCX uploads whose declared inflated size or compression ratio is
    abnormally large, before python-docx tries to load them into memory."""
    file.seek(0)
    try:
        with zipfile.ZipFile(file) as zf:
            total = sum(info.file_size for info in zf.infolist())
    except zipfile.BadZipFile as exc:
        raise serializers.ValidationError(
            "File is not a valid .docx (corrupt archive)."
        ) from exc
    finally:
        file.seek(0)

    if total > _MAX_DOCX_UNCOMPRESSED_BYTES:
        raise serializers.ValidationError(
            "Document is too large when decompressed and was rejected."
        )
    if file.size and total / file.size > _MAX_DOCX_COMPRESSION_RATIO:
        raise serializers.ValidationError(
            "Document has an abnormal compression ratio and was rejected."
        )


class DocumentProcessingIssueSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentProcessingIssue
        fields = ["kind", "details"]
        read_only_fields = fields


class DocumentSerializer(MediaFileFieldsMixin, serializers.ModelSerializer):
    case = serializers.PrimaryKeyRelatedField(
        queryset=Case.objects.all(), write_only=True
    )
    status = serializers.CharField(source="get_status_display", read_only=True)
    # Add a write-only field for updating the status
    new_status = serializers.ChoiceField(
        choices=Document.Status,
        write_only=True,
        required=False,
        source="status",
    )
    redactions = serializers.SerializerMethodField(
        read_only=True, source="redaction_set"
    )
    # Why the document is in Error (see cases.processing_errors), else null.
    processing_error = serializers.SerializerMethodField()
    processing_issues = DocumentProcessingIssueSerializer(
        many=True, read_only=True
    )

    def get_processing_error(self, obj):
        return processing_error(obj)

    def get_redactions(self, obj):
        """
        Returns a list of redactions for the document.
        """
        return RedactionSerializer(obj.redactions.all(), many=True).data

    def validate_original_file(self, file):
        ext = os.path.splitext(file.name)[1].lower()
        if ext == ".doc":
            raise serializers.ValidationError(
                "Legacy .doc files are not supported. "
                "Please save the document as .docx or PDF and re-upload."
            )
        if ext not in _ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Unsupported file type '{ext}'. Accepted formats: .docx, .pdf"
            )
        if file.size > _MAX_UPLOAD_BYTES:
            raise serializers.ValidationError(
                "File exceeds the 100 MB size limit."
            )
        if ext == ".txt":
            return file
        header = file.read(261)
        file.seek(0)
        kind = filetype.guess(header)
        if kind is None or _MIME_TO_EXT.get(kind.mime) != ext:
            raise serializers.ValidationError(
                "File content does not match the declared file type."
            )
        if ext == ".docx":
            _validate_docx_not_zip_bomb(file)
        return file

    class Meta:
        model = Document
        fields = [
            "id",
            "case",
            "original_file",
            "filename",
            "file_type",
            "status",
            "new_status",
            "extracted_text",
            "extracted_tables",
            "extracted_structure",
            "uploaded_at",
            "redactions",
            "processing_error",
            "processing_issues",
        ]
        read_only_fields = [
            "id",
            "extracted_text",
            "extracted_tables",
            "extracted_structure",
            "uploaded_at",
            "filename",
            "file_type",
        ]

    def create(self, validated_data):
        original_file = validated_data.pop("original_file")
        # Pass filename and file_type to create rather than saving again
        # afterwards: creating the document starts processing, which records
        # the task id with an update, and a second full save would write the
        # stale processing_task_id=None back over it.
        return Document.objects.create(
            original_file=original_file,
            filename=original_file.name,
            file_type=os.path.splitext(original_file.name)[1],
            **validated_data,
        )


class ProcessingDocumentSerializer(serializers.ModelSerializer):
    """
    A document's row on the Processing page. ``processing_errors`` in the
    context holds the reasons for the rows in Error, looked up together.
    """

    case_id = serializers.UUIDField(read_only=True)
    case_reference = serializers.CharField(
        source="case.case_reference", read_only=True
    )
    state = serializers.SerializerMethodField()
    processing_error = serializers.SerializerMethodField()
    processing_issues = DocumentProcessingIssueSerializer(
        many=True, read_only=True
    )

    def get_state(self, obj):
        return processing_state(obj)

    def get_processing_error(self, obj):
        return self.context["processing_errors"].get(obj.pk)

    class Meta:
        model = Document
        fields = [
            "id",
            "filename",
            "case_id",
            "case_reference",
            "state",
            "processing_queued_at",
            "processing_started_at",
            "processing_finished_at",
            "processing_error",
            "processing_issues",
        ]
        read_only_fields = fields


class InternalReviewSerializer(serializers.ModelSerializer):
    opened_by = serializers.CharField(
        source="opened_by.username", read_only=True, default=None
    )
    closed_by = serializers.CharField(
        source="closed_by.username", read_only=True, default=None
    )

    class Meta:
        model = InternalReview
        fields = [
            "id",
            "case",
            "status",
            "opened_by",
            "opened_at",
            "closed_by",
            "closed_at",
            "outcome",
        ]
        read_only_fields = fields


class CaseDetailSerializer(MediaFileFieldsMixin, CaseSerializer):
    documents = DocumentSerializer(many=True, read_only=True)
    is_disclosed = serializers.SerializerMethodField()
    active_review = serializers.SerializerMethodField()
    # Why the case can't be deleted (see cases.deletion), else null.
    delete_refusal = serializers.SerializerMethodField()

    def get_delete_refusal(self, obj):
        return delete_refusal(obj)

    def get_is_disclosed(self, obj):
        """True once the case has at least one preserved disclosure export."""
        return obj.exports.exists()

    def get_active_review(self, obj):
        """The currently open Internal Review, or null if none is open."""
        review = obj.reviews.filter(status=InternalReview.Status.OPEN).first()
        return InternalReviewSerializer(review).data if review else None

    class Meta(CaseSerializer.Meta):
        fields = CaseSerializer.Meta.fields + [
            "documents",
            "export_status",
            "export_file",
            "export_task_id",
            "is_disclosed",
            "active_review",
            "delete_refusal",
        ]
        read_only_fields = ["export_status", "export_file", "export_task_id"]


class ExportSerializer(MediaFileFieldsMixin, serializers.ModelSerializer):
    created_by = serializers.CharField(
        source="created_by.username", read_only=True, default=None
    )
    # The review that produced this disclosure, if any — carries its outcome
    # and reasoning so the disclosure history can surface why it was re-issued.
    review_detail = InternalReviewSerializer(source="review", read_only=True)

    class Meta:
        model = Export
        fields = [
            "id",
            "sequence",
            "label",
            "created_at",
            "created_by",
            "review",
            "review_detail",
            "export_file",
        ]
        read_only_fields = fields


class RedactionContextSerializer(serializers.ModelSerializer):
    """
    Serializer for the RedactionContext model.
    """

    class Meta:
        model = RedactionContext
        fields = ["redaction", "text"]
        read_only_fields = ["redaction"]


class RedactionSerializer(serializers.ModelSerializer):
    document = serializers.PrimaryKeyRelatedField(
        queryset=Document.objects.all(), write_only=True
    )
    context = RedactionContextSerializer(read_only=True)
    # Model property, serialized read-only for API compatibility.
    auto_accepted = serializers.BooleanField(read_only=True)
    # A reject needs no reason, so it has to say it is one; without this flag
    # an unjustified non-accept is read as withdrawing the decision.
    rejected = serializers.BooleanField(write_only=True, required=False)
    exemption = serializers.PrimaryKeyRelatedField(
        queryset=ExemptionTemplate.objects.all(),
        required=False,
        allow_null=True,
    )
    exemption_name = serializers.CharField(
        source="exemption.name", read_only=True, allow_null=True
    )

    def validate(self, attrs):
        """
        Only accepted Operational Data carries an exemption. Naming one on
        anything else is refused. Like the queryset decision methods, a
        decision write without one clears it, and so does a write that moves
        a row off Operational Data.
        """
        instance = self.instance

        def resulting(field):
            return attrs.get(field, getattr(instance, field, None))

        is_op_data = (
            resulting("redaction_type")
            == Redaction.RedactionType.OPERATIONAL_DATA
        )
        withholds = bool(resulting("is_accepted")) and not attrs.get(
            "rejected"
        )
        decision_write = bool({"is_accepted", "rejected"} & attrs.keys())
        if attrs.get("exemption") is not None:
            if not is_op_data:
                raise serializers.ValidationError(
                    {"exemption": "Only Operational Data can be exempted."}
                )
            if not withholds:
                raise serializers.ValidationError(
                    {
                        "exemption": "Only an accepted redaction can be exempted."
                    }
                )
        elif decision_write or not (is_op_data and withholds):
            attrs["exemption"] = None
        return attrs

    @staticmethod
    def _decided_by_for(is_accepted, rejected=False):
        """
        Provenance implied by a decision write through this (human-facing)
        serializer: any accept or explicit rejection is a human decision; a
        non-accept without the reject flag means the decision is withdrawn
        (pending).
        """
        if is_accepted or rejected:
            return Redaction.DecidedBy.HUMAN
        return None

    def create(self, validated_data):
        rejected = validated_data.pop("rejected", False)
        validated_data["decided_by"] = self._decided_by_for(
            validated_data.get("is_accepted", False), rejected
        )
        return super().create(validated_data)

    def update(self, instance, validated_data):
        rejected = validated_data.pop("rejected", False)
        # Setting, changing or clearing the basis for withholding is a
        # decision too, even when it is the only field written.
        exemption_changed = (
            "exemption" in validated_data
            and getattr(validated_data["exemption"], "pk", None)
            != instance.exemption_id
        )
        if rejected or exemption_changed or "is_accepted" in validated_data:
            # Saving the instance skips the queryset decision methods, so
            # the post-disclosure lock is checked here instead.
            Redaction.objects.filter(
                pk=instance.pk
            ).assert_disclosure_unlocked(Redaction.DecidedBy.HUMAN)
            validated_data["decided_by"] = self._decided_by_for(
                validated_data.get("is_accepted", instance.is_accepted),
                rejected,
            )
        return super().update(instance, validated_data)

    class Meta:
        model = Redaction
        fields = [
            "id",
            "document",
            "start_char",
            "end_char",
            "text",
            "redaction_type",
            "exemption",
            "exemption_name",
            "rationale",
            "is_suggestion",
            "is_accepted",
            "decided_by",
            "auto_accepted",
            "source",
            "created_at",
            "context",
            "rejected",
        ]
        # rationale is the system's own explanation of why it classified a
        # span as it did — never a client's to write or revise. decided_by is
        # derived from the decision write in create()/update().
        read_only_fields = [
            "id",
            "rationale",
            "decided_by",
            "auto_accepted",
            "created_at",
        ]


class BulkRedactionUpdateSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), default=list)
    is_accepted = serializers.BooleanField()
    rejected = serializers.BooleanField(required=False, default=False)
    exemption = serializers.PrimaryKeyRelatedField(
        queryset=ExemptionTemplate.objects.all(),
        required=False,
        allow_null=True,
        default=None,
    )

    def validate(self, attrs):
        if attrs["exemption"] is not None and not attrs["is_accepted"]:
            raise serializers.ValidationError(
                {"exemption": "Only an accepted redaction can be exempted."}
            )
        return attrs


class BulkByTextSerializer(serializers.Serializer):
    STATUS_ACCEPTED = "ACCEPTED"
    STATUS_REJECTED = "REJECTED"

    text = serializers.CharField()
    redaction_type = serializers.ChoiceField(
        choices=Redaction.RedactionType.choices
    )
    status = serializers.ChoiceField(
        choices=[(STATUS_ACCEPTED, "Accepted"), (STATUS_REJECTED, "Rejected")]
    )


class ReviewWorkflowSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReviewWorkflowSettings
        fields = ["auto_accept_enabled"]


class ExemptionTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExemptionTemplate
        fields = ["id", "name", "description", "trainable", "is_active"]


class DocumentExportSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentExportSettings
        fields = [
            "header_text",
            "footer_text",
            "watermark_text",
            "watermark_include_case_ref",
            "page_numbers_enabled",
            "font_family",
            "disclosure_style",
        ]


class BulkCaseDeleteSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
    )


class DocumentReviewSerializer(serializers.ModelSerializer):
    status = serializers.CharField(source="get_status_display", read_only=True)
    redactions = RedactionSerializer(many=True, read_only=True)
    merge_structure = serializers.SerializerMethodField()
    active_review = serializers.SerializerMethodField()
    auto_accept_mode = serializers.SerializerMethodField()
    processing_issues = DocumentProcessingIssueSerializer(
        many=True, read_only=True
    )

    def get_merge_structure(self, obj):
        return serialize_merge_structure(obj.redactions.all())

    def get_auto_accept_mode(self, obj):
        """
        Whether the auto-accept review mode is switched on.

        The review UI used to infer this from the redactions themselves —
        any row accepted by something other than a human implied the mode.
        That was never reliable (propagated acceptances look the same) and
        broke outright once the data subject's own details started arriving
        machine-accepted on every document.  The setting is the only honest
        source.
        """
        return ReviewWorkflowSettings.get().auto_accept_enabled

    def get_active_review(self, obj):
        """
        The case's currently open Internal Review, or null. Lets the review UI
        drive the DS_INFO propagation preview/confirm flow only while a review
        is open (outside a review, propagation stays automatic).
        """
        review = obj.case.reviews.filter(
            status=InternalReview.Status.OPEN
        ).first()
        return InternalReviewSerializer(review).data if review else None

    class Meta:
        model = Document
        fields = [
            "id",
            "case",
            "filename",
            "file_type",
            "status",
            "extracted_text",
            "extracted_tables",
            "extracted_structure",
            "redactions",
            "merge_structure",
            "active_review",
            "auto_accept_mode",
            "processing_issues",
        ]
        read_only_fields = [
            "id",
            "case",
            "extracted_text",
            "extracted_tables",
            "extracted_structure",
            "filename",
            "file_type",
        ]
