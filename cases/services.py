import logging
import os
import re
import shutil
import tempfile
import zipfile
from datetime import timedelta
from html import escape as html_escape

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from training.loader import (
    DEFAULT_GLINER_MODEL,
    GLiNERModelManager,
    SpanCatModelManager,
)
from training.models import TrainingControl
from training.services import extract_entities_from_text

from .disclosure import withheld_spans
from .ds_info_propagation import (
    propagate_term_across_case,
    propagate_terms_to_document,
)
from .identity import find_identity_occurrences
from .models import (
    Case,
    Document,
    DocumentExportSettings,
    ExemptionTemplate,
    Export,
    InternalReview,
    Redaction,
    ReviewWorkflowSettings,
)
from .processing_errors import INTERRUPTED, NO_TEXT, ProcessingFailed
from .resolution import resolve_spans
from .snapshots import snapshot_redactions
from .span_merging import absorb_prefix_symbols, merge_spans_for_removal

logger = logging.getLogger(__name__)


def _texts_ruled_third_party(case):
    """
    Text a human has decided is a third party's, anywhere in *case*.

    No separate record is kept for this: the reclassified redaction *is* the
    record.  A reviewer correcting a wrong attribution marks the text as
    third-party and accepts it, which leaves a row saying exactly that, with
    provenance — so the correction is read back off the decisions themselves
    rather than mirrored into a second table that could drift from them.
    """
    return set(
        Redaction.objects.filter(
            document__case=case,
            redaction_type=Redaction.RedactionType.THIRD_PARTY_PII,
            is_accepted=True,
            decided_by=Redaction.DecidedBy.HUMAN,
        )
        .values_list("text", flat=True)
        .distinct()
    )


class _RunOwnership:
    """
    Whether a processing run still owns its document: the document is still
    PROCESSING under the task the run started with. A cancel, a resubmit
    under another task, or a delete takes it away.

    `task_id` is the processing_task_id the run started with. start_processing
    records it in the same transaction as the enqueue, so it is only None for
    a task queued some other way; status is then the only check.

    Once lost, ownership stays lost. A run that stopped early holds
    incomplete results, and without a task id a cancel followed by a
    resubmit would otherwise look like the same run again.
    """

    def __init__(self, document_id, task_id):
        self.document_id = document_id
        self.task_id = task_id
        self.lost = False

    def _owned(self):
        owned = Document.objects.filter(
            pk=self.document_id, status=Document.Status.PROCESSING
        )
        if self.task_id is not None:
            owned = owned.filter(processing_task_id=self.task_id)
        return owned

    def is_lost(self):
        """An unlocked check, cheap enough to run between pipeline steps."""
        if not self.lost:
            self.lost = not self._owned().exists()
        return self.lost

    def lock(self):
        """
        Lock the document row and return the document if this run still owns
        it, or None if not. Must be called inside transaction.atomic().
        """
        if self.lost:
            return None
        current = self._owned().select_for_update().first()
        if current is None:
            self.lost = True
        return current


def _log_discarded_run(document_id):
    logger.info(
        "Document %s was cancelled, resubmitted or deleted while processing; "
        "discarding this run's results.",
        document_id,
    )


