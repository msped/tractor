import uuid
from datetime import timedelta

from auditlog.registry import auditlog
from django.conf import settings
from django.db import models
from django.utils import timezone

from detection.models import Model

from .scoring import figures, fingerprint


class ControlDocument(models.Model):
    """
    A document in the control set: every correct redaction is highlighted, and
    no model is ever trained on it, so models can be compared on it.

    The text and highlights are read once, at upload. To change a control
    document, delete it and upload the new version.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    original_file = models.FileField(upload_to="control_docs/")
    extracted_text = models.TextField()
    highlights = models.JSONField(
        default=list,
        help_text=(
            "The highlighted spans, as [start, end, label] offsets into the "
            "extracted text."
        ),
    )
    text_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "Identifies the text, to keep the document out of training. "
            "Blank until it's first needed."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Kept when the account goes: removing a person mustn't shrink the set
    # every model is scored on.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="control_docs",
        on_delete=models.SET_NULL,
        null=True,
    )

    @classmethod
    def current_fingerprint(cls):
        """Identifies the control set as it is now. Empty when there isn't one."""
        return fingerprint(
            cls.objects.values_list("extracted_text", "highlights")
        )

    def highlight_count(self, label):
        """How many highlights of *label* were read from the file."""
        return sum(1 for _, _, found in self.highlights if found == label)

    def __str__(self):
        return f"ControlDocument: {self.name}"


# The text and highlights stay on the document itself, never in its history.
auditlog.register(
    ControlDocument,
    exclude_fields=["extracted_text", "highlights", "text_hash"],
)


class ModelScore(models.Model):
    """
    One attempt at scoring a model on the control set.

    Scoring again adds another, so earlier figures are kept. Holds counts and
    document names, never document text.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    NEVER_STARTED = (
        "Scoring hasn't started yet, so the server may be busy with other "
        "documents."
    )
    NEVER_FINISHED = (
        "Scoring stopped before it finished. The server may have restarted or "
        "run out of memory."
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    model = models.ForeignKey(
        Model, related_name="control_scores", on_delete=models.CASCADE
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.QUEUED
    )
    error = models.TextField(
        blank=True,
        default="",
        help_text="Why it failed, written by the app. Never document text.",
    )
    documents = models.JSONField(
        default=list,
        help_text="Each control document's id, name and raw counts.",
    )
    fingerprint = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Identifies the control set the model was scored on.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def outcome(self):
        """
        The (status, reason) to show.

        A killed worker can't record what happened, so a score that has gone
        on for longer than a task is allowed is reported as failed.
        """
        limit = timedelta(seconds=settings.Q_CLUSTER["timeout"])
        since = self.started_at or self.created_at
        if self.is_unfinished and timezone.now() - since > limit:
            reason = (
                self.NEVER_FINISHED if self.started_at else self.NEVER_STARTED
            )
            return self.Status.FAILED, reason
        return self.Status(self.status), self.error

    @property
    def is_unfinished(self):
        return self.status in (self.Status.QUEUED, self.Status.RUNNING)

    @property
    def figures(self):
        return figures(self.documents)

    def __str__(self):
        return f"ModelScore: {self.model.name} ({self.status})"
