import os

from rest_framework import mixins, status, viewsets
from rest_framework.generics import (
    GenericAPIView,
    ListCreateAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from detection.extraction import text_hash
from detection.models import Model
from detection.uploads import check_docx_upload, refusal
from training.models import TrainingControl

from .documents import UnreadableDocument, read_control_document
from .models import ControlDocument, ModelScore
from .overlap import reason_not_to_control
from .serializers import ControlDocumentSerializer, ScoredModelSerializer
from .tasks import EMPTY_SET, queue_score


class ControlDocumentViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """
    Upload, list and delete the control set's documents.

    There's no update: the text and highlights are read from the file at
    upload, so a changed document is deleted and uploaded again.
    """

    permission_classes = [IsAdminUser]
    queryset = (
        ControlDocument.objects.select_related("created_by")
        .defer("extracted_text")
        .order_by("-created_at")
    )
    serializer_class = ControlDocumentSerializer

    def perform_create(self, serializer):
        uploaded_file = serializer.validated_data["original_file"]
        check_docx_upload(uploaded_file)
        try:
            text, highlights = read_control_document(uploaded_file)
        except UnreadableDocument as e:
            raise refusal(str(e)) from e
        digest = text_hash(text)
        reason = reason_not_to_control(digest)
        if reason:
            raise refusal(reason)
        serializer.save(
            created_by=self.request.user,
            text_hash=digest,
            extracted_text=text,
            highlights=highlights,
        )


class ModelListCreateView(ListCreateAPIView):
    """
    API view to list SpanCat models or create a new model entry.
    GLiNER is always active and system-managed — excluded from this list.
    SpanCat models always have an associated TrainingRun; GLiNER never does.
    """

    permission_classes = [IsAdminUser]
    queryset = Model.objects.prefetch_related("control_scores").order_by(
        "-created_at"
    )
    serializer_class = ScoredModelSerializer


class ModelDetailView(RetrieveUpdateDestroyAPIView):
    """
    API view to retrieve, update, or delete a specific model.
    """

    permission_classes = [IsAdminUser]
    queryset = Model.objects.all()
    serializer_class = ScoredModelSerializer
    lookup_field = "pk"

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.document_set.exists():
            return Response(
                {
                    "detail": "Cannot delete a model that has been used to process documents."
                },
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class ModelSetActiveView(APIView):
    """API view to set a model as active."""

    permission_classes = [IsAdminUser]

    def post(self, request, pk, *args, **kwargs):
        try:
            model = Model.objects.get(id=pk)
        except Model.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

        # Fail here rather than on the next document if the files are gone.
        if not os.path.isdir(model.path):
            return Response(
                {"detail": "This model's files are missing on the server."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Only the flag changes. Documents are processed in the worker, whose
        # model manager reads the active model from the database on each use
        # (detection/loader.py), so nothing needs loading in this process.
        model.is_active = True
        model.save(update_fields=["is_active"])
        return Response(status=status.HTTP_200_OK)


class ModelScoreView(GenericAPIView):
    """Queue a score for a model on the control set."""

    permission_classes = [IsAdminUser]
    queryset = Model.objects.all()
    serializer_class = ScoredModelSerializer

    def post(self, request, pk, *args, **kwargs):
        model = self.get_object()
        if not ControlDocument.objects.exists():
            return Response(
                {"detail": EMPTY_SET}, status=status.HTTP_400_BAD_REQUEST
            )
        # Both need the server's memory.
        if TrainingControl.get().is_running:
            return self._conflict(
                "A training run is in progress. Score the model once it "
                "finishes."
            )
        latest = model.control_scores.first()
        if latest and latest.outcome[0] in (
            ModelScore.Status.QUEUED,
            ModelScore.Status.RUNNING,
        ):
            return self._conflict("This model is already being scored.")

        queue_score(model)
        return Response(
            self.get_serializer(model).data, status=status.HTTP_202_ACCEPTED
        )

    @staticmethod
    def _conflict(reason):
        return Response({"detail": reason}, status=status.HTTP_409_CONFLICT)