def process_document_and_create_redactions(document_id):
    """Extract text from a document and create Redaction suggestions via the NLP pipeline."""
    try:
        document = Document.objects.get(id=document_id)
    except Document.DoesNotExist:
        # Expected when a document is deleted before a queued or re-delivered
        # run of it starts.
        logger.warning(
            "Document with id %s not found — aborting redaction processing.",
            document_id,
        )
        return

    if document.status != Document.Status.PROCESSING:
        logger.warning(
            "Document %s is no longer processing (status: %s). Aborting.",
            document_id,
            document.status,
        )
        return

    # Extraction runs for minutes with nothing locked, so the document can be
    # cancelled or resubmitted meanwhile. Every write of this run's results
    # first checks, under a row lock, that the document is still this run's.
    # The pipeline also checks between steps, so a cancelled run stops early
    # instead of keeping the GPU busy until the end.
    run = _RunOwnership(document.id, document.processing_task_id)

    # start_processing clears the start time, so finding one means an earlier
    # attempt of this same task already began: django-q re-delivered it after
    # its worker died. That attempt may have saved its suggestions, so
    # running again would add them twice.
    if document.processing_started_at is not None:
        with transaction.atomic():
            if run.lock() is None:
                _log_discarded_run(document.id)
                return
            logger.warning(
                "Document %s: an earlier attempt of this run died part-way; "
                "marking ERROR instead of processing it again.",
                document.id,
            )
            document.status = Document.Status.ERROR
            document.processing_finished_at = timezone.now()
            document.save(update_fields=["status", "processing_finished_at"])
        raise ProcessingFailed(INTERRUPTED)

    # A run queued before a training run started waits for it like a new
    # upload, before any model is loaded (see TrainingControl.holds_processing).
    # The training row is locked before the document, the same order as
    # release_waiting_documents, so the two can't deadlock.
    #
    # The start time is written under the same lock. A training run waits
    # for documents that have one (Document.being_processed), and claiming
    # a run updates the locked row, so a run can't be claimed between this
    # check and the start time and then miss this document.
    with transaction.atomic():
        if TrainingControl.holds_processing(lock=True):
            if run.lock() is None:
                _log_discarded_run(document.id)
                return
            document.status = Document.Status.WAITING
            document.processing_task_id = None
            document.save(update_fields=["status", "processing_task_id"])
            logger.info(
                "Document %s is waiting for the training run to finish.",
                document.id,
            )
            return

        document.processing_started_at = timezone.now()
        document.save(update_fields=["processing_started_at"])

    gliner_manager = GLiNERModelManager.get_instance()
    spancat_manager = SpanCatModelManager.get_instance()

    document.spacy_model = spancat_manager.get_model_entry()
    document.save(update_fields=["spacy_model"])

    model_display = gliner_manager.model_name or DEFAULT_GLINER_MODEL
    logger.info(
        "Starting text extraction and AI analysis for %s using model '%s'...",
        document.filename,
        model_display,
    )

    case = document.case
    extracted_text, ai_suggestions, tables, structure = (
        extract_entities_from_text(
            document.original_file.path,
            data_subject_name=case.data_subject_name,
            data_subject_dob=case.data_subject_dob,
            is_cancelled=run.is_lost,
            document_name=document.filename,
        )
    )

    if not extracted_text:
        with transaction.atomic():
            if run.lock() is None:
                _log_discarded_run(document.id)
                return
            document.status = Document.Status.ERROR
            document.processing_finished_at = timezone.now()
            document.save(update_fields=["status", "processing_finished_at"])
        raise ProcessingFailed(NO_TEXT)

    # Resolve every span against the case record and the document's layout
    # before anything is written: a name or date of birth held on the case is
    # recognised and born accepted, a detail attributed to the data subject is
    # proposed as pending for confirmation, and everything uncertain stays
    # third-party.  bulk_create fires no post_save, so a proposed DS_INFO row
    # never triggers case-wide propagation on creation — that waits for a
    # human to confirm it (see cases.signals.redaction_post_save).
    resolutions = resolve_spans(
        ai_suggestions,
        case,
        extracted_text=extracted_text,
        structure=structure,
        tables=tables,
        ruled_third_party=_texts_ruled_third_party(case),
    )

    with transaction.atomic():
        if run.lock() is None:
            _log_discarded_run(document.id)
            return
        document.extracted_text = extracted_text
        document.extracted_tables = tables
        document.extracted_structure = structure
        document.save(
            update_fields=[
                "extracted_text",
                "extracted_tables",
                "extracted_structure",
            ]
        )
        redactions_to_create = [
            Redaction(
                document=document,
                start_char=suggestion["start_char"],
                end_char=suggestion["end_char"],
                text=suggestion["text"],
                redaction_type=resolution.redaction_type,
                is_suggestion=True,
                is_accepted=resolution.is_accepted,
                decided_by=resolution.decided_by,
                rationale=resolution.rationale,
                source=suggestion.get("source", Redaction.Source.NER),
            )
            for suggestion, resolution in zip(
                ai_suggestions, resolutions, strict=True
            )
        ]
        Redaction.objects.bulk_create(redactions_to_create)

    if ReviewWorkflowSettings.get().auto_accept_enabled:
        document.redactions.pending().accept(
            by=Redaction.DecidedBy.AUTO_ACCEPT
        )

    # Run case-decision propagation in its own transaction so a failure here
    # does not roll back the committed redactions above.
    _apply_existing_case_decisions(document)
    reclaim_data_subject_spans(document)
    _apply_case_ds_info_to_document(document)

    # A cancel that landed after the redactions were written has deleted them
    # and reset the status; marking the document ready would undo it.
    with transaction.atomic():
        if run.lock() is None:
            _log_discarded_run(document.id)
            return
        document.status = Document.Status.READY_FOR_REVIEW
        document.processing_finished_at = timezone.now()
        document.save(update_fields=["status", "processing_finished_at"])
    logger.info(
        "Successfully processed %s in %.1fs. Status: READY_FOR_REVIEW",
        document.filename,
        (
            document.processing_finished_at - document.processing_started_at
        ).total_seconds(),
    )


# How long past the task time limit a run must be before the sweep calls it
# dead: django-q's guard allows a few seconds over, and the sweep itself only
# runs every 5 minutes.
_STALLED_MARGIN = timedelta(minutes=5)


def release_waiting_documents():
    """
    Start every document held for a training run, oldest upload first, and
    return how many were started.

    A run calls this when it ends. A run killed outright never gets that
    far, so the schedule also calls it every few minutes. Nothing is started
    while a run is live, so calling it then is harmless.

    Each document is re-read under a row lock so one cancelled meanwhile
    stays cancelled. The training row is locked first, in the same order as
    the processing task's own check, so the two can't deadlock.
    """
    waiting = (
        Document.objects.filter(status=Document.Status.WAITING)
        .order_by("uploaded_at")
        .values_list("pk", flat=True)
    )
    released = 0
    for pk in list(waiting):
        with transaction.atomic():
            if TrainingControl.holds_processing(lock=True):
                # A new run has started; it releases them when it ends.
                break
            document = (
                Document.objects.select_for_update()
                .filter(pk=pk, status=Document.Status.WAITING)
                .first()
            )
            if document is None:
                continue
            document.start_processing()
            released += 1
    if released:
        logger.info(
            "Started %d document(s) held for the training run.", released
        )
    return released


