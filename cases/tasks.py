"""
Async task entry points for the cases app.

All django-q2 async_task() calls should reference this module so that
service functions can be renamed/moved without touching task routing strings.
"""

import logging

logger = logging.getLogger(__name__)


def _mark_error(document_id):
    from django.utils import timezone

    from .models import Document

    # A document cancelled before the run died stays cancelled.
    Document.objects.filter(
        pk=document_id, status=Document.Status.PROCESSING
    ).update(
        status=Document.Status.ERROR,
        processing_finished_at=timezone.now(),
    )


def process_document_and_create_redactions(document_id):
    from django_q.exceptions import TimeoutException

    from .processing_errors import ProcessingFailed
    from .services import process_document_and_create_redactions as _impl

    try:
        return _impl(document_id)
    except ProcessingFailed as failure:
        # Already marked ERROR; re-raised so django-q keeps the reason.
        logger.warning(
            "Processing document %s ended in error: %s",
            document_id,
            failure.reason,
        )
        raise
    except TimeoutException:
        # django-q raises its timeout as a SystemExit, which `except
        # Exception` doesn't catch. Re-raised so django-q records the run as
        # timed out (see cases.processing_errors).
        logger.error(
            "Processing document %s ran past the task time limit — marking ERROR",
            document_id,
        )
        _mark_error(document_id)
        raise
    except Exception:
        logger.exception(
            "Unhandled exception processing document %s — marking ERROR",
            document_id,
        )
        _mark_error(document_id)
        raise


def mark_stalled_processing():
    from .services import mark_stalled_processing as _impl

    return _impl()


def release_waiting_documents():
    from .services import release_waiting_documents as _impl

    return _impl()


def find_and_flag_matching_text_in_case(redaction_id):
    from .services import find_and_flag_matching_text_in_case as _impl

    return _impl(redaction_id)


def export_case_documents(case_id, review_id=None):
    from .services import export_case_documents as _impl

    return _impl(case_id, review_id=review_id)


def delete_cases_past_retention_date():
    from .services import delete_cases_past_retention_date as _impl

    return _impl()


def delete_original_files_past_threshold():
    from .services import delete_original_files_past_threshold as _impl

    return _impl()
