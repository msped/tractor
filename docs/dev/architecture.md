# Architecture

This page is an overview of how Tractor fits together. Each part has its own page in the Developer Guide.

## Tech stack

| Component      | Technology |
|----------------|------------|
| Frontend       | Next.js 15 (React 19), Material UI v7 |
| Backend        | Django 5.2, Django REST Framework |
| Database       | PostgreSQL |
| Task queue     | django-q2, using the database as its broker |
| Detection      | SpanCat (spaCy 3.8), GLiNER (HuggingFace), Microsoft Presidio, Gemma (Ollama) |
| PDF export     | WeasyPrint |
| Authentication | better-auth (frontend), Simple JWT and API keys (backend) |

## Project structure

```text
tractor/
├── frontend/src/
│   ├── app/                  # Next.js App Router pages
│   │   └── (dashboard)/      # Signed-in pages, sharing one layout
│   ├── components/           # React components
│   ├── services/             # API client wrappers
│   └── api/apiClient.js      # Axios instance with the auth interceptor
├── backend/                  # Django project: settings, URLs, media view
├── cases/                    # Cases, documents, redactions, review, export, retention
├── detection/                # Text extraction, detectors, detection pipeline, model loading
├── training/                 # SpanCat training: training documents, runs, the training window
├── evaluation/               # The control set, scoring models on it, the models API
├── authentication/           # Sign-in, Microsoft Entra ID, API keys
├── nginx/                    # Production reverse proxy configuration
└── scripts/                  # Container entrypoint, SpanCat ceiling sweep
```

`detection` never imports from `training` or `evaluation`: `cases`, `training` and `evaluation` all build on it. The one thing it takes from `cases` is the data subject matching in `cases/identity.py`, which the span rules use.

`evaluation` is separate from `training` so that a training run can't pick up control documents by accident. It also serves `/models`, because each model is listed with its score. See [Scoring on the control set](training.md#scoring-on-the-control-set).

## How a document moves through Tractor

1. **Upload.** The file is saved to media storage and `Document.start_processing` queues it for the worker, or holds it while a training run is live. See [Document Processing](processing.md).
2. **Text extraction.** python-docx reads a Word file's paragraphs and tables. Docling finds a PDF's headings, paragraphs and tables, and their text is read from the PDF's text layer. See [Text extraction](processing.md#text-extraction).
3. **Detection.** Four detectors run, span rules adjust their output, and deduplication combines it in priority order: custom recognizers, SpanCat, built-in Presidio, GLiNER, then Gemma filling the gaps. See [Detection Pipeline](detection.md).
4. **Whose information it is.** Each span becomes Third-Party PII, Operational Data, or the data subject's own information, accepted when it matches the case record and pending when it's inferred. See [Whose information it is](detection.md#whose-information-it-is).
5. **Review.** Reviewers accept, reject or add redactions. Neighbouring spans of one type show as one item. See [Review and Export](review-and-export.md).
6. **Export and lock.** WeasyPrint builds the disclosure PDFs, the case's redactions are snapshotted, and the case locks until an internal review opens it. See [Review and Export](review-and-export.md#export).
7. **Training.** Accepted Operational Data feeds the next SpanCat training run, and the new model is scored on the control set if there is one. See [Model Training](training.md).
8. **Retention.** Once its retention date passes, the case is deleted, automatically or by an administrator, with its documents and audit history. See [Recurring jobs](processing.md#recurring-jobs).

## The rest of the Developer Guide

| Page | Covers |
|------|--------|
| [Document Processing](processing.md) | Statuses, text extraction, cancelling, failures, recurring jobs |
| [Detection Pipeline](detection.md) | The detectors, span rules, deduplication, data subject attribution, GPU use |
| [Model Training](training.md) | The training corpus, the training window, the span-length ceiling |
| [Review and Export](review-and-export.md) | Merged items, export, the disclosure lock, internal review, export fonts |
| [API and Authentication](api.md) | Every endpoint, sign-in and API keys |
| [Testing](testing.md) | Writing and running tests |
