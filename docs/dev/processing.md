# Document Processing

This page covers the background task that turns an uploaded document into suggestions: how text is extracted, the statuses a document moves through, cancelling, what happens when processing dies, and the recurring jobs. For what the detectors do with the text, see [Detection Pipeline](detection.md).

## Statuses

`Document.start_processing` is the single place uploads and re-submits queue a document. It queues `cases.tasks.process_document_and_create_redactions` on django-q, which runs it in the `worker` container.

| Status | Meaning |
|--------|---------|
| `UNPROCESSED` | Not queued, or cancelled |
| `WAITING` | Held while a training run is live; started automatically when it ends. See [The training window](training.md#the-training-window) |
| `PROCESSING` | Queued, or running once it has a start time (`processing_started_at`) |
| `READY` | Suggestions are ready for review |
| `COMPLETED` | Review is finished |
| `ERROR` | Processing failed. See [When processing dies](#when-processing-dies) |

A document keeps three times for its latest run. A resubmit starts them again.

| Time | Set when |
|------|----------|
| `processing_queued_at` | `start_processing` queues the document, or holds it for a training run. A held document keeps this time when it's released, so its wait includes the time it was held |
| `processing_started_at` | A worker starts the run |
| `processing_finished_at` | The run ends, or its failure is noticed |

Queued to started is the wait, and started to finished is the time taken. Documents queued before `processing_queued_at` was added have no value for it, so their wait isn't known.

## What administrators can list

Two administrator-only endpoints list documents across every case (`cases/processing_list.py`), one for those in progress and one for those whose latest run has ended. The [Processing page](../user-guide/processing.md) reads them in that order, so a document that finishes between the two is never missing from both. Each document has a state, worked out on the server:

| State | Document |
|-------|----------|
| `running` | `PROCESSING` with a start time |
| `queued` | `PROCESSING` without a start time |
| `waiting` | `WAITING` |
| `finished` | `READY` or `COMPLETED`, with a finish time |
| `error` | `ERROR`, with a finish time |

`UNPROCESSED` documents, which include cancelled ones, aren't listed. Nor are documents processed before the finish time was recorded.

The lists come from `Document` rows, not django-q's tables. django-q writes a `Task` row only when a task ends, prunes the successful ones, and counts time in the queue as part of a task's duration. It also means a deleted case's documents leave the lists with it. The queries leave out the extracted text, tables and structure, which are large.

An `interrupted` document's finish time is when the failure was noticed, not when its worker died, so it doesn't give the time taken.

## Text extraction

The text the detectors read is built once per document, and the same walk produces the text that training reads, so training and processing can't disagree about what a document says (`detection/extraction.py`).

- **Word (`.docx`)**: python-docx walks the document body in order. Paragraphs, with headings and their levels, and tables, with their cell structure, are kept. Empty and hidden paragraphs are skipped. Headers, footers, footnotes, comments and images aren't read.
- **PDF** (`detection/pdf_structure.py`): Docling's layout model finds the headings, paragraphs and tables in reading order, and its table model finds each table's rows, columns, merged cells and cell boxes. The result has the same shape as a Word file's. See [ADR-0007](../adr/0007-pdf-layout-from-docling-text-from-the-text-layer.md).
    - **Text comes from the text layer.** Each item's text is read with pdfium inside the box Docling drew, not taken from Docling. A line ending in a hyphen joins the next with the hyphen kept. In a PDF whose text layer keeps the space at a word wrap, a line that reaches its column's right edge without a space was split mid-word, so it joins the next directly. Every other line break is a space.
    - **Headings come from size.** A PDF has no paragraph styles, so Docling judges headings by their look and calls a short bold line followed by text a section header. Word only calls a paragraph a heading when it has a heading style. So a heading's text is compared with the body text's: much larger is level 1, down to level 4 for slightly larger, and a "heading" no larger than the body text (a bold label) is a paragraph, as it is in the Word file the PDF came from.
    - **Left out:** page headers and footers, as for Word, and pictures.
    - **Table borders.** Docling doesn't report them, so they come from the lines the page draws, read with pdfium. Programs draw borders as lines, as outlined boxes or as very thin filled boxes, so all three count. Anything in white doesn't. A table has borders when lines run along at least half of it both across and down. That leaves out shaded rows, a line under each row and underlined words. A table over a page break is judged by its first page. Lines that can't be read are logged and count as none.
    - **Running headers Docling misses.** Docling can mark a running header (a protective marking, say) as one on some pages and read it as a heading on others. A body item at a page's top or bottom edge is left out when its text matches something Docling marked as a header or footer, or when it's the outermost text on more than half of the PDF's pages. Less isn't enough: a label or a stock sentence can fall at the edge of two pages by chance, and text left out here isn't reviewed or counted as missing.
    - **Tables across page breaks.** Docling reads one table per page. A table directly after another, on the next page and with as many columns, continues it. Its first row is dropped when it repeats the header. A first row that's the rest of a row the page break cut is joined back on: it has an empty first cell, or an empty cell in a column every other row fills. The row is rejoined line by line, so a word or date the break cut is rejoined by the same rule as within a page. In a table of labels and values, where most of the first column ends in a colon, a first row with a label of its own is always a new row, even with no value. A table with anything between it and the last, or of another width, stays separate, and so does an ordinary table after one of labels and values.
    - **Words and spaces at a box's edge.** Docling's boxes can stop short of a line's end, part-way through its last letter. A letter touching a selected letter on the same line is selected too, so a word the box cuts stays whole. A space belongs to the character before it, so the space that ends a wrapped line counts as well. pdfium adds a space of its own between text on the same baseline, such as the last line of a cell a page break cut and the next cell; at the end of a line, that one is ignored.
    - **Table repair.** In a table without borders, Docling's table model can leave lines of a tall cell out of every cell, or put a tall cell's last line in the row below. Each table is repaired on its own page, before tables across page breaks are merged. Row tops come from the column with the most one-line rows (a type or time column), because a tall column's first line may belong to the row above. Characters inside the table's box that no box took go in the column they fall in, by where the columns start, and in the row whose top is nearest above them. They join that cell's lines from top to bottom, so the usual line rules join them. Lines at the top of a cell that sit above their row's top move up to the cell above when they are nearer its last line than the rest of their own cell. That test keeps a table whose cells are centred in their rows whole: there, a tall cell starts above its row's one-line cells but runs on into its own lines.
    - **Label/value blocks.** Docling reads a block of labels and values with no borders (*Author:* beside a name, *Report time:* beside a time) as text: one paragraph for the lot, or one for each label and each value. `_rebuild_label_tables` finds these blocks from where the text sits on the page and puts a table in their place, after the table repair and before tables across page breaks are merged. It only looks at text items, never at a table Docling found.
        - **A row** starts at a label: the leftmost text, down to a line ending in a colon, with its value starting beside its first line. Its columns alternate label and value, one or two pairs to a row. A label with nothing beside it is a row with an empty value. A two-pair row with a value missing is read against the columns of the block's complete rows, above or below it. With no complete row, it isn't guessed at.
        - **A block** is rows one after another with the same columns, with at least two labels, and values for at least half of them. It ends at a line that runs past where the values start, is in another size of font, or has more space above it than the rows before. That keeps headings, bullets and titles out.
        - **Columns of ordinary text** can look like a block when lines on the left end in a colon. There, a text item runs down one side of the rows: over all of them, or over several on each side. Docling does sometimes read the values of two neighbouring rows as one item, so less than that is still a block.
        - **Across a page break** a block carries on at the top of the next page, so one with a single row over the page is still whole. Lines there with no label that start where a value does are the rest of that value.
        - **An item only partly in a block** keeps its other lines as paragraphs, before or after the table.
    - **Coverage check.** Docling's table model can leave text out of every item, as it did with a passage in a tall cell of a table without borders. Text the table repair can't place, such as lines outside every table's box, is still lost. So the structured text is checked against the text layer. Characters are compared as counts, spaces aside, so how lines were joined doesn't matter. Text left out on purpose counts as accounted for: page headers and footers, running headers, pictures, and a table's header row repeated on a new page. If more than 5 characters are unaccounted for (`_MAX_MISSING_CHARS`), the PDF falls back to plain text. The allowance is a count, not a share, because a name or ID is only a few characters. Every clean PDF tried lost none.
    - **Plain-text fallback.** A PDF falls back to pypdf when it has no text layer, pdfium can't open it, it's over the page limit, Docling can't read it, or the coverage check fails. pypdf gives each page's text, joined by blank lines, marked unstructured. The warning gives the file name, the page count and the reason: the page limit, the exception's type, or how many characters were missing. It never gives the exception's message or any of the text, which can quote the document.
    - **Pages at a time.** Docling's memory grows with the pages it converts at once, so it gets `PDF_STRUCTURE_PAGE_CHUNK` pages (default 20) at a time and only the items found are kept from each chunk. The chunks are put back together before anything above runs, so a table or running header across a chunk's end is handled like one across any page break. Docling itself joins a paragraph a page break cut, when no page header or footer comes between the halves, but not when they fall in different chunks. `_runs_on` applies Docling's rule there, so the chunk size doesn't change the result.
    - **Page limit.** A PDF with more than `PDF_STRUCTURE_MAX_PAGES` pages (default 200) skips layout detection, because detection and the detectors share one task's time limit.
    - **Models.** The layout model, set by `DOCLING_MODEL`, and the table model are downloaded into `nlp_models/docling/` by `manage.py download_models`, and each worker loads them on its first PDF. If either is missing there, Docling fetches its own copies on first use. The fixtures and the clean-up rules above were made with the default layout model. OCR is off.
- **Pasted text** is stored as a `.txt` file and read as it is.

A document with no text, such as a scanned PDF, ends in `ERROR` with the reason `no_text`.

## Cancelling

`POST /api/cases/documents/<id>/cancel` cancels a `PROCESSING` or `WAITING` document and makes it `UNPROCESSED`. A queued task is removed from the queue. A task already running finds its `processing_task_id` cleared: it checks at the start, between chunks of a PDF's pages and between Gemma chunks, stops early, and discards its results. The row lock taken by the cancel orders it against the running task's writes.

## When processing dies

A processing run that can't finish leaves its document in `ERROR`, never stuck in `PROCESSING`:

- **Timeout.** django-q raises its task timeout (`Q_CLUSTER["timeout"]`, 1,800 s) as `TimeoutException`, a `SystemExit`, which `except Exception` misses. `cases.tasks.process_document_and_create_redactions` catches it as well, marks the document and re-raises.
- **A killed worker** (out of memory, restart, deploy) records nothing. The `mark_stalled_processing` sweep runs every 5 minutes. It marks `ERROR` any `PROCESSING` document whose run started more than the timeout plus 5 minutes ago. A document still queued has no start time and is left alone; the queue lives in Postgres and survives restarts. There's no sweep at worker start-up, because with more than one worker container it would mark live runs.
- **A re-delivered task.** django-q re-delivers a task whose worker died without reporting a result after `retry` (7,500 s). A task that failed is acknowledged at once (`ack_failures`), so it isn't run again. `start_processing` clears `processing_started_at`, so a run that finds it already set is a re-delivery. It marks `ERROR` instead of processing again, because the first attempt may have saved its suggestions already.

The reason is read back from django-q's `Task` row for the document's `processing_task_id` (`cases.processing_errors.processing_error`, or `processing_errors` for several documents in one query), so there's no column for it. django-q prunes successful `Task` rows but keeps failed ones, so each way a run ends in `ERROR` ends its task as a failure: the no-text and re-delivery paths raise `ProcessingFailed` after marking the document. A failure message starting with django-q's timeout wording is `timed_out`, our own messages are `no_text` or `interrupted`, any other failure is `failed`, and no row (or a successful one) is `interrupted`. The API gives the reason as `processing_error`; the failure text is never passed on, because its traceback can hold document text.

## Problems that don't stop processing

Part of a run can fail and the document still become ready for review. Each such problem is a `DocumentProcessingIssue` row: the document, a `kind`, and `details` as JSON. The kinds are in `detection/issues.py`.

| Kind | Recorded when | Details |
|------|---------------|---------|
| `TRAINED_MODEL_NOT_LOADED` | A SpanCat model is active but the worker couldn't load it | `model`, and `used_instead` if the worker still had the previous model loaded and used that |
| `CONTEXTUAL_AI_INCOMPLETE` | Gemma lost at least one chunk, or the whole stage failed | `lost` and `total` chunks, or nothing if the stage failed |
| `PDF_READ_AS_TEXT` | A PDF fell back to plain text (see [Text extraction](#text-extraction)) | `reason`: `over_page_limit`, `layout_failed` (or pdfium couldn't open the file) or `text_missing` |

- **Reporting one.** `extract_entities_from_text` takes an optional `on_issue`, called as `on_issue(kind, **details)`. `cases/services.py` passes one in and saves what it was told in the same transaction as the suggestions, so a run that's been cancelled or replaced records nothing. Scoring on the control set doesn't pass one.
- **Details never hold document text**, or an exception's message, which can quote it. Use counts, names and reason codes.
- **Only the latest run's are kept.** `start_processing` and cancelling delete them. No row means no known problem, which includes documents processed before this was recorded.
- **Something turned off isn't a problem.** No active model, `OLLAMA_ENABLED` off and `PDF_STRUCTURE_MAX_PAGES` set to 0 are all normal and record nothing. Nor does a PDF with no text layer, which ends in `ERROR` if nothing could be read from it.
- **Adding a kind** takes an `IssueKind`, a call to `on_issue`, a migration for the new choice, and a message in `frontend/src/utils/processingIssues.js`, which also says whether re-submitting could help.

The API gives them as `processing_issues`. The document list and the review page show them until the document is marked complete, and the Processing page shows them for every finished document.

## Recurring jobs

django-q has no setting for recurring jobs, so they're `Schedule` rows written from `post_migrate` (`cases/schedules.py`), which the backend's `migrate` runs on every start. Each job checks its own setting when it runs, so the rows always exist and turning a job off needs only the setting. New recurring jobs go in `cases/schedules.py`.

| Job | When | What it does |
|-----|------|--------------|
| `delete_old_cases_daily` | Daily, 02:00 UTC | Deletes cases past their retention date, if `AUTO_CASE_DELETION_ENABLED` |
| `delete_original_files_daily` | Daily, 02:00 UTC | Clears original files from finished cases, if `DELETE_ORIGINAL_FILES` |
| `mark_stalled_processing` | Every 5 minutes | Marks documents whose processing died as `ERROR` |
| `release_waiting_documents` | Every 5 minutes | Starts `WAITING` documents when no training run is live |
| `forget_abandoned_training_run` | Every 5 minutes | Removes a killed training run's task from the queue |

django-q keeps only the newest 250 successful `Task` rows, so the 5-minute jobs don't save their successful runs: 288 runs a day would push every other task's history out. Failures are still saved.

Scheduled training is separate: administrators set it on the Training page, and it's a `Schedule` row for `train_model` (`TrainingScheduleViewSet`).
