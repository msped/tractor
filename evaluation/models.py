import uuid
from datetime import timedelta
from typing import NamedTuple

from auditlog.registry import auditlog
from django.conf import settings
from django.db import models
from django.utils import timezone

from detection.extractors.presidio_provider import recognizers_fingerprint
from detection.models import Model

from .scoring import (
    figures,
    fingerprint,
    whole_process_figures,
    whole_process_fingerprint,
)


class Fingerprints(NamedTuple):
    """What each set of figures depends on, besides the model being scored."""

    control_set: str
    whole_process: str

    @classmethod
    def of(cls, documents, recognizers):
        """
        For these control *documents*, with the custom recognizers that
        *recognizers* identifies. Both are empty for an empty set.
        """
        return cls(
            control_set=fingerprint(
                (d.extracted_text, d.highlights) for d in documents
            ),
            whole_process=whole_process_fingerprint(
                (
                    (
                        d.extracted_text,
                        d.highlights,
                        d.data_subject_name,
                        d.data_subject_dob,
                    )
                    for d in documents
                ),
                recognizers,
                settings.GLINER_MODEL,
            ),
        )


class ControlDocument(models.Model):
    """
    A document in the control set: every correct redaction is highlighted, and
    no model is ever trained on it, so models can be compared on it.

    The text and highlights are read once, at upload. To change them, delete
    the document and upload the new version. Only the data subject can be
    changed.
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
    data_subject_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Whose document it is. Blank until it's recorded.",
    )
    data_subject_dob = models.DateField(null=True, blank=True)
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
    def current_fingerprints(cls):
        """What scores depend on, as it is now. Empty with no control set."""
        return Fingerprints.of(cls.objects.all(), recognizers_fingerprint())

    def highlight_count(self, label):
        """How many highlights of *label* were read from the file."""
        return sum(1 for _, _, found in self.highlights if found == label)

    def __str__(self):
        return f"ControlDocument: {self.name}"


# The text, highlights and data subject stay on the document itself, never in
# its history.
auditlog.register(
    ControlDocument,
    exclude_fields=[
        "extracted_text",
        "highlights",
        "text_hash",
        "data_subject_name",
        "data_subject_dob",
    ],
)


class ModelScore(models.Model):
    """
    One attempt at scoring a model on the control set: the trained model on
    its own, then the whole detection process with that model in it.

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
        help_text=(
            "Identifies the control set the model was scored on. Set once "
            "the trained model's figures are saved."
        ),
    )
    whole_process_documents = models.JSONField(
        default=list,
        help_text=(
            "Each control document's id, name and raw counts for the whole "
            "detection process. The counts are null for one left out because "
            "it has no data subject. Empty until they're worked out."
        ),
    )
    whole_process_fingerprint = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text=(
            "Identifies what the whole process was scored with: the control "
            "set, its data subjects, the custom recognizers and the GLiNER "
            "model. Blank until it's scored."
        ),
    )
    whole_process_error = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Why the whole process couldn't be scored, written by the app. "
            "Never document text."
        ),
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

        A killed worker can't record what happened, so a score that has run
        for longer than a task is allowed is reported as failed. One still
        waiting gets as long as django-q takes to deliver a killed worker's
        task again: it may only be behind documents, or other scores.
        """
        if self.started_at:
            since, limit, reason = (
                self.started_at,
                settings.Q_CLUSTER["timeout"],
                self.NEVER_FINISHED,
            )
        else:
            since, limit, reason = (
                self.created_at,
                settings.Q_CLUSTER["retry"],
                self.NEVER_STARTED,
            )
        overdue = timezone.now() - since > timedelta(seconds=limit)
        if self.is_unfinished and overdue:
            return self.Status.FAILED, reason
        return self.Status(self.status), self.error

    @classmethod
    def latest_for(cls, model):
        """
        *model*'s latest attempt and its latest with the trained model's
        figures, or None.

        Those figures are saved before the whole process is scored, so an
        attempt has them even if it's still running, or never finished.
        Filtered here, not in the query, so a prefetch is used.
        """
        scores = list(model.control_scores.all())
        scored = (s for s in scores if s.fingerprint)
        return next(iter(scores), None), next(scored, None)

    @classmethod
    def is_live_for(cls, model):
        """Whether *model* is being scored, or waiting to be."""
        latest, _ = cls.latest_for(model)
        return latest is not None and latest.outcome[0] in (
            cls.Status.QUEUED,
            cls.Status.RUNNING,
        )

    @classmethod
    def is_needed_for(cls, model, current):
        """
        Whether scoring *model* would tell us anything new, with the *current*
        fingerprints. The same model always gets the same figures when they
        haven't changed.
        """
        _, scored = cls.latest_for(model)
        return not cls.is_live_for(model) and (
            scored is None
            or scored.fingerprint != current.control_set
            or scored.whole_process_fingerprint != current.whole_process
        )

    @property
    def is_unfinished(self):
        return self.status in (self.Status.QUEUED, self.Status.RUNNING)

    def by_document(self):
        """
        The figures for each document, those with the largest share missed
        first. Uses the names the documents had, so one deleted since is still
        here.
        """
        return sorted(
            (
                {
                    "id": document["id"],
                    "name": document["name"],
                    **figures([document]),
                }
                for document in self.documents
            ),
            # Nothing highlighted means nothing could be missed.
            key=lambda d: (-(d["missed"] or 0), d["name"]),
        )

    def summary(self, current):
        """The three figures, and what they were worked out from."""
        return {
            **figures(self.documents),
            "documents": len(self.documents),
            "scored_at": self.finished_at,
            "out_of_date": self.fingerprint != current.control_set,
        }

    def whole_process_state(self, current):
        """Whether the whole process's figures are current."""
        if not self.whole_process_fingerprint:
            return "missing"
        if self.whole_process_fingerprint != current.whole_process:
            return "out_of_date"
        return "current"

    def whole_process_summary(self, current):
        """
        The whole process's figures for each kind of highlight, or None with
        the reason there aren't any. The reason is empty if they're still
        being worked out, or the model was scored before there were any.
        """
        counted = [
            document["counts"]
            for document in self.whole_process_documents
            if document["counts"] is not None
        ]
        return {
            "figures": whole_process_figures(counted) if counted else None,
            "error": self.whole_process_error or self.outcome[1],
            "documents": self._whole_process_by_document(),
            "out_of_date": self.whole_process_state(current) == "out_of_date",
            "left_out": len(self.whole_process_documents) - len(counted),
        }

    def _whole_process_by_document(self):
        """
        The whole process's figures for each document, those with the largest
        share of all their highlighted text missed first. The figures are None
        for the documents left out, which come last.
        """

        def share_missed(document):
            counts = document["counts"].values()
            highlighted = sum(c["highlighted_characters"] for c in counts)
            found = sum(c["found_characters"] for c in counts)
            # Nothing highlighted means nothing could be missed.
            return 1 - found / highlighted if highlighted else 0

        def position(document):
            if document["counts"] is None:
                return (1, 0, document["name"])
            return (0, -share_missed(document), document["name"])

        return [
            {
                "id": document["id"],
                "name": document["name"],
                "figures": document["counts"]
                and whole_process_figures([document["counts"]]),
            }
            for document in sorted(self.whole_process_documents, key=position)
        ]

    def __str__(self):
        return f"ModelScore: {self.model.name} ({self.status})"
