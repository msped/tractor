"""Scoring a model on the control set, in a worker."""

import logging
import os
import traceback

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from detection.extractors.presidio_provider import PresidioEngineProvider
from detection.extractors.spancat_extractor import extract_with_spancat
from detection.loader import load_spancat_model
from training import worker_memory
from training.models import TrainingControl

from .models import ControlDocument, Fingerprints, ModelScore
from .scoring import count_document, count_whole_process, fingerprint
from .whole_process import TextChanged, suggest

logger = logging.getLogger(__name__)

FILES_MISSING = "This model's files are missing on the server."
EMPTY_SET = "There are no control documents to score the model on."
TRAINING_LIVE = (
    "A training run was in progress when scoring was due to start. Score the "
    "model again once it finishes."
)

TEXT_CHANGED = (
    "The text of {} doesn't read the same as when it was uploaded. Delete it "
    "and upload it again."
)


class CannotScore(Exception):
    """The model can't be scored. The message says why, and is shown."""


def queue_scores(models):
    """
    Queue a score for each of *models*, to run one at a time.

    Each finishes before the next is queued. All at once, they could take
    every worker, each with a model of its own loaded, and hold up documents.
    """
    with transaction.atomic():
        scores = [ModelScore.objects.create(model=model) for model in models]
        _queue([str(score.pk) for score in scores])
    return scores


def _queue(score_ids):
    if score_ids:
        async_task("evaluation.tasks.score_model", *score_ids)


def score_new_model(model):
    """
    Queue a score for the *model* a training run has just made, if there's a
    control set to score it on.

    A problem here is logged, not raised: the run succeeded, and the model can
    still be scored from the models list.
    """
    try:
        if ControlDocument.objects.exists():
            queue_scores([model])
    except Exception:
        logger.exception("Could not queue a score for model %s.", model.pk)


def score_model(score_id, *then):
    """
    Task: score the model *score_id* was created for, record the result, and
    queue the scores in *then*.

    SpanCat is scored alone first, then in the whole detection process. It's
    loaded from that model's own folder: the manager documents are processed
    with holds the active model, which may be another.
    """
    try:
        # Only a queued score starts. django-q delivers a task again if its
        # worker was killed, and that score has been reported as failed.
        claimed = ModelScore.objects.filter(
            pk=score_id, status=ModelScore.Status.QUEUED
        ).update(status=ModelScore.Status.RUNNING, started_at=timezone.now())
        if claimed:
            _score_and_record(score_id)
    finally:
        _queue(then)


def _score_and_record(score_id):
    try:
        score = ModelScore.objects.select_related("model").get(pk=score_id)
        documents, nlp = _prepare(score)
        # Saved straight away, so a problem in the rest doesn't lose them.
        _save(score_id, **_score_trained_model(documents, nlp))
    except Exception as e:
        _save(
            score_id, status=ModelScore.Status.FAILED, error=failure_reason(e)
        )
    else:
        try:
            whole_process = _score_whole_process(documents, nlp)
        except Exception as e:
            whole_process = {"whole_process_error": failure_reason(e)}
        _save(score_id, status=ModelScore.Status.SUCCEEDED, **whole_process)
    finally:
        # Gives back the memory the scored model used.
        worker_memory.recycle_this_worker()


def _prepare(score):
    """The control documents to score *score*'s model on, and the model."""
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
    return documents, load_spancat_model(score.model.path)


def _score_trained_model(documents, nlp):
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


def _score_whole_process(documents, nlp):
    # One snapshot, so every document is checked with the same custom
    # recognizers even if one is changed meanwhile.
    snapshot = PresidioEngineProvider.get_instance().acquire_snapshot()

    def counts(document):
        # Without a data subject, their details would count as mistakes.
        if not document.data_subject_name:
            return None
        try:
            suggested, disclosed = suggest(document, nlp, snapshot)
        except TextChanged:
            raise CannotScore(TEXT_CHANGED.format(document.name)) from None
        return count_whole_process(
            document.extracted_text, document.highlights, suggested, disclosed
        )

    return {
        "whole_process_documents": [
            {
                "id": str(document.pk),
                "name": document.name,
                "counts": counts(document),
            }
            for document in documents
        ],
        "whole_process_fingerprint": Fingerprints.of(
            documents, snapshot.fingerprint
        ).whole_process,
    }


def _save(score_id, **fields):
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