def mark_stalled_processing():
    """
    Mark ERROR every document still PROCESSING under a run that started
    longer ago than the task time limit allows. A worker that was killed
    (out of memory, restart, deploy) records nothing, so without this the
    document waits for django-q to re-deliver the task hours later.

    Documents queued but not started yet (no start time) are left alone: the
    queue lives in the database and survives restarts.
    """
    limit = timedelta(seconds=settings.Q_CLUSTER["timeout"]) + _STALLED_MARGIN
    now = timezone.now()
    stalled = Document.objects.filter(
        status=Document.Status.PROCESSING,
        processing_started_at__lt=now - limit,
    )
    ids = list(stalled.values_list("id", flat=True))
    # One conditional UPDATE, so a cancel or resubmit that lands meanwhile
    # (status or start time changed) is never overwritten.
    count = stalled.filter(id__in=ids).update(
        status=Document.Status.ERROR, processing_finished_at=now
    )
    if count:
        logger.warning(
            "Marked %d document(s) ERROR: processing started over %d minutes "
            "ago and never finished (worker stopped?): %s",
            count,
            limit.total_seconds() // 60,
            ", ".join(str(i) for i in ids),
        )
    return count


def _apply_existing_case_decisions(document):
    """
    After creating redactions for a newly processed document, propagate any
    unanimous prior decisions from other documents in the same case.

    For each (text, redaction_type) pair in the new document's pending
    redactions: if every existing decided redaction in the case (other
    documents) with the same text and type was resolved the same way (all
    accepted, or all rejected), apply that decision to the new pending
    redactions.  Mixed decisions are left as pending.

    An accept carries the exemption forward only when every prior accept
    agrees on it; no exemption counts as a choice, so a mix gives none.
    Matching on type keeps a copied exemption on Operational Data.  A reject
    is plain: rejects carry no reason.
    """
    case = document.case

    new_pending = document.redactions.pending()

    pairs = list(new_pending.values_list("text", "redaction_type").distinct())

    for text, redaction_type in pairs:
        existing_decided = (
            Redaction.objects.filter(
                document__case=case,
                text=text,
                redaction_type=redaction_type,
            )
            .exclude(document=document)
            .decided()
        )

        counts = existing_decided.aggregate(
            total=Count("id"),
            accepted=Count("id", filter=Q(is_accepted=True)),
        )
        if counts["total"] == 0:
            continue

        total = counts["total"]
        accepted_count = counts["accepted"]
        rejected_count = total - accepted_count

        target_qs = new_pending.filter(
            text=text, redaction_type=redaction_type
        )

        if accepted_count == total:
            exemption_ids = set(
                existing_decided.values_list("exemption", flat=True)
            )
            shared_id = (
                exemption_ids.pop() if len(exemption_ids) == 1 else None
            )
            target_qs.accept(
                by=Redaction.DecidedBy.CASE_PROPAGATION,
                exemption=(
                    ExemptionTemplate.objects.get(pk=shared_id)
                    if shared_id is not None
                    else None
                ),
            )
        elif rejected_count == total:
            target_qs.reject(by=Redaction.DecidedBy.CASE_PROPAGATION)


def reclaim_data_subject_spans(document):
    """
    Carve the data subject's own name and date of birth out of wider spans
    that swallowed them.

    A detector often claims a whole sentence — "Witness statement obtained
    from HUGHES, GRACE (Witness). Statement recorded..." comes back as one
    operational string.  Deduplication then drops the name span inside it, so
    span resolution never sees the data subject's name as a span of its own
    and the case record is never consulted for it.  The name is withheld from
    the person it belongs to, in their own disclosure.

    This runs after the detections are written, when the case record and the
    document's spans are both in hand, and adds a DS_INFO row for each
    occurrence a wider withholding span covers.  The row is born accepted
    under ``DS_RECORD_MATCH``: the case owner's own entry has been recognised
    in the document, which is a reading of the record rather than an
    inference, and the same standard already decides a standalone span in
    ``resolution.resolve_spans``.

    Deliberately limited to spans *strictly* wider than the occurrence.  A
    withholding span whose bounds are exactly the name is one resolution
    already judged, and for operational markings it judged deliberately:
    what makes them redactable is the marking, not whose record they appear
    in (see ``cases.resolution``).  Only a span that buried the name is
    reopened here.
    """
    case = document.case
    text = document.extracted_text
    if not text:
        return

    occurrences = find_identity_occurrences(
        text,
        ds_name=case.data_subject_name,
        ds_dob=case.data_subject_dob,
    )
    if not occurrences:
        return

    redactions = list(document.redactions.all())
    burying = [
        r
        for r in redactions
        if r.redaction_type != Redaction.RedactionType.DS_INFORMATION
    ]
    already_claimed = {
        (r.start_char, r.end_char)
        for r in redactions
        if r.redaction_type == Redaction.RedactionType.DS_INFORMATION
    }

    to_create = []
    for start, end in occurrences:
        if (start, end) in already_claimed:
            continue
        buried = any(
            r.start_char <= start
            and r.end_char >= end
            and (r.start_char < start or r.end_char > end)
            for r in burying
        )
        if not buried:
            continue

        to_create.append(
            Redaction(
                document=document,
                start_char=start,
                end_char=end,
                text=text[start:end],
                redaction_type=Redaction.RedactionType.DS_INFORMATION,
                is_suggestion=True,
                is_accepted=True,
                decided_by=Redaction.DecidedBy.DS_RECORD_MATCH,
                rationale=(
                    "Matches the identity recorded on this case, found "
                    "inside a wider detected span."
                ),
            )
        )

    if not to_create:
        return

    Redaction.objects.bulk_create(to_create)
    logger.info(
        "Reclaimed %d data subject span(s) buried in wider detections in %s.",
        len(to_create),
        document.filename,
    )


