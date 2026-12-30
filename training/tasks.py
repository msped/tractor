import errno
import logging
import os
import random
import shutil
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from cases.models import Document
from detection.extraction import (
    HIGHLIGHT_COLOR_TO_LABEL,
    extract_annotated_text,
    text_hash,
)
from detection.models import Model
from evaluation.overlap import control_text_hashes
from evaluation.tasks import score_new_model

from . import worker_memory
from .models import (
    TrainingDocument,
    TrainingRun,
    TrainingRunCaseDoc,
    TrainingRunTrainingDoc,
)
from .spancat import (
    CUSTOM_NER_LABELS,
    DEFAULT_MAX_SPAN_TOKENS,
    TrainingStopped,
    build_pipeline,
    prepare_examples,
    run_training_loop,
    trim_spans,
)

logger = logging.getLogger(__name__)

# Re-exported so the names this module has always offered keep working, and so
# that what belongs to training itself stays in one place.
__all__ = [
    "CUSTOM_NER_LABELS",
    "TrainingStopped",
    "collect_training_data_detailed",
    "train_model",
]

# Case redactions: only OP_DATA feeds SpanCat training. PII redactions are excluded
# because they originate from GLiNER suggestions which may be incorrect, and training
# on them would cause SpanCat to learn and reinforce those mistakes.
REDACTION_TYPE_TO_ENTITY_LABEL = {
    "OP_DATA": "OPERATIONAL",
}

# A run that collects fewer examples than this is skipped.
MIN_TRAINING_EXAMPLES = 75

# Kept under its old name: the extraction parity tests and this module's own
# collector both reach for it, and it reads as part of collecting a corpus.
_trim_spans = trim_spans


def collect_training_data_detailed(source="both"):
    """Collect labelled training examples from training documents and/or accepted case redactions.

    A document that's also in the control set is left out: a model scored on
    text it has learned from would look better than it is.
    """
    control_hashes = control_text_hashes()
    left_out = 0
    train_data = []
    training_docs_used = []
    case_docs_used = []

    if source in ("training_docs", "both"):
        # Get ALL training documents for cumulative training
        training_docs = TrainingDocument.objects.all()
        for tdoc in training_docs:
            try:
                full_text, spans = extract_annotated_text(
                    tdoc.original_file.path, HIGHLIGHT_COLOR_TO_LABEL
                )
                if not full_text:
                    continue
                if text_hash(full_text) in control_hashes:
                    left_out += 1
                    continue

                entities = _trim_spans(spans, full_text)

                if entities:
                    tdoc.extracted_text = full_text
                    tdoc.save(update_fields=["extracted_text"])
                    train_data.append((full_text, {"entities": entities}))
                    training_docs_used.append(tdoc)
            except Exception as e:
                logger.error(
                    "Could not process training doc %s: %s", tdoc.name, e
                )

    if source in ("redactions", "both"):
        completed_docs = Document.objects.filter(
            status=Document.Status.COMPLETED
        ).order_by("-uploaded_at")[:500]
        for doc in completed_docs:
            text = doc.extracted_text
            if not text:
                continue
            if text_hash(text) in control_hashes:
                left_out += 1
                continue

            entities = []
            for redaction in doc.redactions.trainable():
                label = REDACTION_TYPE_TO_ENTITY_LABEL.get(
                    redaction.redaction_type
                )
                if label:
                    entities.append(
                        (
                            redaction.start_char,
                            redaction.end_char,
                            label,
                        )
                    )
            if entities:
                train_data.append((text, {"entities": entities}))
                case_docs_used.append(doc)

    if left_out:
        logger.info(
            "Left %d document(s) out of training: they match a control "
            "document.",
            left_out,
        )

    return train_data, training_docs_used, case_docs_used


def _build_spancat_pipeline():
    """Build the SpanCat pipeline at the ceiling this deployment is configured for."""
    return build_pipeline(
        getattr(settings, "SPANCAT_MAX_SPAN_TOKENS", DEFAULT_MAX_SPAN_TOKENS)
    )


def _stop_requested():
    """Whether someone has asked this run to stop (see TrainingControl)."""
    from .models import TrainingControl

    return TrainingControl.objects.filter(pk=1, cancel_requested=True).exists()


# How often a run reports that it is still alive. Frequent enough that an
# abandoned run is noticed quickly, rare enough that the write is irrelevant
# beside the training itself.
_HEARTBEAT_EVERY = timedelta(seconds=30)
_last_heartbeat = None


def _beat():
    """Record that this run is still going, at most once per interval."""
    global _last_heartbeat
    from .models import TrainingControl

    now = timezone.now()
    if _last_heartbeat and now - _last_heartbeat < _HEARTBEAT_EVERY:
        return
    _last_heartbeat = now
    TrainingControl.objects.filter(pk=1).update(heartbeat_at=now)


