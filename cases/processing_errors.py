"""
Why a document's processing ended in Error.

Each outcome ends its django-q task as a failure, because django-q prunes
successful Task rows but keeps failed ones, so the reason can be read back
later from the Task row under the document's processing_task_id.
"""

TIMED_OUT = "timed_out"
NO_TEXT = "no_text"
INTERRUPTED = "interrupted"
FAILED = "failed"

# The start of a ProcessingFailed's message, as django-q stores it.
_PREFIX = "Processing ended in error: "


class ProcessingFailed(Exception):
    """
    A run that ended with its document in Error for a known *reason*.
    Raised after the document is marked, so the task is recorded as failed.
    """

    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"{_PREFIX}{reason}")


# How django-q2 words its own timeout (django_q.timeout.TimeoutHandler).
_DJANGO_Q_TIMEOUT = "Task exceeded maximum timeout value"

_OUR_REASONS = (NO_TEXT, INTERRUPTED)


def processing_error(document):
    """
    Why *document* is in Error: one of TIMED_OUT, NO_TEXT, INTERRUPTED or
    FAILED. None unless it is in Error.
    """
    return processing_errors([document]).get(document.pk)


def processing_errors(documents):
    """
    Why each of *documents* that is in Error ended there, by document id.
    Their django-q Task rows are read in one query.
    """
    from django_q.models import Task

    from .models import Document

    failed = [d for d in documents if d.status == Document.Status.ERROR]
    task_ids = [d.processing_task_id for d in failed if d.processing_task_id]
    tasks = (
        Task.objects.only("success", "result").in_bulk(task_ids)
        if task_ids
        else {}
    )
    return {d.pk: _reason(tasks.get(d.processing_task_id)) for d in failed}


def _reason(task):
    """
    The reason a run ended in Error, from its django-q Task row or None.

    django-q stores a failure as "<message> : <traceback>". Only the start of
    the message is matched; the text is never passed on, because the
    traceback can hold document text.
    """
    # No row: the worker was killed before recording anything (the sweep
    # then marked it). A successful row: a late re-delivery that found the
    # document already in Error and stopped.
    if task is None or task.success:
        return INTERRUPTED

    result = task.result if isinstance(task.result, str) else ""
    if result.startswith(_DJANGO_Q_TIMEOUT):
        return TIMED_OUT
    for reason in _OUR_REASONS:
        if result.startswith(f"{_PREFIX}{reason} "):
            return reason
    return FAILED