def _apply_case_ds_info_to_document(document):
    """
    After a new document is processed, search its text for any accepted DS_INFO
    text from other documents in the same case and auto-accept those matches.

    This covers the case where a user has already marked text as DS_INFO in an
    earlier document — the same text in a newly uploaded document is auto-accepted
    without needing manual review.
    """
    if not document.extracted_text:
        return

    terms = (
        Redaction.objects.filter(
            document__case=document.case,
            redaction_type=Redaction.RedactionType.DS_INFORMATION,
            is_accepted=True,
        )
        .exclude(document=document)
        .values_list("text", flat=True)
        .distinct()
    )
    propagate_terms_to_document(document, terms)


def find_and_flag_matching_text_in_case(redaction_id):
    """Propagate a DS_INFORMATION redaction to matching text across all other case documents."""
    try:
        source_redaction = Redaction.objects.select_related(
            "document__case"
        ).get(id=redaction_id)
    except Redaction.DoesNotExist:
        logger.error(
            "Source redaction with id %s not found — aborting case-wide flagging.",
            redaction_id,
        )
        return

    propagate_term_across_case(source_redaction)


_REMOVAL_MARKER = '<span style="white-space: nowrap;">[...]</span>'


def _cell_fully_redacted(full_text, seg_start, seg_end, sorted_redactions):
    """Return True if every non-whitespace character in [seg_start, seg_end) is covered by a redaction."""
    if seg_start >= seg_end:
        return False  # empty cell — nothing to redact, treat as unredacted
    merged = merge_spans_for_removal(
        full_text, seg_start, seg_end, sorted_redactions
    )
    prev = seg_start
    for r_start, r_end in merged:
        if full_text[prev:r_start].strip():
            return False
        prev = r_end
    return not full_text[prev:seg_end].strip()


def _cells_all_redacted(full_text, cells, sorted_redactions):
    """Return True if the cells hold content and all of it is redacted.

    Empty cells are ignored, so a redacted label beside a blank value cell
    still counts as fully redacted.
    """
    content_cells = [
        cell
        for cell in cells
        if not cell.get("isMergedContinuation", False)
        and full_text[cell["start"] : cell["end"]].strip()
    ]
    return bool(content_cells) and all(
        _cell_fully_redacted(
            full_text, cell["start"], cell["end"], sorted_redactions
        )
        for cell in content_cells
    )


def _apply_redactions_to_segment(
    full_text, start, end, sorted_redactions, mode
):
    """Apply accepted redactions to a text segment and return an HTML string with redaction spans."""
    if mode == "removal":
        merged = merge_spans_for_removal(
            full_text, start, end, sorted_redactions
        )
        parts = []
        prev = start
        for r_start, r_end in merged:
            parts.append(html_escape(full_text[prev:r_start]))
            parts.append(_REMOVAL_MARKER)
            prev = r_end
        parts.append(html_escape(full_text[prev:end]))
        return "".join(parts)

    parts = []
    prev = start

    for r in sorted_redactions:
        if r.end_char <= start or r.start_char >= end:
            continue

        r_start = max(r.start_char, start)
        r_end = min(r.end_char, end)

        if r_start < prev:
            continue

        # Expand backwards to include any immediately preceding prefix symbol (e.g. '#')
        # that was not captured in the stored span (handles documents processed before
        # the extraction-layer fix).
        r_start = absorb_prefix_symbols(full_text, r_start, prev)

        parts.append(html_escape(full_text[prev:r_start]))

        # Use the clipped portion within this segment, not r.text, so that cross-cell
        # redactions don't bleed the full text into both cells.
        clipped_text = full_text[r_start:r_end]
        is_redaction_start = r_start == r.start_char

        if mode == "disclosure":
            if is_redaction_start and hasattr(r, "context"):
                part = f'<span class="redaction disclosure-context">[{html_escape(r.context.text)}]</span>'
            else:
                char_count = len(clipped_text)
                part = (
                    f'<span class="redaction" style="display: inline-block; '
                    f"width: {char_count}ch; max-width: 100%; "
                    f'height: 1.1em; vertical-align: middle;"></span>'
                )
        else:
            part = f'<span class="redaction type-{r.redaction_type}">{html_escape(clipped_text)}</span>'
            if is_redaction_start and hasattr(r, "context"):
                part += f'<span class="internal-context-note">[Context: {html_escape(r.context.text)}]</span>'

        parts.append(part)
        prev = r_end

    parts.append(html_escape(full_text[prev:end]))
    return "".join(parts)


