"""
What the Processing page lists: every document being processed now, and every
document whose latest run has ended, across all cases.

The list comes from Document rows, not django-q's tables: django-q writes a
Task row only when a task ends, prunes the successful ones, and counts time
in the queue as part of a task's duration.
"""

from django.db.models import F

from .models import Document

RUNNING = "running"
QUEUED = "queued"
WAITING = "waiting"
FINISHED = "finished"
ERROR = "error"

# Whether a document has been reviewed is a matter for its case, so ready and
# completed documents are both just finished here.
_ENDED_STATUSES = {
    FINISHED: (Document.Status.READY_FOR_REVIEW, Document.Status.COMPLETED),
    ERROR: (Document.Status.ERROR,),
}
ENDED_STATES = tuple(_ENDED_STATUSES)

# Only what a row shows. The extracted text, tables and structure are large.
_ROW_FIELDS = (
    "filename",
    "status",
    "processing_task_id",
    "processing_queued_at",
    "processing_started_at",
    "processing_finished_at",
    "case__case_reference",
)


def processing_state(document):
    """How the page shows *document*, or None if it isn't listed."""
    if document.status == Document.Status.PROCESSING:
        return RUNNING if document.processing_started_at else QUEUED
    if document.status == Document.Status.WAITING:
        return WAITING
    if document.processing_finished_at:
        for state, statuses in _ENDED_STATUSES.items():
            if document.status in statuses:
                return state
    return None


def _rows():
    return (
        Document.objects.select_related("case")
        .prefetch_related("processing_issues")
        .only(*_ROW_FIELDS)
    )


def documents_in_progress():
    """
    Running documents, longest-running first, then queued ones, then those
    waiting for a training run, each in the order they were queued.
    """
    return (
        _rows()
        .filter(
            status__in=(Document.Status.PROCESSING, Document.Status.WAITING)
        )
        .order_by(
            # Only a running document has a start time.
            F("processing_started_at").asc(nulls_last=True),
            # PROCESSING sorts before WAITING.
            "status",
            # No queued time means it was queued before that was recorded.
            F("processing_queued_at").asc(nulls_first=True),
            "uploaded_at",
        )
    )


def ended_documents(state=None):
    """
    Documents whose latest run has ended, newest first, or only those that
    ended as *state* (one of ENDED_STATES). A document processed before the
    finish time was recorded isn't listed.
    """
    states = (state,) if state else ENDED_STATES
    return (
        _rows()
        .filter(
            status__in=[s for each in states for s in _ENDED_STATUSES[each]],
            processing_finished_at__isnull=False,
        )
        # The sweep gives every document it marks the same finish time.
        .order_by("-processing_finished_at", "id")
    )
