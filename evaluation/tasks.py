"""Scoring a model on the control set, in a worker."""

import logging
import os
import traceback

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from detection.extractors.spancat_extractor import extract_with_spancat
from detection.loader import load_spancat_model
from training import worker_memory
from training.models import TrainingControl

from .models import ControlDocument, ModelScore
from .scoring import count_document, fingerprint

logger = logging.getLogger(__name__)

FILES_MISSING = "This model's files are missing on the server."
EMPTY_SET = "There are no control documents to score the model on."
TRAINING_LIVE = (
    "A training run was in progress when scoring was due to start. Score the "
    "model again once it finishes."
)


class CannotScore(Exception):
    """The model can't be scored. The message says why, and is shown."""


def queue_score(model):
    """Queue a score for *model*. Returns its ModelScore."""
    with transaction.atomic():
        score = ModelScore.objects.create(model=model)
        async_task("evaluation.tasks.score_model", str(score.pk))
    return score


def score_model(score_id):
    """
    Task: score the model *score_id* was created for, and record the result.

    Runs SpanCat alone, loaded from that model's own folder: the manager
    documents are processed with holds the active model, which may be another.
    """
    # Only a queued score starts. django-q delivers a task again if its worker
    # was killed, and that score has already been reported as failed.
    claimed = ModelScore.objects.filter(
        pk=score_id, status=ModelScore.Status.QUEUED
    ).update(status=ModelScore.Status.RUNNING, started_at=timezone.now())
    if not claimed:
        return

    try:
        result = _score(
            ModelScore.objects.select_related("model").get(pk=score_id)
        )
    except Exception as e:
        _finish(
            score_id, status=ModelScore.Status.FAILED, error=failure_reason(e)
        )
    else:
        _finish(score_id, status=ModelScore.Status.SUCCEEDED, **result)
    finally:
        # Gives back the memory the scored model used.
        worker_memory.recycle_this_worker()


def _score(score):
    if TrainingControl.get().is_running:
        raise CannotScore(TRAINING_LIVE)
    # Read once, so the fingerprint is of exactly the documents scored even if
    # one is added or deleted meanwhile.
    documents = list(ControlDocument.objects.order_by("name", "pk"))
    if not documents:
        raise CannotScore(EMPTY_SET)
    if not os.path.isdir(score.model.path):
        raise CannotScore(FILES_MISSING)

    # This worker restarts afterwards, so the models it holds for processing
    # documents would only take up memory.
    worker_memory.unload_cached_models()
    nlp = load_spancat_model(score.model.path)
    return {
        "documents": [
            {
                "id": str(document.pk),
                "name": document.name,
                **count_document(
                    document.extracted_text,
                    document.highlights,
                    extract_with_spancat(nlp, document.extracted_text),
                ),
            }
            for document in documents
        ],
        "fingerprint": fingerprint(
            (document.extracted_text, document.highlights)
            for document in documents
        ),
    }


def _finish(score_id, **fields):
    # update(), so a score deleted with its model while it ran stays deleted.
    ModelScore.objects.filter(pk=score_id).update(
        finished_at=timezone.now(), **fields
    )


def failure_reason(exc):
    """
    What to tell an administrator about the exception that ended a score.

    Never ``str(exc)``, which can quote a control document. For the same
    reason the log gets the exception's type and where it was raised, and the
    exception isn't raised again: django-q would store its message.
    """
    if isinstance(exc, CannotScore):
        return str(exc)
    logger.error(
        "Scoring a model failed with %s:\n%s",
        type(exc).__name__,
        "".join(traceback.format_tb(exc.__traceback__)),
    )
    # The GPU's out-of-memory error is PyTorch's own, not a MemoryError.
    if (
        isinstance(exc, MemoryError)
        or type(exc).__name__ == "OutOfMemoryError"
    ):
        return "Ran out of memory."
    return (
        f"Scoring failed with an unexpected error ({type(exc).__name__}). "
        "The worker log has the details."
    )
