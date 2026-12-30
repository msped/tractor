import logging

from rest_framework import serializers, status, viewsets
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from cases.models import Document
from detection.extraction import text_hash
from detection.uploads import (
    check_docx_upload,
    read_highlighted_docx,
    refusal,
)
from evaluation.overlap import IN_CONTROL_SET, control_text_hashes

from .models import TrainingControl, TrainingDocument, TrainingRun
from .serializers import (
    TRAIN_MODEL_FUNC,
    ScheduleSerializer,
    TrainingDocumentSerializer,
    TrainingRunSerializer,
)

logger = logging.getLogger(__name__)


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
        serializer.save(
            created_by=self.request.user,
            text_hash=self._check_file(uploaded_file),
        )

    def perform_update(self, serializer):
        uploaded_file = serializer.validated_data.get("original_file")
        if uploaded_file is None:
            serializer.save()
            return
        # The text belonged to the file being replaced. A run reads it again.
        serializer.save(
            text_hash=self._check_file(uploaded_file), extracted_text=""
        )

    def _check_file(self, uploaded_file):
        """The hash of the file's text, having refused one that can't be used."""
        check_docx_upload(uploaded_file)
        text, _ = read_highlighted_docx(uploaded_file)
        digest = text_hash(text)
        if digest and digest in control_text_hashes():
            raise refusal(IN_CONTROL_SET)
        return digest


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