def _claim_run():
    """
    Mark a run as started, refusing if one is already going.

    Returns the TrainingControl row, or None when another run holds it. Two
    concurrent trainings would simply double the machine's load for no
    benefit, and this used to be possible because the old guard looked at
    django-q Task rows, which only exist once a task has finished.
    """
    global _last_heartbeat
    from .models import TrainingControl

    control = TrainingControl.get()
    if control.is_running:
        print(
            f"A training run is already in progress (pid {control.pid}, "
            f"started {control.started_at}). Aborting."
        )
        return None

    if control.is_stale:
        print(
            f"Replacing an abandoned run (pid {control.pid}, last seen "
            f"{control.heartbeat_at})."
        )

    # Before the claim overwrites the dead run's heartbeat, which is when it
    # died, and before this run's row exists.
    close_abandoned_runs()

    now = timezone.now()
    _last_heartbeat = now
    control.cancel_requested = False
    control.started_at = now
    control.heartbeat_at = now
    control.pid = os.getpid()
    control.save(
        update_fields=[
            "cancel_requested",
            "started_at",
            "heartbeat_at",
            "pid",
        ]
    )
    return control


def _release_run():
    """Clear the running marker. Safe to call however the run ended."""
    global _last_heartbeat
    from .models import TrainingControl

    _last_heartbeat = None
    TrainingControl.objects.filter(pk=1).update(
        cancel_requested=False,
        started_at=None,
        heartbeat_at=None,
        pid=None,
    )


def _abort_if_stopped(stage):
    """Give up the run if a stop has been asked for by the time *stage* begins.

    Doubles as the heartbeat: these are the points a run passes through
    regularly, so reporting life here costs nothing extra and means a run
    that stops checking in really has stopped working.
    """
    _beat()
    if _stop_requested():
        raise TrainingStopped(stage)


# Tokens ending in one of these close a clause or sentence, and so make a
# natural place to divide an over-long annotation. Semicolons matter as much
# as full stops here: this material is written as semicolon-delimited lists
# ("description provided; CCTV suggestions logged") at least as often as prose.
def _prepare_examples(nlp, train_data, max_tokens=None):
    """Convert collected training data into Examples, reporting what it found.

    The counts are worth printing rather than discarding: a sudden rise in
    dropped annotations means the extraction and the stored offsets have
    drifted apart, and the number divided at the ceiling says how much of the
    corpus the ceiling was too low for.
    """
    examples, stats = prepare_examples(
        nlp, train_data, max_tokens, should_stop=_abort_if_stopped
    )

    if stats.total > 0:
        print(
            f"Entity alignment: {stats.kept}/{stats.total} kept, "
            f"{stats.dropped} dropped"
        )
    if stats.split:
        print(
            f"Long annotations divided at clause boundaries: "
            f"{stats.split} spans over {max_tokens} tokens became "
            f"{stats.pieces} learnable pieces"
        )

    return examples


def _run_training_loop(nlp, train_examples, dev_examples, output_dir):
    """Train the SpanCat model, reporting each epoch and honouring a stop request.

    Raises TrainingStopped if a stop is requested; the caller discards the
    output directory, since a half-trained model is not worth keeping and
    registering one nobody chose to make would be worse.
    """
    best_scores, _history = run_training_loop(
        nlp,
        train_examples,
        dev_examples,
        output_dir,
        should_stop=_abort_if_stopped,
        on_epoch=print,
    )
    return best_scores


def failure_reason(exc):
    """What to tell an administrator about the exception that ended a run.

    Written by the app, never ``str(exc)``: spaCy's alignment errors quote
    document text, and TrainingRun is in the audit log, so the exception's
    own message could put case data in both. The worker log keeps the
    traceback.
    """
    if isinstance(exc, MemoryError):
        return "Ran out of memory."
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "The server ran out of disk space."
    return (
        f"Training failed with an unexpected error ({type(exc).__name__}). "
        "The worker log has the details."
    )


def _record_failure(run, exc):
    """Mark *run* failed without letting a failure here hide *exc*."""
    try:
        run.finish(TrainingRun.Status.FAILED, failure_reason(exc))
    except Exception:
        logger.exception("Could not record training run %s as failed.", run.pk)


