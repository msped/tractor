from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_q.models import OrmQ
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.generics import (
    ListAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import log_access
from .deletion import bulk_delete_refusal, delete_refusal, disclosure_refusal
from .diff import diff_disclosure, diff_export
from .ds_info_propagation import (
    propagate_term_across_case,
    summarize_propagation,
)
from .models import (
    Case,
    Document,
    DocumentExportSettings,
    ExemptionTemplate,
    Export,
    InternalReview,
    Redaction,
    RedactionContext,
    ReviewWorkflowSettings,
)
from .processing_errors import processing_errors
from .processing_list import (
    ENDED_STATES,
    documents_in_progress,
    ended_documents,
)
from .reviews import (
    ReviewError,
    abandon_review,
    complete_review,
    open_review,
)
from .serializers import (
    BulkByTextSerializer,
    BulkCaseDeleteSerializer,
    BulkRedactionUpdateSerializer,
    CaseDetailSerializer,
    CaseSerializer,
    DocumentExportSettingsSerializer,
    DocumentReviewSerializer,
    DocumentSerializer,
    ExemptionTemplateSerializer,
    ExportSerializer,
    InternalReviewSerializer,
    ProcessingDocumentSerializer,
    RedactionContextSerializer,
    RedactionSerializer,
    ReviewWorkflowSettingsSerializer,
)
from .span_merging import serialize_merge_structure


class DocumentExportSettingsView(APIView):
    """
    GET/PATCH the singleton document export settings (admin only).
    """

    permission_classes = [IsAdminUser]

    def get(self, request):
        serializer = DocumentExportSettingsSerializer(
            DocumentExportSettings.get()
        )
        return Response(serializer.data)

    def patch(self, request):
        serializer = DocumentExportSettingsSerializer(
            DocumentExportSettings.get(), data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ReviewWorkflowSettingsView(APIView):
    """
    GET/PATCH the singleton review workflow settings (admin only).
    """

    permission_classes = [IsAdminUser]

    def get(self, request):
        serializer = ReviewWorkflowSettingsSerializer(
            ReviewWorkflowSettings.get()
        )
        return Response(serializer.data)

    def patch(self, request):
        serializer = ReviewWorkflowSettingsSerializer(
            ReviewWorkflowSettings.get(), data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ExemptionTemplateListView(ListCreateAPIView):
    """
    GET: Returns all active exemption templates, the reviewer's choices for
    withholding Operational Data.
    POST: Creates a new exemption template (admin only).
    """

    serializer_class = ExemptionTemplateSerializer
    queryset = ExemptionTemplate.objects.filter(is_active=True)

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAdminUser()]
        return [IsAuthenticated()]


class ExemptionTemplateDetailView(RetrieveUpdateDestroyAPIView):
    """
    GET/PATCH/DELETE a single exemption template.

    A template that redactions are withheld under cannot be deleted, so they
    keep their basis; the refusal points the admin at deactivating it.
    """

    permission_classes = [IsAdminUser]
    serializer_class = ExemptionTemplateSerializer
    queryset = ExemptionTemplate.objects.all()

    def destroy(self, request, *args, **kwargs):
        template = self.get_object()
        in_use = template.redactions.count()
        if in_use:
            noun = "redaction" if in_use == 1 else "redactions"
            return Response(
                {
                    "detail": (
                        f'"{template.name}" is used by {in_use} {noun}, so '
                        "it can't be deleted. Deactivate it to hide it from "
                        "reviewers; existing redactions keep it."
                    ),
                    "in_use": in_use,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class CaseExportView(APIView):
    """
    Triggers the background task to generate the case export package.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, case_id, *args, **kwargs):
        case = get_object_or_404(Case, id=case_id)

        if case.export_status == Case.ExportStatus.PROCESSING:
            return Response(
                {"detail": "An export is already being generated."},
                status=status.HTTP_409_CONFLICT,
            )

        if not case.documents.exists():
            return Response(
                {"detail": "There are no documents to export."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if case.documents.exclude(status=Document.Status.COMPLETED).exists():
            return Response(
                {
                    "detail": "All documents must be marked as completed before generating a disclosure package."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        refusal = disclosure_refusal(case)
        if refusal:
            return Response(
                {"detail": refusal}, status=status.HTTP_400_BAD_REQUEST
            )

        task_id = case.start_export()

        return Response(
            {"message": "Export process started.", "task_id": task_id},
            status=status.HTTP_202_ACCEPTED,
        )


class CaseExportHistoryView(ListAPIView):
    """
    Lists every preserved disclosure export for a case, ordered by sequence.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = ExportSerializer
    pagination_class = None

    def get_queryset(self):
        case = get_object_or_404(Case, id=self.kwargs["case_id"])
        return case.exports.select_related("created_by").all()


class CaseDisclosureDiffView(APIView):
    """
    Returns the diff between the case's latest disclosure snapshot and the
    current live redaction set — the added / removed / modified redactions
    since disclosure. Responds 404 when the case has never been disclosed and
    so has no snapshot to diff against.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, case_id, *args, **kwargs):
        case = get_object_or_404(Case, id=case_id)
        diff = diff_disclosure(case)
        if diff is None:
            return Response(
                {"detail": "This case has no disclosure to diff against."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(diff)


class CaseExportDiffView(APIView):
    """
    Returns the diff between a preserved disclosure and the one before it — the
    changes that produced that disclosure. The first disclosure comes back as a
    ``baseline`` marker with empty change lists. Responds 404 when the export is
    unknown for the case, or has no snapshot to diff (a legacy disclosure).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, case_id, export_id, *args, **kwargs):
        export = get_object_or_404(Export, id=export_id, case_id=case_id)
        diff = diff_export(export)
        if diff is None:
            return Response(
                {"detail": "This disclosure has no snapshot to diff against."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(diff)


class CaseReviewView(APIView):
    """
    Opens an Internal Review on a disclosed case (idempotent: returns the
    already-open review if one exists). Available to any authenticated user.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, case_id, *args, **kwargs):
        case = get_object_or_404(Case, id=case_id)
        try:
            review = open_review(case, by=request.user)
        except ReviewError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(
            InternalReviewSerializer(review).data,
            status=status.HTTP_200_OK,
        )


class CaseReviewCloseView(APIView):
    """
    Closes a case's open Internal Review — either ``complete`` (re-export the
    amended disclosure) or ``abandon`` (roll the redactions back). Both require
    a written ``outcome`` and are available to any authenticated user.
    """

    permission_classes = [IsAuthenticated]
    _ACTIONS = {"complete": complete_review, "abandon": abandon_review}

    def post(self, request, case_id, action, *args, **kwargs):
        case = get_object_or_404(Case, id=case_id)
        review = case.reviews.filter(status=InternalReview.Status.OPEN).first()
        if review is None:
            return Response(
                {"detail": "This case has no open review to close."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            review = self._ACTIONS[action](
                review,
                outcome=request.data.get("outcome", ""),
                by=request.user,
            )
        except ReviewError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(
            InternalReviewSerializer(review).data,
            status=status.HTTP_200_OK,
        )


class CasePagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 50


class CaseListCreateView(ListCreateAPIView):
    """
    API view to list and create cases.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = CaseSerializer
    pagination_class = CasePagination
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ["case_reference", "data_subject_name"]
    ordering_fields = ["created_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = Case.objects.select_related("created_by")
        status_param = self.request.query_params.get("status")
        if status_param:
            statuses = [s.strip() for s in status_param.split(",")]
            queryset = queryset.filter(status__in=statuses)
        return queryset

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class CaseDetailView(RetrieveUpdateDestroyAPIView):
    """
    API view to retrieve, update, or delete a case.

    A delete is refused with a 409 and the reason while the case has to be
    kept (see ``cases.deletion``).
    """

    permission_classes = [IsAuthenticated]
    serializer_class = CaseDetailSerializer

    def get_queryset(self):
        return Case.objects.select_related("created_by").prefetch_related(
            Prefetch(
                "documents",
                queryset=Document.objects.prefetch_related(
                    Prefetch(
                        "redactions",
                        queryset=Redaction.objects.select_related(
                            "context", "exemption"
                        ),
                    ),
                    "processing_issues",
                ),
            )
        )

    lookup_field = "id"
    lookup_url_kwarg = "case_id"

    def perform_update(self, serializer):
        """
        Override to set the updated_by field to the current user.
        """
        serializer.save(updated_by=self.request.user)

    def destroy(self, request, *args, **kwargs):
        # Locked so a document or export can't be added after the check.
        with transaction.atomic():
            case = get_object_or_404(
                Case.objects.select_for_update(), pk=self.kwargs["case_id"]
            )
            refusal = delete_refusal(case)
            if refusal:
                return Response(
                    {"detail": refusal}, status=status.HTTP_409_CONFLICT
                )
            case.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DocumentListCreateView(ListCreateAPIView):
    """
    API view to list and create documents for a specific case.
    Handles multiple file uploads in a single request.
    """

    permission_classes = [
        IsAuthenticated,
    ]
    serializer_class = DocumentSerializer

    def get_queryset(self):
        return Document.objects.filter(
            case_id=self.kwargs["case_id"]
        ).prefetch_related(
            Prefetch(
                "redactions",
                queryset=Redaction.objects.select_related(
                    "context", "exemption"
                ),
            ),
            "processing_issues",
        )

    def create(self, request, *args, **kwargs):
        """
        frontend should send files under the 'original_file'
        key in a multipart/form-data request.
        """
        case_id = self.kwargs.get("case_id")
        case = get_object_or_404(Case, pk=case_id)

        files = request.FILES.getlist("original_file")
        if not files:
            return Response(
                {"detail": "No files were provided in the request."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        documents_data = [{"case": case.pk, "original_file": f} for f in files]
        serializer = self.get_serializer(data=documents_data, many=True)
        if serializer.is_valid(raise_exception=True):
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class DocumentDetailView(RetrieveUpdateDestroyAPIView):
    """
    API view to retrieve, update, or delete a document.
    """

    permission_classes = [IsAuthenticated]
    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    lookup_field = "id"
    lookup_url_kwarg = "document_id"


class DocumentResubmitView(APIView):
    """
    API view to resubmit a document for processing.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, document_id, *args, **kwargs):
        document = get_object_or_404(Document, id=document_id)
        if document.status in [
            Document.Status.ERROR,
            Document.Status.READY_FOR_REVIEW,
            Document.Status.UNPROCESSED,
        ]:
            # Delete existing redactions to avoid duplicates
            document.redactions.all().delete()
            document.start_processing()
            return Response(status=status.HTTP_200_OK)
        return Response(status=status.HTTP_400_BAD_REQUEST)


class DocumentCancelProcessingView(APIView):
    """
    API view to cancel a document that is processing or waiting for a
    training run. Either way it becomes Unprocessed, so a waiting document
    is not started when the run ends.
    """

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, document_id, *args, **kwargs):
        # The row lock orders this against a running task's writes, which
        # take the same lock and then find the document is no longer theirs.
        document = get_object_or_404(
            Document.objects.select_for_update(), id=document_id
        )
        if document.status not in (
            Document.Status.PROCESSING,
            Document.Status.WAITING,
        ):
            return Response(
                {
                    "detail": "Document is not processing or waiting for training."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Remove from the queue. OrmQ.key is the cluster name, not the task
        # id, so the queued task has to be found via its decoded payload.
        # A task the worker has already started is not in the queue; clearing
        # processing_task_id below is what makes it discard its results.
        if document.processing_task_id:
            for queued in OrmQ.objects.all():
                if queued.task_id() == document.processing_task_id:
                    queued.delete()
                    break
        document.redactions.all().delete()
        document.processing_issues.all().delete()
        document.extracted_text = None
        document.extracted_tables = []
        document.extracted_structure = None
        document.status = Document.Status.UNPROCESSED
        document.processing_task_id = None
        document.save(
            update_fields=[
                "status",
                "processing_task_id",
                "extracted_text",
                "extracted_tables",
                "extracted_structure",
            ]
        )
        return Response(status=status.HTTP_200_OK)


class ProcessingInProgressView(ListAPIView):
    """
    Every document running, queued or waiting for a training run, across all
    cases. Not paginated.
    """

    permission_classes = [IsAdminUser]
    serializer_class = ProcessingDocumentSerializer
    pagination_class = None

    def get_queryset(self):
        return documents_in_progress()

    def get_serializer_context(self):
        # Nothing in progress is in Error.
        return {**super().get_serializer_context(), "processing_errors": {}}


class ProcessingEndedPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class ProcessingEndedView(ListAPIView):
    """
    Documents whose latest processing run has ended, across all cases, newest
    first. ``?state=finished`` or ``?state=error`` gives only those.
    """

    permission_classes = [IsAdminUser]
    serializer_class = ProcessingDocumentSerializer
    pagination_class = ProcessingEndedPagination

    def get_queryset(self):
        state = self.request.query_params.get("state") or None
        if state is not None and state not in ENDED_STATES:
            raise ValidationError(
                {"state": f"Must be one of: {', '.join(ENDED_STATES)}."}
            )
        return ended_documents(state)

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        serializer = self.get_serializer_class()(
            page,
            many=True,
            context={
                **self.get_serializer_context(),
                "processing_errors": processing_errors(page),
            },
        )
        return self.get_paginated_response(serializer.data)


class DocumentReviewView(RetrieveAPIView):
    """
    API view to review a document. Each read is audited as a view of the
    document: this is the endpoint both the review and view pages load.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = DocumentReviewSerializer
    lookup_field = "id"
    lookup_url_kwarg = "document_id"

    def get_queryset(self):
        return Document.objects.prefetch_related(
            Prefetch(
                "redactions",
                queryset=Redaction.objects.select_related(
                    "context", "exemption"
                ),
            ),
            "processing_issues",
        )

    def retrieve(self, request, *args, **kwargs):
        document = self.get_object()
        log_access(document, "view", request.user)
        return Response(self.get_serializer(document).data)


class RedactionListCreateView(ListCreateAPIView):
    """
    API view to list and create redactions for a specific document.

    `GET ?include=merge_structure` wraps the list in an envelope that also
    carries the document's review merge pairs, so the client can revalidate
    its merge display after span geometry changes without refetching the
    full review payload.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = RedactionSerializer
    lookup_field = "document"
    lookup_url_kwarg = "document_id"

    def get_queryset(self):
        return Redaction.objects.filter(
            document_id=self.kwargs["document_id"]
        ).select_related("context", "exemption")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        if request.query_params.get("include") == "merge_structure":
            response.data = {
                "redactions": response.data,
                "merge_structure": serialize_merge_structure(
                    self.get_queryset()
                ),
            }
        return response


class RedactionDetailView(RetrieveUpdateDestroyAPIView):
    """
    API view to retrieve, update, or delete a redaction.
    """

    permission_classes = [IsAuthenticated]
    queryset = Redaction.objects.all()
    serializer_class = RedactionSerializer
    lookup_field = "id"
    lookup_url_kwarg = "pk"


class RedactionPropagationView(APIView):
    """
    Preview and apply DS_INFO propagation for a single redaction.

    During an Internal Review the automatic case-wide propagation is
    suppressed (see :func:`cases.signals.redaction_post_save`); the reviewer
    instead ``GET``s the affected-documents preview and, once satisfied,
    ``POST``s to apply it. Applying runs as a DS_INFO_PROPAGATION system write,
    which is exempt from the post-disclosure lock.
    """

    permission_classes = [IsAuthenticated]

    def _get_ds_info_redaction(self, redaction_id):
        redaction = get_object_or_404(
            Redaction.objects.select_related("document__case"),
            id=redaction_id,
        )
        if redaction.redaction_type != Redaction.RedactionType.DS_INFORMATION:
            return None
        return redaction

    def get(self, request, redaction_id, *args, **kwargs):
        redaction = self._get_ds_info_redaction(redaction_id)
        if redaction is None:
            return Response(
                {"detail": "Redaction is not data-subject information."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(summarize_propagation(redaction))

    def post(self, request, redaction_id, *args, **kwargs):
        redaction = self._get_ds_info_redaction(redaction_id)
        if redaction is None:
            return Response(
                {"detail": "Redaction is not data-subject information."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Summarise before applying so the response reports what was flagged.
        summary = summarize_propagation(redaction)
        propagate_term_across_case(redaction)
        return Response(summary, status=status.HTTP_200_OK)


class BulkRedactionUpdateView(APIView):
    """
    API view to bulk update multiple redactions for a document at once.
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, document_id):
        serializer = BulkRedactionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data["ids"]
        is_accepted = serializer.validated_data["is_accepted"]
        rejected = serializer.validated_data["rejected"]
        exemption = serializer.validated_data["exemption"]

        target_qs = Redaction.objects.filter(
            document_id=document_id,
            id__in=ids,
        )
        if (
            exemption is not None
            and target_qs.exclude(
                redaction_type=Redaction.RedactionType.OPERATIONAL_DATA
            ).exists()
        ):
            return Response(
                {"exemption": ["Only Operational Data can be exempted."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if is_accepted:
            target_qs.accept(by=Redaction.DecidedBy.HUMAN, exemption=exemption)
        elif rejected:
            target_qs.reject(by=Redaction.DecidedBy.HUMAN)
        else:
            # A non-accept without the reject flag withdraws the decision.
            target_qs.reset()

        updated = Redaction.objects.filter(
            id__in=ids, document_id=document_id
        ).select_related("context", "exemption")
        serializer = RedactionSerializer(updated, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class RedactionContextView(APIView):
    """
    API view to get, create, or update the context for a specific redaction.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = RedactionContextSerializer

    def post(self, request, redaction_id, *args, **kwargs):
        redaction = get_object_or_404(Redaction, pk=redaction_id)
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Use update_or_create to handle both creation of a new context
        # and update of an existing one.
        context, created = RedactionContext.objects.update_or_create(
            redaction=redaction,
            defaults={"text": serializer.validated_data["text"]},
        )

        status_code = (
            status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
        return Response(
            self.serializer_class(context).data, status=status_code
        )

    def delete(self, request, redaction_id, *args, **kwargs):
        context = get_object_or_404(RedactionContext, pk=redaction_id)
        context.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BulkByTextRedactionView(APIView):
    """
    Mark all PENDING redactions matching a given text and redaction_type
    across every document in a case as ACCEPTED or REJECTED in a single
    atomic operation. Returns the count of updated redactions.

    A redaction is PENDING when no decision has been recorded for it
    (decided_by is null).
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, case_id):
        serializer = BulkByTextSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        pending_qs = Redaction.objects.filter(
            document__case_id=case_id,
            text=data["text"],
            redaction_type=data["redaction_type"],
        ).pending()

        with transaction.atomic():
            if data["status"] == BulkByTextSerializer.STATUS_ACCEPTED:
                count = pending_qs.accept(by=Redaction.DecidedBy.HUMAN)
            else:
                count = pending_qs.reject(by=Redaction.DecidedBy.HUMAN)

        return Response({"updated": count}, status=status.HTTP_200_OK)


class RetentionSettingsView(APIView):
    """
    GET /api/cases/settings/retention
    Returns retention configuration and two lists of disclosed cases:
    - past: retention_review_date < today
    - upcoming: retention_review_date within RETENTION_WARNING_DAYS days
    """

    permission_classes = [IsAdminUser]

    def get(self, request):
        today = timezone.now().date()
        warning_days = getattr(settings, "RETENTION_WARNING_DAYS", 30)
        cutoff = today + timedelta(days=warning_days)

        disclosed = Case.objects.filter(exports__isnull=False).distinct()
        past_qs = disclosed.filter(retention_review_date__lt=today)
        upcoming_qs = disclosed.filter(
            retention_review_date__gte=today,
            retention_review_date__lte=cutoff,
        )

        return Response(
            {
                "auto_case_deletion_enabled": getattr(
                    settings, "AUTO_CASE_DELETION_ENABLED", True
                ),
                "retention_warning_days": warning_days,
                "past": CaseSerializer(past_qs, many=True).data,
                "upcoming": CaseSerializer(upcoming_qs, many=True).data,
            }
        )


class BulkCaseDeleteView(APIView):
    """
    POST /api/cases/retention/bulk-delete
    Deletes a list of cases by ID. Admin only. Refused with a 409, deleting
    none of them, if any was never disclosed or is before its retention date.
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        serializer = BulkCaseDeleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data["ids"]

        with transaction.atomic():
            cases = list(Case.objects.select_for_update().filter(id__in=ids))
            refusal = bulk_delete_refusal(cases)
            if refusal:
                return Response(
                    {"detail": refusal}, status=status.HTTP_409_CONFLICT
                )
            for case in cases:
                case.delete()

        return Response({"deleted": len(cases)}, status=status.HTTP_200_OK)