def _render_table_with_redactions(
    table_data, full_text, sorted_redactions, mode
):
    """Render a document table as an HTML table, applying redactions within each cell."""
    cells = table_data.get("cells", [])

    if not cells:
        return html_escape(table_data.get("text", ""))

    col_widths = table_data.get("colWidths", [])
    has_merge_info = any("isMergedContinuation" in c for c in cells)

    rows_dict = {}
    for cell in cells:
        row_idx = cell["row"]
        if row_idx not in rows_dict:
            rows_dict[row_idx] = {}
        rows_dict[row_idx][cell["col"]] = cell

    # For documents processed before merge detection was added, apply a heuristic:
    # adjacent cells in the same row with identical non-empty text are likely merged.
    if not has_merge_info:
        for row_cells in rows_dict.values():
            prev_cell = None
            for col_idx in sorted(row_cells.keys()):
                cell = row_cells[col_idx]
                cell_text = cell["text"].strip()
                prev_text = (
                    prev_cell["text"].strip()
                    if prev_cell is not None
                    else None
                )
                if (
                    prev_cell is not None
                    and cell_text
                    and cell_text == prev_text
                ):
                    cell["isMergedContinuation"] = True
                    prev_cell["colspan"] = prev_cell.get("colspan", 1) + 1
                else:
                    cell.setdefault("isMergedContinuation", False)
                    cell.setdefault("colspan", 1)
                    cell.setdefault("rowspan", 1)
                    prev_cell = cell
    else:
        for cell in cells:
            cell.setdefault("colspan", 1)
            cell.setdefault("rowspan", 1)

    # Derive equal fallback widths from physical column count (including merge cols)
    if not col_widths:
        num_cols = max((cell["col"] for cell in cells), default=0) + 1
        col_widths = [round(100 / num_cols, 2)] * num_cols

    if mode == "removal" and _cells_all_redacted(
        full_text, cells, sorted_redactions
    ):
        return ""

    num_cols = max((cell["col"] for cell in cells), default=0) + 1

    table_html = '<table style="border-collapse: collapse; width: 100%; margin: 1em 0; table-layout: fixed;">'
    table_html += "<colgroup>"
    for w in col_widths:
        table_html += (
            f'<col style="width: {w}%;">' if w is not None else "<col>"
        )
    table_html += "</colgroup>"

    prev_row_all_redacted = False
    for row_idx in sorted(rows_dict.keys()):
        row_cells = rows_dict[row_idx]

        if mode == "removal":
            active_cells = [
                cell
                for cell in row_cells.values()
                if not cell.get("isMergedContinuation", False)
            ]
            if _cells_all_redacted(full_text, active_cells, sorted_redactions):
                if not prev_row_all_redacted:
                    # First row in this all-redacted block: [...] in the first
                    # cell, the rest kept empty so the table edge stays intact.
                    table_html += "<tr>"
                    emit_marker = True
                    for col_idx in sorted(row_cells.keys()):
                        cell = row_cells[col_idx]
                        if cell.get("isMergedContinuation", False):
                            continue
                        colspan = cell.get("colspan", 1)
                        rowspan = cell.get("rowspan", 1)
                        cell_style = cell.get("style", "padding: 6px 8px;")
                        span_attrs = ""
                        if colspan > 1:
                            span_attrs += f' colspan="{colspan}"'
                        if rowspan > 1:
                            span_attrs += f' rowspan="{rowspan}"'
                        content = _REMOVAL_MARKER if emit_marker else ""
                        emit_marker = False
                        table_html += f'<td{span_attrs} style="{cell_style}">{content}</td>'
                    table_html += "</tr>"
                # Subsequent consecutive all-redacted rows are skipped entirely
                prev_row_all_redacted = True
                continue
            prev_row_all_redacted = False

        table_html += "<tr>"
        in_redacted_run = False
        for col_idx in sorted(row_cells.keys()):
            cell = row_cells[col_idx]
            if cell.get("isMergedContinuation", False):
                continue
            colspan = cell.get("colspan", 1)
            rowspan = cell.get("rowspan", 1)
            cell_style = cell.get("style", "padding: 6px 8px;")
            span_attrs = ""
            if colspan > 1:
                span_attrs += f' colspan="{colspan}"'
            if rowspan > 1:
                span_attrs += f' rowspan="{rowspan}"'
            if mode == "removal" and _cell_fully_redacted(
                full_text, cell["start"], cell["end"], sorted_redactions
            ):
                cell_content = "" if in_redacted_run else _REMOVAL_MARKER
                in_redacted_run = True
            else:
                cell_content = _apply_redactions_to_segment(
                    full_text,
                    cell["start"],
                    cell["end"],
                    sorted_redactions,
                    mode,
                )
                in_redacted_run = False
            table_html += (
                f'<td{span_attrs} style="{cell_style}">{cell_content}</td>'
            )
        table_html += "</tr>"

    table_html += "</table>"
    return table_html