def train_model(source="redactions", user=None):
    """Train a new SpanCat model from collected redaction data and save it to nlp_models/.

    Claims the single training slot for the duration, so a second run cannot
    start alongside this one and double the machine's load, and so the run
    stays visible and stoppable from the UI for as long as it lasts.

    Every run that claims the slot gets a TrainingRun row, and the row says
    how it ended. The outcome is written before the slot is released, so a
    row is only left ``running`` by a run that was killed outright.
    """
    if _claim_run() is None:
        return

    run = None
    try:
        run = TrainingRun.objects.create(
            source=source, status=TrainingRun.Status.RUNNING
        )
        try:
            _wait_for_running_documents()
            worker_memory.free_memory_for_training(_abort_if_stopped)
            _train_model_inner(run)
        except TrainingStopped as stop:
            print(
                f"Training stopped on request ({stop}). No model was registered."
            )
            run.finish(TrainingRun.Status.STOPPED)
        except Exception as exc:
            _record_failure(run, exc)
            raise
    finally:
        # Whatever happened — finished, stopped, or raised — the slot is
        # given back. Only an outright kill can leave it held, and that is
        # precisely the case the stale heartbeat is there to reveal.
        _release_run()
        _release_held_documents()
        # After the release, or the score would find a run in progress, and
        # after the documents, which people are waiting for.
        if run is not None and run.status == TrainingRun.Status.SUCCEEDED:
            score_new_model(run.model)
        # This worker restarts once the task returns, handing back what is
        # left of the training peak instead of holding it until a redeploy.
        worker_memory.recycle_this_worker()


_TRAIN_MODEL = "training.tasks.train_model"


def training_queue_entries():
    """django-q queue rows for training runs, including ones in progress.

    A worker's pusher locks a row when it takes the task, until pickup plus
    Q_CLUSTER["retry"], and the row is only deleted when the task finishes.
    """
    from django_q.models import OrmQ

    return [q for q in OrmQ.objects.all() if q.func() == _TRAIN_MODEL]


def abandoned_queue_entries(control, entries=None):
    """The queue rows a run that died left behind.

    A killed run never finishes, so its row stays locked until django-q
    re-delivers it, about two hours after pickup, and training would start
    again on its own. Only once the run's heartbeat is stale, and only rows
    a worker took (locked into the future) no later than the run claimed the
    slot: a row still waiting, or one a worker took since, is a new run.
    """
    from django_q.conf import Conf

    if not control.is_stale or control.started_at is None:
        return []
    if entries is None:
        entries = training_queue_entries()
    now = timezone.now()
    retry = timedelta(seconds=Conf.RETRY)
    return [
        q
        for q in entries
        if q.lock > now and q.lock - retry <= control.started_at
    ]


ABANDONED_REASON = (
    "Training stopped responding. This usually means the server ran out of "
    "memory; the worker log may say more."
)


def close_abandoned_runs():
    """Mark the TrainingRun of a run that died as abandoned.

    A killed process can't record its own outcome, and every other ending
    is written before the slot is released, so a ``running`` row while no
    run is live belongs to a run that was killed. Its last heartbeat is the
    best estimate of when it died.

    The TrainingControl row is locked while this checks and writes, so a
    new run can't claim the slot in between: its own row is only created
    once its claim is saved, after this has finished. Returns how many rows
    were closed.
    """
    from django.db import transaction

    from .models import TrainingControl

    with transaction.atomic():
        control = (
            TrainingControl.objects.select_for_update().filter(pk=1).first()
        )
        if control is not None and control.is_running:
            return 0
        died_at = (control and control.heartbeat_at) or timezone.now()
        # Saved one by one rather than with update(), so each change reaches
        # the audit log like every other outcome. There is at most one.
        running = TrainingRun.objects.filter(status=TrainingRun.Status.RUNNING)
        closed = 0
        for run in running:
            run.finish(
                TrainingRun.Status.ABANDONED,
                ABANDONED_REASON,
                finished_at=died_at,
            )
            closed += 1
    if closed:
        logger.warning(
            "Marked %d training run(s) as abandoned: the run stopped "
            "responding (pid %s, last seen %s).",
            closed,
            control and control.pid,
            control and control.heartbeat_at,
        )
    return closed


def forget_abandoned_run():
    """Scheduled: clear up after a training run that died.

    Marks its TrainingRun abandoned, and removes its queue row so django-q
    doesn't start it again. Returns how many queue rows were removed.
    Within about 20 minutes of a kill (the heartbeat going stale plus the
    schedule's interval), well before django-q would re-deliver it.
    """
    from django_q.models import OrmQ

    from .models import TrainingControl

    # A run with no queue row to remove still died, so this comes first.
    close_abandoned_runs()

    control = TrainingControl.get()
    abandoned = abandoned_queue_entries(control)
    if not abandoned:
        return 0
    OrmQ.objects.filter(pk__in=[q.pk for q in abandoned]).delete()
    logger.warning(
        "Removed %d training task(s) left in the queue by a run that stopped "
        "responding (pid %s, last seen %s), so it isn't started again.",
        len(abandoned),
        control.pid,
        control.heartbeat_at,
    )
    return len(abandoned)


# How often a run waiting for documents checks whether they have finished.
_WAIT_POLL_SECONDS = 5


