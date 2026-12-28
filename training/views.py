import io
import logging
import multiprocessing
import os
import re
import zipfile

import filetype
from rest_framework import serializers, status, viewsets
from rest_framework.generics import (
    ListCreateAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from cases.models import Document

from .models import (
    CustomRecognizer,
    LLMPromptSettings,
    Model,
    TrainingControl,
    TrainingDocument,
    TrainingRun,
)
from .serializers import (
    TRAIN_MODEL_FUNC,
    CustomRecognizerSerializer,
    LLMPromptSettingsSerializer,
    ModelSerializer,
    ScheduleSerializer,
    TrainingDocumentSerializer,
    TrainingRunSerializer,
)

logger = logging.getLogger(__name__)

_MAX_SAMPLE_TEXT_LENGTH = 10_000


def _regex_worker(pattern_str, sample_text, queue):
    compiled = re.compile(pattern_str)
    matches = [
        {"start": m.start(), "end": m.end(), "text": m.group()}
        for m in compiled.finditer(sample_text)
    ]
    queue.put(matches)


class CustomRecognizerListCreateView(ListCreateAPIView):
    """List all custom recognizers or create a new one (admin only)."""

    permission_classes = [IsAdminUser]
    queryset = CustomRecognizer.objects.prefetch_related(
        "patterns", "deny_list"
    )
    serializer_class = CustomRecognizerSerializer


class CustomRecognizerDetailView(RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete a custom recognizer (admin only)."""

    permission_classes = [IsAdminUser]
    queryset = CustomRecognizer.objects.prefetch_related(
        "patterns", "deny_list"
    )
    serializer_class = CustomRecognizerSerializer


class ValidateRegexView(APIView):
    """
    Validate a regex pattern against sample text without saving anything
    (admin only).
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        pattern = request.data.get("pattern", "")
        sample_text = request.data.get("sample_text", "")
        if not pattern:
            return Response(
                {"error": "pattern is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(sample_text) > _MAX_SAMPLE_TEXT_LENGTH:
            return Response(
                {
                    "valid": False,
                    "error": f"sample_text exceeds {_MAX_SAMPLE_TEXT_LENGTH} character limit",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            re.compile(pattern)
        except re.error as exc:
            return Response(
                {"valid": False, "error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queue = multiprocessing.Queue()
        p = multiprocessing.Process(
            target=_regex_worker, args=(pattern, sample_text, queue)
        )
        p.start()
        p.join(timeout=5)
        if p.is_alive():
            p.kill()
            p.join()
            return Response(
                {
                    "valid": False,
                    "error": "Regex timed out — pattern is too complex",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        matches = queue.get() if not queue.empty() else []
        return Response({"valid": True, "matches": matches})


class LLMPromptSettingsView(APIView):
    """GET/PATCH the singleton LLM system prompt (admin only)."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        return Response(
            LLMPromptSettingsSerializer(LLMPromptSettings.get()).data
        )

    def patch(self, request):
        serializer = LLMPromptSettingsSerializer(
            LLMPromptSettings.get(), data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ModelListCreateView(ListCreateAPIView):
    """
    API view to list SpanCat models or create a new model entry.
    GLiNER is always active and system-managed — excluded from this list.
    SpanCat models always have an associated TrainingRun; GLiNER never does.
    """

    permission_classes = [IsAdminUser]
    queryset = Model.objects.all().order_by("-created_at")
    serializer_class = ModelSerializer


class ModelDetailView(RetrieveUpdateDestroyAPIView):
    """
    API view to retrieve, update, or delete a specific model.
    """

    permission_classes = [IsAdminUser]
    queryset = Model.objects.all()
    serializer_class = ModelSerializer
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
        # (training/loader.py), so nothing needs loading in this process.
        model.is_active = True
        model.save(update_fields=["is_active"])
        return Response(status=status.HTTP_200_OK)


class TrainingDocumentViewSet(viewsets.ModelViewSet):
    """
    API endpoint for managing training documents.
    Supports uploading, listing, and deleting documents.
    """

    permission_classes = [IsAdminUser]
    queryset = TrainingDocument.objects.filter(processed=False).order_by(
        "-created_at"
    )
    serializer_class = TrainingDocumentSerializer

    def perform_create(self, serializer):
        uploaded_file = self.request.FILES.get("original_file")
        if uploaded_file is None:
            raise serializers.ValidationError(
                "No file was provided in the request."
            )
        if not uploaded_file.name.lower().endswith(".docx"):
            raise serializers.ValidationError(
                "Only .docx files are supported."
            )
        header = uploaded_file.read(261)
        uploaded_file.seek(0)
        kind = filetype.guess(header)
        if kind is None or kind.mime != "application/zip":
            raise serializers.ValidationError(
                "File content does not match a valid .docx file."
            )
        content = uploaded_file.read()
        uploaded_file.seek(0)
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise serializers.ValidationError(
                "Only .docx files are supported."
            )
        serializer.save(created_by=self.request.user)


class TrainingScheduleViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdminUser]
    serializer_class = ScheduleSerializer

    def get_queryset(self):
        from django_q.models import Schedule

        return Schedule.objects.filter(func=TRAIN_MODEL_FUNC)


class RunManualTrainingView(APIView):
    """
    Trigger training on unprocessed TrainingDocument objects.
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        docs = TrainingDocument.objects.filter(processed=False)
        if not docs.exists():
            return Response(
                {"detail": "No unprocessed training documents found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from django_q.tasks import async_task

        async_task(
            "training.tasks.train_model",
            source="training_docs",
            user=request.user,
            timeout=7200,
        )

        return Response(
            {"status": "training started", "documents": docs.count()},
            status=status.HTTP_202_ACCEPTED,
        )


class TrainingRunViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint for viewing training runs.
    """

    permission_classes = [IsAdminUser]
    queryset = (
        TrainingRun.objects.all()
        .select_related("model")
        .order_by("-created_at")
    )
    serializer_class = TrainingRunSerializer


class TrainingStatusView(APIView):
    """Whether a training run is in progress, queued, or abandoned.

    "Running" comes from the run's own heartbeat rather than from the task
    queue. The queue was the wrong source: when django-q reaped a task at its
    timeout the queue entry disappeared while the process carried on
    training, so the UI showed nothing running and offered no way to stop it.
    A run that is still working says so; one that died stops saying so.

    Queued-but-not-started is reported too, so the banner appears between
    pressing the button and the worker picking the job up.
    """

    permission_classes = [IsAdminUser]

    def get(self, request):
        from .tasks import abandoned_queue_entries, training_queue_entries

        control = TrainingControl.get()
        entries = training_queue_entries()
        # A run that died leaves its row in the queue until it is cleared
        # up; it isn't a run waiting to start.
        abandoned = abandoned_queue_entries(control, entries)
        queued = len(entries) > len(abandoned)
        # A live run doesn't begin training until documents already being
        # processed finish, and none can start while it is live, so a count
        # above zero means it is still waiting for them.
        waiting_for = (
            Document.being_processed().count() if control.is_running else 0
        )
        # So the banner can tell how the run it was watching ended from the
        # same response that says it has.
        latest = (
            TrainingRun.objects.order_by("-created_at")
            .values("id", "status", "error")
            .first()
        )
        return Response(
            {
                "is_running": control.is_running or queued,
                "stop_requested": control.cancel_requested,
                "started_at": control.started_at,
                "is_stale": control.is_stale,
                "waiting_for_documents": waiting_for,
                "latest_run": latest,
            }
        )


class TrainingWindowView(APIView):
    """Whether document processing is held for a training run.

    For the case page's banner, so any signed-in user can read it; the
    training status above stays admin-only. Open exactly when processing is
    held: a live run, not a queued or abandoned one.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"is_open": TrainingControl.holds_processing()})


class StopTrainingView(APIView):
    """Ask an in-progress or queued training run to stop.

    Two cases, both covered:

    * **Queued but not started** — the broker entry is removed, so no worker
      ever picks it up.
    * **Already running** — the stop flag is raised and the training loop
      unwinds at its next checkpoint, within seconds rather than at the end
      of an epoch. It discards its half-trained model directory on the way
      out; killing the worker instead would leave that behind, which is
      where the orphaned model directories come from.

    The currently active model is never touched, so stopping is always safe:
    it leaves the system exactly as it was before the run began.
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        from django_q.models import OrmQ

        queued = [
            q
            for q in OrmQ.objects.all()
            if q.func() == "training.tasks.train_model"
        ]
        dequeued = len(queued)
        if dequeued:
            OrmQ.objects.filter(pk__in=[q.pk for q in queued]).delete()

        control = TrainingControl.get()
        control.cancel_requested = True
        control.save(update_fields=["cancel_requested"])

        # Logged here as well as in the worker: the worker only speaks when
        # the loop next checks the flag, so without this the console says
        # nothing at the moment the stop is actually asked for.
        logger.info(
            "Training stop requested by %s (%s queued run(s) removed). "
            "Any run in progress will abandon itself at its next checkpoint.",
            getattr(request.user, "username", "unknown"),
            dequeued,
        )

        return Response(
            {
                "status": "stop requested",
                "dequeued": dequeued,
            },
            status=status.HTTP_202_ACCEPTED,
        )