def _css_string_escape(value):
    """Escape a value for safe inclusion inside a double-quoted CSS string.

    Backslashes must be escaped first, then double quotes; otherwise a value
    ending in a backslash produces ``\\"`` (an escaped backslash followed by a
    live closing quote), letting admin-supplied header/footer/watermark text
    break out of the string and inject arbitrary CSS (e.g. ``url(file:///...)``).
    """
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_export_css(settings, case_reference=""):
    """Build the WeasyPrint CSS string from the current DocumentExportSettings."""
    has_header = bool(settings.header_text)
    has_footer = bool(settings.footer_text)
    has_page_numbers = settings.page_numbers_enabled

    top_margin = "2.5cm" if has_header else "2cm"
    bottom_margin = "2.5cm" if (has_footer or has_page_numbers) else "2cm"

    page_rules = ""
    if has_header:
        escaped = _css_string_escape(settings.header_text)
        page_rules += (
            '  @top-left { content: ""; width: 0; }\n'
            f'  @top-center {{ content: "{escaped}"; font-size: 9pt; color: #555;'
            f" text-align: center; white-space: normal; }}\n"
            '  @top-right { content: ""; width: 0; }\n'
        )
    if has_footer and has_page_numbers:
        escaped = _css_string_escape(settings.footer_text)
        page_rules += (
            '  @bottom-left { content: ""; width: 0; }\n'
            f'  @bottom-center {{ content: "{escaped}\\A Page " counter(page) " of " counter(pages);'
            f" font-size: 9pt; color: #555; text-align: center; white-space: pre-wrap; }}\n"
            '  @bottom-right { content: ""; width: 0; }\n'
        )
    elif has_footer:
        escaped = _css_string_escape(settings.footer_text)
        page_rules += (
            '  @bottom-left { content: ""; width: 0; }\n'
            f'  @bottom-center {{ content: "{escaped}"; font-size: 9pt; color: #555;'
            f" text-align: center; white-space: normal; }}\n"
            '  @bottom-right { content: ""; width: 0; }\n'
        )
    elif has_page_numbers:
        page_rules += (
            '  @bottom-left { content: ""; width: 0; }\n'
            '  @bottom-center { content: "Page " counter(page) " of " counter(pages);'
            " font-size: 9pt; color: #555; text-align: center; }\n"
            '  @bottom-right { content: ""; width: 0; }\n'
        )

    watermark_label = settings.watermark_text
    if settings.watermark_include_case_ref and case_reference:
        watermark_label = (
            f"{watermark_label} {case_reference}"
            if watermark_label
            else case_reference
        )

    watermark_css = ""
    if watermark_label:
        watermark_css = (
            ".watermark { position: fixed; top: 45%; left: 50%; "
            "transform: translate(-50%, -50%) rotate(-45deg); "
            "font-size: 72pt; color: rgba(200,200,200,0.35); white-space: nowrap; }\n"
        )

    return (
        f"@page {{ size: A4; margin: {top_margin} 2cm {bottom_margin} 2cm;\n{page_rules}}}\n"
        "body { line-height: 1.4; }\n"
        ".text-block { white-space: pre-wrap; word-wrap: break-word; }\n"
        "table { border-collapse: collapse; width: 100%; margin: 1em 0; }\n"
        "td { padding: 4px 6px; text-align: left; white-space: normal; overflow-wrap: break-word; word-wrap: break-word; vertical-align: top; }\n"
        "th { background-color: #f2f2f2; font-weight: bold; }\n"
        ".redaction { background-color: black; color: black; }\n"
        ".disclosure-context { background-color: initial; color: initial; font-style: italic; }\n"
        ".type-PII { background-color: rgba(46, 204, 113, 0.7); color: initial; }\n"
        ".type-OP_DATA { background-color: rgba(0, 221, 255, 0.7); color: initial; }\n"
        ".type-DS_INFO { background-color: rgba(177, 156, 217, 0.8); color: initial; }\n"
        ".internal-context-note { color: #555; font-style: italic; font-size: 0.9em; }\n"
        + watermark_css
    )


def _suppress_isolated_markers(segment, mode):
    """Drop any line whose only content is [...] marker(s) with no alphanumeric text.

    Applied to rendered text-block segments in removal mode so that a
    fully-redacted bullet item or standalone paragraph doesn't leave a lone
    [...] floating on its own line.  Uses isalpha()/isdigit() rather than a
    fixed character set so that any bullet glyph (including DOCX private-use-
    area chars like \\uf0b7) is correctly treated as non-content.
    """
    if mode != "removal" or _REMOVAL_MARKER not in segment:
        return segment

    filtered = []
    for line in segment.split("\n"):
        if _REMOVAL_MARKER not in line:
            filtered.append(line)
        else:
            remainder = line.replace(_REMOVAL_MARKER, "")
            if any(c.isalpha() or c.isdigit() for c in remainder):
                filtered.append(line)
            # else: line has no letters or digits beyond the marker → drop it
    return "\n".join(filtered)


def _build_document_html(
    document, mode="disclosure", export_settings=None, case_reference=""
):
    """Assemble the HTML and CSS strings for a document export.

    Returns:
        (html_string, css_string) tuple, or (None, None) if the document has
        no extracted text.
    """
    if export_settings is None:
        export_settings = DocumentExportSettings.get()

    text = document.extracted_text
    if not text:
        return None, None

    prefetched = getattr(document, "accepted_redactions_prefetched", None)
    if prefetched is not None:
        redactions = prefetched
    else:
        redactions = document.redactions.filter(
            is_accepted=True
        ).select_related("context")

    if mode in ("disclosure", "removal"):
        # The data subject sees their own information: DS_INFO is dropped, and
        # any withholding span overlapping it is cut back to the characters
        # DS_INFO does not claim (see cases.disclosure).
        sorted_redactions = withheld_spans(redactions)
    else:
        sorted_redactions = sorted(redactions, key=lambda r: r.start_char)

    tables = document.extracted_tables or []
    sorted_tables = sorted(tables, key=lambda t: t["ner_start"])

    # Split the document into table regions and plain text regions, rendering each
    # appropriately. Table cells are rendered as <td> elements with redactions applied
    # within the cell bounds. Plain text segments use html_escape to prevent the
    # document's own <, >, & characters being interpreted as HTML.
    html_parts = []
    prev_pos = 0

    for table in sorted_tables:
        ner_start = table["ner_start"]
        ner_end = table["ner_end"]

        if prev_pos < ner_start:
            if not (
                mode == "removal"
                and _cell_fully_redacted(
                    text, prev_pos, ner_start, sorted_redactions
                )
            ):
                segment = _apply_redactions_to_segment(
                    text, prev_pos, ner_start, sorted_redactions, mode
                )
                segment = _suppress_isolated_markers(segment, mode)
                if segment.strip():
                    html_parts.append(
                        f'<div class="text-block">{segment}</div>'
                    )

        html_parts.append(
            _render_table_with_redactions(table, text, sorted_redactions, mode)
        )
        prev_pos = (
            ner_end + 1
        )  # +1 to skip the newline separator after the table

    if prev_pos < len(text):
        if not (
            mode == "removal"
            and _cell_fully_redacted(
                text, prev_pos, len(text), sorted_redactions
            )
        ):
            segment = _apply_redactions_to_segment(
                text, prev_pos, len(text), sorted_redactions, mode
            )
            segment = _suppress_isolated_markers(segment, mode)
            if segment.strip():
                html_parts.append(f'<div class="text-block">{segment}</div>')

    body_content = "".join(html_parts)

    watermark_label = export_settings.watermark_text
    if export_settings.watermark_include_case_ref and case_reference:
        watermark_label = (
            f"{watermark_label} {case_reference}"
            if watermark_label
            else case_reference
        )
    watermark_html = (
        f'<div class="watermark">{html_escape(watermark_label)}</div>'
        if watermark_label
        else ""
    )

    html_string = f"""
    <!DOCTYPE html>
    <html>
    <head><title>{html_escape(document.filename or "")}</title></head>
    <body style="font-family: {html_escape(export_settings.font_family_css)};">
    {watermark_html}
    {body_content}
    </body>
    </html>
    """

    css_string = _build_export_css(export_settings, case_reference)
    return html_string, css_string


