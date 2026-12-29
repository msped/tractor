"""
Keeping the control set and the training data apart.

A model scored on a document it has learned from looks better than it is, so
no document may be in both. Two documents are the same when their text is
(see ``detection.extraction.text_hash``). A PDF copy or an edited version has
different text and isn't recognised.

The check that counts is ``control_text_hashes`` at training time, on the
text a run is about to learn from. The rest refuse an upload, so an
administrator finds out early.
"""

import logging

from cases.models import Document
from detection.extraction import text_hash
from detection.uploads import read_highlighted_docx
from training.models import TrainingDocument, TrainingRun

from .models import ControlDocument

logger = logging.getLogger(__name__)

IN_CONTROL_SET = (
    "This document is in the control set, so models can't be trained on it."
)
ALREADY_IN_CONTROL_SET = "This document is already in the control set."
UPLOADED_FOR_TRAINING = (
    "This document has been uploaded for training, so a model may have "
    "learned from it."
)
USED_FROM_A_CASE = (
    "This matches a case document that a training run has used, so a model "
    "may have learned from it."
)


def _store_missing_hashes(model, read_text):
    """Hash every *model* row that hasn't been, such as one from before hashes."""
    for row in model.objects.filter(text_hash=""):
        digest = text_hash(read_text(row))
        if digest:
            model.objects.filter(pk=row.pk).update(text_hash=digest)


def _training_document_text(document):
    """The text a run would read from *document*, or None if it can't."""
    if document.extracted_text:
        return document.extracted_text
    try:
        with document.original_file.open("rb") as stored:
            return read_highlighted_docx(stored)[0]
    except Exception as e:
        # A run can't read it either, so it can't teach a model anything.
        logger.warning(
            "Could not read training document %s: %s",
            document.pk,
            type(e).__name__,
        )
        return None


def control_text_hashes():
    """The hash of every control document's text."""
    _store_missing_hashes(ControlDocument, lambda d: d.extracted_text)
    return set(
        ControlDocument.objects.exclude(text_hash="").values_list(
            "text_hash", flat=True
        )
    )


def _used_from_a_case(digest):
    """Whether a run that trained, or is training, used this text from a case."""
    texts = (
        Document.objects.filter(
            trainingruncasedoc__training_run__status__in=[
                TrainingRun.Status.SUCCEEDED,
                TrainingRun.Status.RUNNING,
            ]
        )
        .values_list("extracted_text", flat=True)
        .order_by()
        .distinct()
    )
    return any(text_hash(text) == digest for text in texts.iterator())


def reason_not_to_control(digest):
    """Why a document with this text can't join the control set, or None."""
    if digest in control_text_hashes():
        return ALREADY_IN_CONTROL_SET
    _store_missing_hashes(TrainingDocument, _training_document_text)
    if TrainingDocument.objects.filter(text_hash=digest).exists():
        return UPLOADED_FOR_TRAINING
    if _used_from_a_case(digest):
        return USED_FROM_A_CASE
    return None