def _wait_for_running_documents():
    """Let documents a worker is processing finish before training begins.

    Claiming the run has already stopped new ones starting (see
    TrainingControl.holds_processing), so this ends once the last running
    document finishes. A processing task can't outlive the cluster timeout,
    and mark_stalled_processing moves one whose worker died to Error, so it
    always ends. Beats and honours Stop like any other stage.
    """
    last_count = None
    while True:
        _abort_if_stopped("while waiting for documents to finish processing")
        count = Document.being_processed().count()
        if count == 0:
            return
        if count != last_count:
            print(
                f"Waiting for {count} document(s) to finish processing "
                "before training."
            )
            last_count = count
        time.sleep(_WAIT_POLL_SECONDS)


def _release_held_documents():
    """Start the documents held while the run was live.

    After _release_run, or start_processing would only hold them again. A
    failure here is logged, not raised, so it can't hide the training
    error; the schedule's backstop picks them up a few minutes later.
    """
    from cases.services import release_waiting_documents

    try:
        release_waiting_documents()
    except Exception:
        logger.exception(
            "Could not start the documents held for training; the "
            "scheduled release will retry."
        )


def _link_source_documents(run, training_docs, case_docs):
    """Record the documents *run* collected its corpus from."""
    for tdoc in training_docs:
        TrainingRunTrainingDoc.objects.create(training_run=run, document=tdoc)
    for cdoc in case_docs:
        TrainingRunCaseDoc.objects.create(training_run=run, document=cdoc)


def _train_model_inner(run):
    """Collect, train and register, recording a skipped or successful run.

    Raises TrainingStopped on a stop and lets any other exception through,
    having removed the half-written model directory either way;
    train_model records those outcomes.
    """
    source = run.source
    train_data, used_training_docs, used_case_docs = (
        collect_training_data_detailed(source)
    )
    # Linked now rather than on success, so a run that ends any other way
    # still shows what it was trying to train on.
    _link_source_documents(run, used_training_docs, used_case_docs)

    if len(train_data) < MIN_TRAINING_EXAMPLES:
        reason = (
            f"Not enough training data: {len(train_data)} examples found, "
            f"{MIN_TRAINING_EXAMPLES} needed."
        )
        print(f"{reason} Skipping.")
        run.finish(TrainingRun.Status.SKIPPED, reason)
        return

    # Nothing has been created yet, so a stop here has nothing to clean up.
    _abort_if_stopped("before training began")

    # Prepare output dir
    model_name = f"model_{source}_{timezone.now().strftime('%Y%m%d_%H%M%S')}"
    output_dir = Path(settings.BASE_DIR, "nlp_models", model_name)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Annotations are divided to fit the same ceiling the suggester uses, so
    # nothing in the training data is unreachable by construction.
    max_tokens = getattr(settings, "SPANCAT_MAX_SPAN_TOKENS", 40)

    try:
        # Build SpanCat pipeline (always from en_core_web_lg for transfer learning)
        nlp = _build_spancat_pipeline()

        # Initialize the pipeline with example data
        def get_examples():
            return _prepare_examples(nlp, train_data[:10], max_tokens)

        _abort_if_stopped("before initialising the pipeline")
        nlp.initialize(get_examples)

        # Prepare all examples
        _abort_if_stopped("before preparing examples")
        all_examples = _prepare_examples(nlp, train_data, max_tokens)

        # Split 80/20 train/dev
        random.shuffle(all_examples)
        split_point = int(len(all_examples) * 0.8)
        train_examples = all_examples[:split_point]
        dev_examples = all_examples[split_point:]

        # Train and save best model
        best_scores = _run_training_loop(
            nlp, train_examples, dev_examples, output_dir
        )

    except Exception:
        # Stopped or failed: discard the partial model rather than register
        # something nobody asked for. The previously active model is
        # untouched throughout.
        if output_dir.exists():
            shutil.rmtree(output_dir)
        raise

    # Register in DB
    new_model = Model.objects.create(
        name=model_name,
        path=str(output_dir),
        is_active=False,
        precision=best_scores.get("spans_sc_p"),
        recall=best_scores.get("spans_sc_r"),
        f1_score=best_scores.get("spans_sc_f"),
    )

    # Find the corresponding training data for each document to get the text
    tdoc_texts = {
        tdoc: data[0]
        for tdoc, data in zip(used_training_docs, train_data, strict=False)
    }

    # Only a run that produced a model has trained on them.
    for tdoc, text in tdoc_texts.items():
        tdoc.extracted_text = text
        tdoc.processed = True
        tdoc.save(update_fields=["extracted_text", "processed"])

    run.finish(TrainingRun.Status.SUCCEEDED, model=new_model)

    print(f"Model trained and stored at {output_dir}, DB updated.")