def _export_url_fetcher(url, *args, **kwargs):
    """URL fetcher for WeasyPrint that refuses every non-inline resource.

    Only ``data:`` URIs are permitted. ``file://``, ``http(s)://`` and any other
    scheme are blocked so that a crafted document or export setting cannot make
    the server read local files or reach internal network services (SSRF) while
    rendering the PDF. This neutralises the whole external-resource class even if
    an HTML/CSS-escaping bug lets attacker-controlled text into the markup.
    """
    from weasyprint import default_url_fetcher

    if url.lower().startswith("data:"):
        return default_url_fetcher(url, *args, **kwargs)
    raise ValueError(
        f"Refusing to fetch external resource during export: {url!r}"
    )


def _generate_pdf_from_document(
    document, mode="disclosure", export_settings=None, case_reference=""
):
    """Render a Document to PDF bytes. Returns None if the document has no text."""
    from weasyprint import CSS, HTML
    from weasyprint.text.fonts import FontConfiguration

    html_string, css_string = _build_document_html(
        document, mode, export_settings, case_reference
    )
    if html_string is None:
        return None

    font_config = FontConfiguration()
    return HTML(string=html_string, url_fetcher=_export_url_fetcher).write_pdf(
        stylesheets=[
            CSS(
                string=css_string,
                font_config=font_config,
                url_fetcher=_export_url_fetcher,
            )
        ],
        font_config=font_config,
    )


def _dedupe_name(name, used_names):
    """Return name, suffixed with a counter if already taken in used_names.

    Prevents two documents with the same (sanitised) filename from silently
    overwriting each other inside the export package.
    """
    candidate = name
    stem, ext = os.path.splitext(name)
    counter = 1
    while candidate.lower() in used_names:
        candidate = f"{stem}_{counter}{ext}"
        counter += 1
    used_names.add(candidate.lower())
    return candidate


def _preserve_export(case, zip_content, review=None):
    """
    Persist a freshly generated disclosure ZIP as a new, permanent Export row,
    freeze the case's redaction set into a linked RedactionSnapshot, and point
    Case.export_file at the new file. Prior exports are never touched.
    """
    sequence = case.exports.count() + 1
    label = (
        "Original disclosure" if sequence == 1 else f"Disclosure {sequence}"
    )

    export = Export(
        case=case,
        sequence=sequence,
        label=label,
        review=review,
    )
    export.export_file.save(
        f"disclosure_package_{case.case_reference}.zip",
        ContentFile(zip_content),
        save=False,
    )
    export.save()

    # Freeze the as-disclosed decision record and tie it to this export.
    snapshot = snapshot_redactions(case)
    snapshot.export = export
    snapshot.save(update_fields=["export"])

    # Case.export_file is a pointer to the latest export's file — reference the
    # same stored object rather than writing a second copy.
    case.export_file.name = export.export_file.name
    case.export_status = Case.ExportStatus.COMPLETED
    case.save(update_fields=["export_file", "export_status"])
    return export


def export_case_documents(case_id, review_id=None):
    """Background task: generate a ZIP export package for all documents in a case.

    ``review_id`` attributes the produced Export to the Internal Review whose
    completion triggered the re-export; it is ``None`` for an ordinary
    disclosure.
    """
    try:
        case = Case.objects.get(id=case_id)
    except Case.DoesNotExist:
        logger.error("Case with id %s not found — export aborted.", case_id)
        return

    review = (
        InternalReview.objects.filter(id=review_id).first()
        if review_id is not None
        else None
    )

    # Create an isolated temporary directory for this export
    temp_parent = tempfile.mkdtemp(prefix=f"export_{case_id}_")
    temp_export_dir = os.path.join(temp_parent, "export")

    # Define and create the required folder structure
    unedited_dir = os.path.join(temp_export_dir, "unedited")
    redacted_dir = os.path.join(temp_export_dir, "redacted")
    disclosure_dir = os.path.join(temp_export_dir, "disclosure")
    os.makedirs(unedited_dir)
    os.makedirs(redacted_dir)
    os.makedirs(disclosure_dir)

    export_settings = DocumentExportSettings.get()
    documents = case.documents.prefetch_related(
        Prefetch(
            "redactions",
            queryset=Redaction.objects.filter(is_accepted=True).select_related(
                "context"
            ),
            to_attr="accepted_redactions_prefetched",
        )
    )

    try:
        used_names = set()
        used_orig_names = set()
        for doc in documents:
            doc_name = doc.filename or (
                os.path.basename(doc.original_file.name)
                if doc.original_file
                else str(doc.id)
            )
            # Strip the source extension — ".pdf" is appended below, and
            # keeping it would produce names like "report.docx.pdf".
            doc_name = os.path.splitext(os.path.basename(doc_name))[0]
            safe_doc_name = re.sub(r"[^\w\-. ]", "_", doc_name)
            safe_doc_name = _dedupe_name(safe_doc_name, used_names)

            if doc.original_file:
                safe_orig_name = re.sub(
                    r"[^\w\-. ]", "_", os.path.basename(doc.original_file.name)
                )
                safe_orig_name = _dedupe_name(safe_orig_name, used_orig_names)
                shutil.copy(
                    doc.original_file.path,
                    os.path.join(unedited_dir, safe_orig_name),
                )

            redacted_pdf_content = _generate_pdf_from_document(
                doc,
                mode="redacted",
                export_settings=export_settings,
                case_reference=case.case_reference,
            )
            if redacted_pdf_content:
                with open(
                    os.path.join(redacted_dir, f"{safe_doc_name}.pdf"), "wb"
                ) as f:
                    f.write(redacted_pdf_content)

            disclosure_mode = (
                "removal"
                if export_settings.disclosure_style
                == DocumentExportSettings.DisclosureStyle.REMOVAL
                else "disclosure"
            )
            disclosure_pdf_content = _generate_pdf_from_document(
                doc,
                mode=disclosure_mode,
                export_settings=export_settings,
                case_reference=case.case_reference,
            )
            if disclosure_pdf_content:
                with open(
                    os.path.join(disclosure_dir, f"{safe_doc_name}.pdf"), "wb"
                ) as f:
                    f.write(disclosure_pdf_content)

        zip_file_path = os.path.join(temp_parent, "package.zip")
        with zipfile.ZipFile(zip_file_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, _, files in os.walk(temp_export_dir):
                for file in files:
                    full_path = os.path.join(root, file)
                    # Arcname is the path inside the zip file
                    arcname = os.path.relpath(full_path, temp_export_dir)
                    zipf.write(full_path, arcname)

        with open(zip_file_path, "rb") as f:
            zip_content = f.read()

        _preserve_export(case, zip_content, review=review)

        shutil.rmtree(temp_parent)

    except Exception:
        logging.exception("Export failed for case %s", case_id)
        shutil.rmtree(temp_parent, ignore_errors=True)
        case.export_status = Case.ExportStatus.ERROR
        case.save(update_fields=["export_status"])


def delete_cases_past_retention_date():
    """Delete all cases whose retention_review_date is in the past."""
    if not getattr(settings, "AUTO_CASE_DELETION_ENABLED", True):
        return "Automatic case deletion is disabled."

    today = timezone.now().date()

    cases_to_delete_qs = Case.objects.filter(retention_review_date__lt=today)
    count = cases_to_delete_qs.count()

    if count == 0:
        message = "No cases are due for deletion."
        logger.info(message)
        return message

    logger.info(f"Found {count} case(s) due for deletion.")

    deleted_case_refs = []
    for case in cases_to_delete_qs.iterator():
        case_ref = case.case_reference
        logger.info(
            f"Deleting case {case_ref} "
            + f"(Retention Date: {case.retention_review_date})"
        )
        case.delete()
        deleted_case_refs.append(case_ref)
        logger.info(f"Successfully deleted case {case_ref}.")

    return (
        f"Successfully deleted {len(deleted_case_refs)} "
        + f"case(s): {', '.join(deleted_case_refs)}."
    )


TERMINAL_CASE_STATUSES = [
    Case.Status.COMPLETED,
    Case.Status.CLOSED,
    Case.Status.WITHDRAWN,
    Case.Status.UNDER_REVIEW,
    Case.Status.ERROR,
]


def delete_original_files_past_threshold():
    """Clear original_file on documents whose case is terminal and was last updated beyond the threshold."""
    if not getattr(settings, "DELETE_ORIGINAL_FILES", False):
        return "Original file deletion is disabled."

    days = getattr(settings, "DELETE_ORIGINAL_FILES_AFTER_DAYS", 30)
    threshold = timezone.now() - timedelta(days=days)

    documents = Document.objects.filter(
        case__status__in=TERMINAL_CASE_STATUSES,
        case__updated_at__lt=threshold,
    ).exclude(original_file="")

    # Delete each file from storage explicitly — a bulk .update() would only
    # clear the DB reference and leave the sensitive originals orphaned on
    # disk (django-cleanup relies on save/delete signals).
    count = 0
    for document in documents.iterator():
        document.original_file.delete(save=False)
        document.original_file = ""
        document.save(update_fields=["original_file"])
        count += 1

    logger.info(
        "Deleted original files for %d document(s) (case terminal > %d days).",
        count,
        days,
    )
    return f"Deleted original files for {count} document(s)."
