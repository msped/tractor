# Architecture

This document describes the technical architecture of Tractor.

## Tech Stack

| Component      | Technology                                                                    |
|----------------|-------------------------------------------------------------------------------|
| Frontend       | Next.js 15 (React 19), Material-UI v7                                         |
| Backend        | Django 5.2, Django REST Framework                                             |
| Database       | PostgreSQL 15                                                                 |  
| Task Queue     | django-q2                                                                     |
| NLP            | SpanCat (spaCy 3.8), GLiNER (HuggingFace), Microsoft Presidio, Gemma (Ollama) |
| Authentication | better-auth, JWT                                                              |

## Project Structure

```bash
tractor/
├── frontend/src/
│   ├── app/                    # Next.js App Router pages
│   │   └── (dashboard)/        # Grouped route with shared layout
│   ├── components/             # React components
│   ├── services/               # API client wrappers
│   └── api/apiClient.js        # Axios instance with auth interceptor
├── backend/                    # Django project settings
├── cases/                      # Django app: Case, Document, Redaction models
├── authentication/             # Django app: JWT + Microsoft Entra ID auth
└── training/                   # Django app: Model training, spaCy integration
```

## Data Flow

1. **Document Upload**: User uploads document → stored in media/originals
2. **Text Extraction**: python-docx (DOCX) or pdfplumber (PDF) extracts text and structure
3. **Entity Recognition (Four-model pipeline)**:
    - **SpanCat** identifies OPERATIONAL and THIRD_PARTY spans from the trained custom model (optional — skipped gracefully if no model trained yet)
    - **GLiNER** identifies **THIRD_PARTY** spans (names, orgs, locations, DOB, addresses) using a zero-shot model from HuggingFace
    - **Presidio** identifies structured **THIRD_PARTY** PII (phone, email, NHS, postcode, NI) and structured **OPERATIONAL** refs (crime references, collar numbers) via pattern recognisers
    - **Gemma** (via Ollama) performs contextual analysis of the document text to identify disclosable information based on the system prompt (optional — skipped if `OLLAMA_ENABLED` is `False`)
    - Results are deduplicated with priority: **Custom Presidio > SpanCat > Presidio > GLiNER > Gemma**
4. **Data Subject Filtering**: Entities matching the case's data subject name or DOB are excluded from suggestions
5. **User Review**: User accepts/rejects redactions in the UI. Adjacent same-type spans are automatically merged into compound display items for easier review. Merged items can be split and reviewed individually.
6. **Export**: WeasyPrint generates PDF exports with redactions applied. Each completed export is preserved as an `Export` row and captured as a `RedactionSnapshot` (a complete, restorable copy of the redaction set); `Case.export_file` becomes a pointer to the latest package.
7. **Disclosure lock**: Once a case has any `Export`, human redaction decision writes are rejected at the `RedactionQuerySet` choke point unless an `InternalReview` is open. System writes (snapshot restore, DS_INFO propagation, initial processing) are exempt.
8. **Internal review**: Opening a review moves the case to `UNDER_REVIEW` and unlocks its redactions in place; completing re-exports (new `Export` + snapshot) and re-locks, while abandoning restores the latest snapshot and re-locks. See the [Internal Review user guide](../user-guide/internal-review.md).
9. **Training**: Accepted redactions from completed documents feed into the SpanCat training pipeline

### When processing dies

A processing run that can't finish leaves its document in `ERROR`, never stuck in `PROCESSING`:

- **Timeout.** django-q raises its task timeout (`Q_CLUSTER["timeout"]`, 1800 s) as `TimeoutException`, a `SystemExit`, which `except Exception` misses. `cases.tasks.process_document_and_create_redactions` catches it as well, marks the document and re-raises.
- **A killed worker** (out of memory, restart, deploy) records nothing. The `mark_stalled_processing` sweep runs every 5 minutes. It marks `ERROR` any `PROCESSING` document whose run started more than the timeout plus 5 minutes ago. A document still queued has no start time and is left alone; the queue lives in Postgres and survives restarts. There is no sweep at worker start-up, because with more than one worker container it would mark live runs.
- **A re-delivered task.** django-q re-delivers a task whose worker died without reporting a result after `retry` (7500 s). A task that failed is acknowledged at once (`ack_failures`), so it isn't run again. `start_processing` clears `processing_started_at`, so a run that finds it already set is a re-delivery. It marks `ERROR` instead of processing again, because the first attempt may have saved its suggestions already.

The reason is read back from django-q's `Task` row for the document's `processing_task_id` (`cases.processing_errors.processing_error`), so there's no column for it. django-q prunes successful `Task` rows but keeps failed ones, so each way a run ends in `ERROR` ends its task as a failure: the no-text and re-delivery paths raise `ProcessingFailed` after marking the document. A failure message starting with django-q's timeout wording is `timed_out`, our own messages are `no_text` or `interrupted`, any other failure is `failed`, and no row (or a successful one) is `interrupted`. The API gives the reason as `processing_error`; the failure text is never passed on, because its traceback can hold document text.

Recurring jobs are `Schedule` rows written from `post_migrate` (`cases/schedules.py`); django-q has no setting for them. The sweep's successful runs aren't saved, so 288 runs a day don't push other tasks' history out of django-q's 250-row limit.

### The training window

SpanCat training runs on the CPU inside one of the django-q workers and peaks at about 16GB of RAM. Every worker also keeps the models it loaded while processing documents, about 3.6GB each on a GPU host. To stop a training run from running the host out of memory, document processing is held while a run is live, and the workers' memory is freed before training begins. This period is the **training window**. It is always on and has no setting.

**Open and closed.** The window is open while `TrainingControl.is_running` is true: a run has claimed the training slot and its heartbeat is fresh. It opens when `train_model` claims the slot in a worker, not when the task is queued or scheduled. It closes when the run releases the slot in its `finally` block, whether it finished, failed or was stopped. A run that is killed outright stops holding once its heartbeat is older than `STALE_AFTER` (15 minutes), without anything clearing it.

**Holding documents.** While the window is open:

- `Document.start_processing`, the single enqueue point for uploads and resubmits, sets the document to `WAITING` ("Waiting for training") instead of queueing it.
- The processing task checks the window when it starts, before loading any models, and sets `WAITING` if it is open. This covers documents queued before the window opened. The check and the document's start time are written under a lock on the `TrainingControl` row, so a run can't claim the slot in between. Locks are always taken in the same order, `TrainingControl` row first and then `Document` row, so the two paths can't deadlock.
- Cancelling a `WAITING` document makes it `UNPROCESSED`, so it isn't released later.
- Exports and every other task run as normal. Only document processing is held.

**Waiting for running documents.** Once the run has claimed the slot, it waits until `Document.being_processed()` is empty: documents that are `PROCESSING` and have a start time. A queued document has no start time and holds no memory, so the run doesn't wait for it. Its task holds it as `WAITING` when a worker picks it up. While it waits, the run keeps its heartbeat fresh and honours Stop, and the Training page shows how many documents it is waiting for. The wait counts against training's 7200-second task timeout. That leaves plenty of room, because a processing task can't outlive the 1800-second cluster timeout.

**Freeing worker memory** (`training/worker_memory.py`). Dropping a worker's cached models frees at most about 1.3GB, because the rest is held by the process itself. Restarting it frees about 3.6GB. A django-q worker can only be restarted from inside: after each task, django-q2's worker loop calls `rss_check()`, which reads `Conf.MAX_RSS`, and leaves cleanly if it is over the limit. A task that sets `Conf.MAX_RSS = 1` therefore makes its own worker leave once the task's result is queued. The sentinel starts a replacement, which loads no models until its next document. A test pins this behaviour, so a django-q2 upgrade that changes it fails loudly. Never kill an idle worker from outside. An idle worker holds the task queue's read lock while it waits on the queue, so killing it deadlocks the whole cluster.

1. The run queues one `recycle_idle_worker` task for each other worker (`workers - 1`).
2. Each recycle task records its process ID in a `WorkerRecycle` row, then waits until every recycle task has been picked up, or 30 seconds pass. Waiting together means each idle worker takes exactly one. Without it, one worker could finish its task and take a second one, and another idle worker would keep its models. A worker busy with an export doesn't hold the others up for longer than the 30 seconds.
3. The run waits up to 60 seconds for the recycle tasks' results. If not all of them arrive in time, it logs a warning and trains anyway.
4. The training worker can't restart itself before training, because it is the one running it. It drops its own cached models instead: GLiNER, SpanCat and the Presidio snapshot with its spaCy model. Then it runs `gc` and, on a CUDA host, empties PyTorch's GPU cache. About 2.3GB stays behind.
5. The run logs the memory available to it, using the container's cgroup limit when that is lower than the host's figure, and then trains.

When the run ends, however it ends, `train_model` also sets `Conf.MAX_RSS = 1` in its `finally` block. The training worker then restarts too, handing back what is left of the training peak.

**Releasing.** After releasing the slot, `train_model`'s `finally` block starts every `WAITING` document through `start_processing`, oldest upload first. It releases the slot first, because otherwise `start_processing` would only hold them again. If releasing fails, the error is logged rather than raised, so it can't hide a training error. The `release_waiting_documents` job in `cases/schedules.py` runs every 5 minutes as a backstop. It starts `WAITING` documents when no run is live, and does nothing while one is. After a killed run, held documents start within about 20 minutes: the stale heartbeat plus the job interval.

**A killed run's task.** django-q deletes a task's queue row only when the task finishes, and a worker that takes a task locks its row until pickup plus `retry` (7500 s). A killed run never finishes, so django-q would start it again about two hours later. The `forget_abandoned_training_run` job (`training.tasks.forget_abandoned_run`, every 5 minutes) removes it once the run's heartbeat is stale. It removes only rows a worker took no later than the dead run claimed the slot. A row still waiting in the queue, or one a worker took since, is a new run and stays. The Training page's status ignores the same rows, so it stops saying training is in progress as soon as the heartbeat goes stale. A killed run also leaves an empty model folder in `nlp_models/`, because it never reaches the clean-up in its `except` block.

**No memory check before training.** Training doesn't refuse or delay itself when free memory looks low. Its peak depends on the span-length ceiling and the corpus, so any fixed threshold would be a guess, and it could refuse training on a host where it fits. With processing held and the other workers restarted, training is by far the largest process, so it is the one the kernel's out-of-memory killer picks. The available-memory log line shows whether a failed run was short of memory, and [Operations](../running/operations.md#training-and-memory) states what training needs.

**What users see.** A held document shows a "Waiting for training" chip, and the document list keeps polling it until it starts. The case page shows a banner while the window is open. Its data comes from `GET /api/training-window`, which any signed-in user can read, because the training status endpoint is for administrators only.

## API Endpoints

All endpoints are prefixed with `/api/`.

### Authentication (`/api/account/`)

These are Django's own auth/token/API-key endpoints. Browser-facing session
management (sign-in, get-session, sign-out) lives under `/api/auth/` and is
handled by better-auth on the Next.js frontend, not Django.

| Method | Endpoint           | Description                             |
|--------|--------------------|-----------------------------------------|
| POST   | `/login`           | Login with username/password            |
| POST   | `/logout`          | Logout current user                     |
| GET    | `/user`            | Get current user details                |
| POST   | `/token/verify`    | Verify JWT token                        |
| POST   | `/token/refresh`   | Refresh JWT token                       |
| POST   | `/microsoft`       | Microsoft Entra ID callback             |
| GET    | `/api-keys`        | List active API keys (admin only)       |
| POST   | `/api-keys`        | Generate a new API key (admin only)     |
| DELETE | `/api-keys/<id>`   | Revoke an API key (admin only)          |

### Cases (`/api/cases`)

| Method | Endpoint                  | Description                 |
|--------|---------------------------|-----------------------------|
| GET    | `/cases`                  | List all cases              |
| POST   | `/cases`                  | Create a new case           |
| GET    | `/cases/<case_id>`        | Get case details            |
| PATCH  | `/cases/<case_id>`        | Update case                 |
| DELETE | `/cases/<case_id>`        | Delete case                 |
| POST   | `/cases/<case_id>/export` | Generate disclosure package |

### Disclosure & Internal Review (`/api/cases/<case_id>/...`)

| Method | Endpoint                              | Description                                            |
|--------|---------------------------------------|--------------------------------------------------------|
| GET    | `/exports`                            | List preserved disclosure packages (newest per row)    |
| GET    | `/exports/<export_id>/diff`           | Redaction diff of an export vs the preceding one       |
| GET    | `/diff`                               | Live redactions vs the latest disclosure snapshot      |
| POST   | `/reviews`                            | Open an internal review (unlock disclosed redactions)  |
| POST   | `/reviews/complete`                   | Complete the review — re-export and re-lock            |
| POST   | `/reviews/abandon`                    | Abandon the review — restore snapshot and re-lock      |

### Documents (`/api/cases/...`)

| Method | Endpoint                                         | Description             |
|--------|--------------------------------------------------|-------------------------|
| GET    | `/cases/<case_id>/documents`                     | List documents in case  |
| POST   | `/cases/<case_id>/documents`                     | Upload document(s)      |
| GET    | `/cases/documents/<document_id>`                 | Get document details    |
| PATCH  | `/cases/documents/<document_id>`                 | Update document         |
| DELETE | `/cases/documents/<document_id>`                 | Delete document         |
| POST   | `/cases/documents/<document_id>/resubmit`        | Resubmit for processing |
| GET    | `/cases/<case_id>/document/<document_id>/review` | Get document for review |

### Redactions (`/api/cases/document/...`)

| Method | Endpoint                                        | Description                                   |
|--------|-------------------------------------------------|-----------------------------------------------|
| GET    | `/cases/document/<document_id>/redaction`       | List redactions                               |
| POST   | `/cases/document/<document_id>/redaction`       | Create redaction                              |
| GET    | `/cases/document/redaction/<id>`                | Get redaction details                         |
| PATCH  | `/cases/document/redaction/<id>`                | Update redaction (accept/reject)              |
| DELETE | `/cases/document/redaction/<id>`                | Delete redaction                              |
| POST   | `/cases/document/redaction/<id>/context`        | Add/update context                            |
| PATCH  | `/cases/document/<document_id>/redactions/bulk` | Bulk accept/reject/retype multiple redactions |
| GET    | `/cases/document/redaction/<id>/propagation`    | Preview case-wide DS_INFO propagation         |
| POST   | `/cases/document/redaction/<id>/propagation`    | Apply case-wide DS_INFO propagation           |

### Models & Training (`/api/...`)

| Method | Endpoint                  | Description               |
|--------|---------------------------|---------------------------|
| GET    | `/models`                 | List trained models       |
| GET    | `/models/<id>`            | Get model details         |
| POST   | `/models/<id>/set-active` | Activate a model          |
| POST   | `/training/run-now`       | Trigger manual training   |
| GET    | `/training-docs`          | List training documents   |
| POST   | `/training-docs`          | Upload training document  |
| GET    | `/schedules`              | List training schedules   |
| POST   | `/schedules`              | Create training schedule  |
| GET    | `/training-runs`          | List training run history |
| GET    | `/training-window`        | Whether document processing is held for training (any signed-in user) |
| GET    | `/llm-prompt-settings`    | Get LLM system prompt     |
| PATCH  | `/llm-prompt-settings`    | Update LLM system prompt  |

## Authentication Flow

Tractor supports two authentication methods, both enforced at the DRF layer.

### JWT (Interactive Users)

1. The Next.js frontend authenticates via **better-auth** using either username/password credentials or **Microsoft Entra ID** OAuth2.
2. On login, better-auth calls `POST /api/auth/login` (or `POST /api/auth/microsoft`) and stores the Django-issued JWT access token and the user's `isAdmin` flag in the session. The refresh token is stored in an `httpOnly` `django_rt` cookie. The session (including `isAdmin`) is cached as a signed JWE cookie — no database round-trip is needed to verify the session on subsequent requests. After a successful credential login, `authClient.$store.notify("$sessionSignal")` is called explicitly to trigger `useSession()` to re-fetch, since better-auth's built-in `atomListeners` only cover its own sign-in endpoints.
3. `SessionContext` syncs the access token from the better-auth session into the Axios client via `setClientToken`. All frontend API calls include `Authorization: Bearer <access_token>`. The `isAdmin` field is read directly from `session.user.isAdmin` (camelCase) — this matches the field name in both the cookie cache and the database, avoiding a stale-cache mismatch.
4. The access token is valid for 60 minutes. On a `401` response, `apiClient.js` calls `POST /api/auth/refresh-django-token`, which reads the `django_rt` cookie and exchanges it with Django via `POST /api/auth/token/refresh`. The new token is cached and the original request is retried automatically.
5. DRF authenticates the request via `rest_framework_simplejwt.authentication.JWTAuthentication`.

### API Key (External Services / Machine-to-Machine)

1. An administrator generates an API key via the Settings page (admin-only card) or Django Admin. The key is stored as a **SHA-256 hash** — the raw value is shown once and never persisted.
2. External services include the key as `Authorization: Api-Key <key>`.
3. `authentication.authentication.APIKeyAuthentication` hashes the incoming key and looks it up in the `APIKey` table. On match, `request.user` is set to the `api_service` system account.
4. `CaseListCreateView.perform_create` attributes the case to `api_service`, providing stable authorship independent of staff changes.
5. API keys are permanent until revoked (`is_active = False`). Only `is_staff` users can create or revoke keys; API keys themselves authenticate as `api_service` (non-staff) and therefore cannot manage other keys.

### Authentication Class Order

Both classes are listed in `DEFAULT_AUTHENTICATION_CLASSES` in `backend/settings/base.py`. DRF tries them in order:

| Priority | Class                  | Triggers on                |
|----------|------------------------|----------------------------|
| 1        | `APIKeyAuthentication` | `Authorization: Api-Key …` |
| 2        | `JWTAuthentication`    | `Authorization: Bearer …`  |

A class that returns `None` passes control to the next in line. A class that raises `AuthenticationFailed` short-circuits all subsequent classes and returns a 401 response.

## Entity Recognition

Tractor uses a four-model pipeline. All models run on every document and their results are merged and deduplicated.

### SpanCat (Trained Model)

A custom SpanCat (Span Categorisation) model. It can identify both:

- **OPERATIONAL** — reference numbers, case IDs, and other domain-specific operational patterns, learned from accepted case redactions (OP_DATA type only)
- **THIRD_PARTY** — PII patterns learned exclusively from manually annotated training documents; accepted PII redactions from cases are excluded to avoid reinforcing GLiNER errors

SpanCat is loaded as a singleton (`SpanCatModelManager`) and takes the **second-highest priority** in deduplication, after custom Presidio recognizers. If no SpanCat model has been trained yet, this step is skipped and the system falls back to GLiNER + Presidio. Trained models are stored in `nlp_models/`.

Long documents run through SpanCat in pieces (`training/extractors/spancat_extractor.py`). The ngram suggester proposes every span up to the ceiling, so memory grows with the length of what the model is given. A 97k-character document needed 12.4GB of GPU memory in one call. The document is tokenised once and divided into windows of 1,500 tokens. Each piece is its window, plus 64 tokens of context before it, and the ceiling plus 64 tokens after it. A span belongs to the piece its first token falls in. A span's score depends only on its own tokens and the encoder's four tokens of context either side, so the pieces give exactly the spans a whole-document run would. The spans are put back in the order a whole-document run lists them, all one-token spans first, then two-token spans, and so on. Deduplication keeps the first of two overlapping SpanCat spans, so that order decides which one wins. Pieces run one at a time, because batching them through `nlp.pipe` would bring back the whole document's peak.

#### Training Code Layout

SpanCat training is split in two so that it can run with or without the application:

- **`training/spancat.py`** — the training itself, independent of Django. Building the pipeline, aligning annotations to tokens, dividing over-long annotations, and the epoch loop with early stopping. Nothing here reads the database, the settings module or the clock. Two callbacks let a caller reach in: `should_stop(stage)`, which raises to abandon a run, and `on_epoch(record)`, for progress.
- **`training/tasks.py`** — everything that belongs to the application. Collecting the corpus from `TrainingDocument` and case `Redaction` rows, claiming the single training slot, honouring a Stop from the UI via `TrainingControl`, and registering the finished model.

#### Span-Length Ceiling

`SPANCAT_MAX_SPAN_TOKENS` (default 40) sets the ngram suggester's maximum size, which is a hard ceiling on what the model can predict: a gold annotation longer than it is never proposed as a candidate, so it cannot be learned and counts as a false negative at evaluation. Raising it costs roughly linear extra time but grows peak memory considerably faster, and worsens the negative-to-positive candidate ratio — so a higher ceiling is not automatically better, and the trade-off is worth measuring rather than guessing.

`scripts/sweep_spancat.py` measures it. It trains at several ceilings and reports precision, recall, F1, wall clock and peak RSS for each, needing only a folder of highlighted DOCX files — no database, settings, queue or containers — so the sweep can run on a machine rented for the purpose:

```bash
# What share of annotations each ceiling could never predict (seconds, no training)
uv run scripts/sweep_spancat.py --docs ~/training_docs --corpus-only

# Train at three ceilings and compare them
uv run scripts/sweep_spancat.py --docs ~/training_docs --ceilings 20,40,64 --out sweep/
```

Run it through `uv run` (or an activated venv) rather than `./scripts/sweep_spancat.py` — the shebang is `/usr/bin/env python3`, which on a fresh server is the system interpreter and has none of the dependencies.

Each ceiling trains in its own subprocess, so its peak memory is its own rather than the high-water mark of every run before it, and a ceiling killed for exhausting memory does not take the other results with it. Results land in `sweep/results.json` and `sweep/summary.md`, with each model at `sweep/ceiling_<n>/model`.

Always run `--corpus-only` first. It takes seconds, proves the corpus arrived and parses, and reports the coverage half of the trade-off — which is often enough to settle the question without training anything.

##### Measured results (2026-10-25)

On a DigitalOcean 4-vCPU/32GB dedicated droplet, against a 127-document corpus of 18,492 annotations:

| Ceiling | P | R | F1 | Peak RSS | Train | Spans split |
| --- | --- | --- | --- | --- | --- | --- |
| 40 | 0.9808 | 0.9601 | 0.9704 | 16.0 GB | 34.8 min | 221 |
| 56 | 0.9824 | 0.9618 | 0.9720 | 26.5 GB | 46.7 min | 83 |
| 64 | — | — | OOM-killed | >31.2 GB | — | 60 |

Memory, not time, is the binding constraint: roughly 0.5GB per ceiling token at this corpus size, and it scales with the corpus too. 56 bought +0.0016 F1 — a handful of spans on a 25-document dev set — for 66% more memory, so **40 remains the default**. 64 needs a 48-64GB machine and recovers 23 more annotations than 56; it is not worth chasing.

##### Running it on a rented machine

```bash
# macOS: COPYFILE_DISABLE stops BSD tar writing a ._ sidecar per file
COPYFILE_DISABLE=1 tar czf ~/sweep-docs.tgz -C "$DOCS" .
scp ~/sweep-docs.tgz root@<ip>:/root/

# on the droplet — libpq-dev is required or psycopg2 fails to build
apt-get update && apt-get install -y git curl build-essential tmux libpq-dev python3-dev libffi-dev
curl -LsSf https://astral.sh/uv/install.sh | sh && . $HOME/.local/bin/env
git clone <repo> /root/sweep && cd /root/sweep && uv sync --frozen --no-dev
mkdir -p docs && tar xzf /root/sweep-docs.tgz -C docs

uv run scripts/sweep_spancat.py --docs docs --corpus-only --out sweep   # smoke test
tmux new -d -s sweep -c /root/sweep \
  "$HOME/.local/bin/uv run scripts/sweep_spancat.py --docs docs --ceilings 40,56,64 --out sweep 2>&1 | tee sweep.log"
```

The absolute path to `uv` in the tmux command is deliberate: tmux does not start a login shell, so `uv` is not on its `PATH`. A GPU droplet is wasted here: training always runs on the CPU (`build_pipeline` calls `require_cpu()`), because at a ceiling of 40 the first training batch alone needed 18.5GB of GPU memory and ran out on a 20GB card. Pick memory-optimized instead.

Two things to know about comparing the output to a production run: the sweep trains from documents only, so it cannot reproduce a `--source both` run that also drew on case redactions; and `path` is read-only on the models API, so a model trained this way is registered by hand once copied into `nlp_models/`:

```bash
python manage.py shell -c "
from training.models import Model
Model.objects.create(name='ceiling_64', path='/app/nlp_models/ceiling_64',
                     is_active=False, precision=0.97, recall=0.91, f1_score=0.94)"
```

### GLiNER (Third-Party PII — Zero-Shot)

[GLiNER](https://github.com/urchade/GLiNER) is a zero-shot generalist NER model downloaded from HuggingFace and registered in the database via the `download_model` management command. It identifies **THIRD_PARTY** entities:

- person names, organisations, locations, dates of birth, addresses

GLiNER is loaded as a singleton (`GLiNERModelManager`). The model ID stored in the database is the HuggingFace model identifier (e.g. `urchade/gliner_medium-v2.1`). `training/loader.py` maps that ID to a local directory (`nlp_models/urchade_gliner_medium_v2_1/`) and loads it with `local_files_only=True` when present, downloading only when it is missing. That directory has no `Model` row of its own, so any cleanup keyed on `Model.path` must leave it alone. Long texts are chunked to stay within the model's ~1500 character token limit per chunk.

### Presidio (Pattern-Based)

[Microsoft Presidio](https://microsoft.github.io/presidio/) is a rule-based detection framework using custom pattern recognisers. It runs two separate analyzers:

**THIRD_PARTY analyzer:**

| Recogniser                        | Entities detected                   |
|-----------------------------------|-------------------------------------|
| Built-in (spaCy `en_core_web_sm`) | PHONE_NUMBER, EMAIL_ADDRESS, UK_NHS |
| Custom pattern                    | UK postcodes                        |
| Custom pattern                    | National Insurance numbers          |

**OPERATIONAL analyzer:**

| Recogniser     | Entities detected                            |
|----------------|----------------------------------------------|
| Custom pattern | Crime reference numbers (e.g. `42/12345/24`) |
| Custom pattern | Police collar numbers (e.g. `PC 1234`)       |

Analyzer engines are built lazily inside an immutable `PresidioSnapshot` (`training/extractors/presidio_provider.py`). One snapshot is acquired per document via `PresidioEngineProvider.get_instance().acquire_snapshot()`, which fingerprints the custom-recognizer tables (a content hash) and swaps in a fresh snapshot whenever the config has changed — in every process, with no signals involved.

#### Custom Recognizers

Administrators can extend the Presidio analyzers with organisation-specific patterns via the Settings page (**Custom Recognizers** card). Each `CustomRecognizer` defines an entity label and one or more detection methods:

- **Pattern**: a regex with a confidence score, validated against the Presidio scoring rules
- **Deny list**: a fixed list of strings to match exactly (e.g. known officer names or case codes)

Custom recognizers are stored in the `CustomRecognizer`, `CustomPattern`, and `CustomDenyListItem` models in the `training` app and managed via the CRUD API at `/api/model-management/custom-recognizers/`. Freshness is comparison-based: each document acquires a Presidio snapshot whose fingerprint is a content hash of the recognizer tables, so any edit — including bulk updates that bypass `save()` — takes effect on the next document processed in both the web and qcluster worker processes, with no restart required.

### Gemma (Contextual AI — LLM)

[Gemma](https://ollama.com/library/gemma4) (`gemma4:e4b` by default; see [Choosing a model](../running/configuration.md#choosing-a-model)) is a locally-hosted LLM served via [Ollama](https://ollama.com/). Unlike the other three models, Gemma does not use pattern-matching or trained NER — it reads the document text and reasons about what information would be disclosable given the context.

Gemma takes the lowest priority in deduplication. Spans it produces are labelled with `source=LLM` and displayed in the review sidebar with an **AI (Contextual)** badge.

Its Operational Data fills the text the other detectors leave uncovered, instead of being dropped on any overlap: see step 5 of [Deduplication](#deduplication) and [ADR-0005](../adr/0005-gemma-fills-gaps.md).

This stage is **optional**. Set `OLLAMA_ENABLED=False` to disable it. Document processing continues with the other three models if Ollama is unavailable.

Large documents are automatically split into overlapping chunks (`OLLAMA_CHUNK_SIZE` / `OLLAMA_CHUNK_OVERLAP`) before being sent to Ollama, with character offsets corrected before results are merged.

Ollama answers `OLLAMA_NUM_PARALLEL` requests at a time (1 by default) and queues the rest, so the workers take turns rather than queueing inside it. Before each chunk, a worker takes one of `OLLAMA_MAX_CONCURRENT` Postgres advisory locks, sends the chunk while holding it, and releases it once the reply is in. If none is free, it waits in Postgres's lock queue (`pg_advisory_lock` under a 5-second `lock_timeout`, then checks for a cancel and queues again). Postgres hands a released lock to a request already waiting and puts new requests behind those, so a worker that has just sent a chunk can't take the lock straight back: documents processing at once take turns chunk by chunk. Polling with `pg_try_advisory_lock` was tried first, and the worker that had just released won nearly every time, so one document held Ollama for its whole run. The read timeout (`OLLAMA_TIMEOUT`) therefore covers only Gemma's own work. Previously a chunk queued behind other documents' chunks could time out before Gemma reached it. An advisory lock locks no table or row, and a crashed worker's lock is released with its connection. Because turns go chunk by chunk, no wait lasts longer than a few chunks whatever the document sizes. A cancelled run stops waiting within 5 seconds.

The system prompt sent to Gemma is configurable from the Settings page (**Contextual AI Prompt** card) and stored in the `LLMPromptSettings` singleton model. Changing the prompt takes effect on the next document processed.

### GPU Acceleration

During document processing, GLiNER and SpanCat use the best available compute device. GLiNER picks it with `_get_device()` and SpanCat with `use_gpu_if_available()`, both in `training/loader.py`:

| Device | Condition                        | Models benefiting      |
|--------|----------------------------------|------------------------|
| CUDA   | NVIDIA GPU available             | GLiNER, SpanCat        |
| MPS    | Apple Silicon (no CUDA)          | GLiNER only            |
| CPU    | Fallback                         | GLiNER, SpanCat        |

SpanCat needs `cupy` for CUDA, which is installed on Linux x86_64 only. On the GPU it routes its memory through PyTorch's allocator, so it shares one pool with GLiNER. On an RTX 4000 Ada it ran 4.8× faster than on the CPU, with identical spans. It doesn't use MPS: thinc runs only PyTorch layers there, and these pipelines have none.

Presidio stays on the CPU. Its recognizers are patterns and checksums, and its spaCy model (`en_core_web_sm`) only supplies tokens and context words, which a GPU doesn't speed up.

SpanCat training always runs on the CPU. See the sweep notes above for why.

Training on a larger GPU is possible but isn't shipped, and hasn't been tested. It would mean `build_pipeline` calling `use_gpu_if_available()` instead of `require_cpu()`. Batches start at 4 documents and grow by 0.1% per batch, so over a 12-epoch run on the current corpus they only reach about 5 documents. The 18.5GB first batch therefore gives a rough guide: a card with about 40GB or more should cope at a ceiling of 40, and ceiling 56 needs more. The card would also need to be free during training, because in production the workers' models and Gemma already take about 15GB of it.

For Ollama (Gemma), GPU acceleration is handled at the container/host level — see the [deployment guide](../running/deployment.md#choose-the-compose-files).

### Deduplication

After all four models run (five pipeline stages, since Presidio runs once for custom recognizers and once for its built-ins), overlapping spans are deduplicated with this priority order:

1. Custom Presidio results are kept in full (admin-configured patterns always win)
2. SpanCat results are added where they don't overlap custom Presidio spans — with one exception: if a SpanCat prediction **strictly contains** a custom Presidio span of the same label (e.g. SpanCat produces "OIC / HUGHES, R. #0723222" while Presidio only caught "HUGHES, R. #0723222"), SpanCat's wider span replaces the narrower Presidio one. This lets the trained model capture surrounding context without being clipped.
3. Built-in Presidio results are added where they don't overlap either of the above
4. GLiNER results are added where they don't overlap any of the above
5. Gemma **fills the gaps** with its Operational Data (see [ADR-0005](../adr/0005-gemma-fills-gaps.md)). A Gemma Operational Data span that overlaps nothing is added whole. One that overlaps anything is cut into the runs of characters that no span covers. Spans from any detector, of any type, block, as do span-rule spans. Each run is trimmed of surrounding whitespace and separator punctuation (the characters the removal export treats as nothing between two redactions) and added as its own suggestion. A whole span or a piece is added only if, trimmed, it has a letter or digit and is at least `GEMMA_GAP_FILL_MIN_CHARS` long (default 30). Gemma spans are taken in order, and what is kept covers later ones, so its pieces never overlap. Gemma's Third-Party PII does not fill gaps: it is added only where it doesn't overlap anything.

The superset extension rule is intentionally limited to the SpanCat stage. Lower-priority extractors (GLiNER, Gemma) cannot widen higher-priority matches, and Gemma's gap-filling never relabels or re-suggests text another detector marked.

A gap-fill piece has `source=LLM`, label `OPERATIONAL` and its own offsets. From there it is an ordinary suggestion. A piece trimmed more than two characters from a neighbouring same-type span shows as a separate item in review. A piece a reviewer accepts is human-accepted Operational Data and feeds SpanCat training.

Span rules run before deduplication (see [Role-dependent Fields](#role-dependent-fields)). Spans a rule adds outrank every stage. Any detector span overlapping one is dropped, except Gemma's Operational Data, which is cut around it as above.

### Role-dependent Fields

Some fields of a record are disclosable only when the data subject holds a particular role on it (see `GLOSSARY.md`). `ExtractionPipeline` takes an optional list of span rules, which run on every detector's output **before** priority deduplication. A rule can drop detector spans and add spans of its own, which outrank every detector. `build_default_pipeline` attaches one rule, the occurrence-report rule in `training/span_rules.py`, built for the case's data subject.

The rule logic is generic. The occurrence-report wording is declarative rule data (`OCCURRENCE_REPORT`): the `Involved persons:` section heading, the role `Person reporting`, and the field labels `Reported time:`, `Summary:` and `Original Incident Report:`.

- **Recognition.** A document with no `Involved persons:` section is not an occurrence report, so the rule does nothing. With one section the rule runs. With two or more, the document holds several records and the role is unknown.
- **Reading the role.** Each line in the section is a person entry: a name, optional bracketed codes, then ` / `-separated roles and details. A part containing a colon (`DOB: ...`) is a detail, and one part can combine roles with semicolons (`Person reporting; Victim`). The date of birth is read with the identity matcher's own date formats (`parse_dob` in `cases/identity.py`), so long-form dates such as `2 January 1960` count. The name and date of birth go through the identity matcher, and only an unambiguous match counts as the data subject; a partial name with a matching date of birth is a match. The data subject holds the role if it is among the roles on every matching line. No matching line, an ambiguous match, a line with no role, or matching lines that disagree all give an unknown role. A line whose date of birth is present but unreadable gives an unknown role whenever its name matches the data subject at all, so a name alone never confirms them.
- **Field extent.** A field starts at its label at the beginning of a line. It runs to just before the next label line or blank line, so a value that wraps onto following lines is included. A label line starts with a capitalised word, has at most four words before the colon, and has whitespace or the end of the line after it (`Officer in charge:`). So a wrapped value line such as `advised as follows: the matter…` stays part of the value, as does a label that appears mid-line (`Closure Summary:`).
- **Edge-crossing spans.** In both branches below, a detector span that crosses a field's edge is first trimmed to its part outside the field, with one piece on each side it reaches out of, and surrounding whitespace dropped. So neither branch's decision spills onto the text around the field.
- **The data subject is the reporting person.** From every detector's output, the rule drops each span within a field that either reaches into its label or covers its whole value. Spans strictly inside the value are kept. Because this happens before deduplication, a third party named in the summary by a lower-priority detector still wins once SpanCat's whole-line span is gone. No redaction row records the disclosure.
- **Not the reporting person, or unknown.** The rule adds one `THIRD_PARTY` span per field, covering label and value, with entity type `ROLE_DEPENDENT_FIELD`. That type is outside the attribution whitelist, so DS resolution never reattributes it, and it becomes a pending Third-Party PII suggestion with no rationale.

Configurable per-instance rules, and per-team rules once teams exist, are the intended future. See [ADR-0001](../adr/0001-role-dependent-fields-as-committed-rule-data.md) and [ADR-0002](../adr/0002-teams-not-modelled-yet.md).

### Merged Display Items

Adjacent or near-adjacent spans of the **same type** (within a 2-character gap by default) are automatically merged into a single compound display item in the review sidebar. This reduces noise when, for example, a first name and surname are detected as separate spans.

Merged items show all underlying span IDs and can be split back into individual items by the user from the sidebar.

All merge *rules* live on the backend in `cases/span_merging.py` — the single source of truth for both the review display rule and the export removal-collapse rule. The review API ships a status-independent `merge_structure` block of pair links (`{a, b, type, joiner, blockers}`); the frontend (`frontend/src/utils/partitionMergeGroups.js`) contains only partition mechanics — a pair is activated when both endpoints share a review section, no blocker is in that section, and neither member has been isolated or split by the user. Because pairs depend only on span positions and types, accept/reject decisions re-partition locally without a round-trip; span geometry changes (create/delete/trim) trigger a background revalidation via `GET .../redaction?include=merge_structure`.

### Data Subject Filtering

Entities matching the case's `data_subject_name` or `data_subject_dob` are automatically excluded from redaction suggestions. This includes:

- Full name matches (case-insensitive)
- Individual name parts (e.g., "John" or "Doe" from "John Doe")
- Word-set subset matching — the filter handles inverted name formats such as "COOPER, ALEX" matching a stored name of "Alex Cooper"
- DOB in common date formats (DD/MM/YYYY, YYYY-MM-DD, D Month YYYY, etc.)

The data subject's own information should remain visible in the document. Users can still manually mark text as DS_INFORMATION, which propagates across all documents in the case via `find_and_flag_matching_text_in_case()`.

## Export Font

The export font controls the typeface used in the HTML body of every WeasyPrint-generated PDF. Fonts are defined as a curated list of web-safe choices on the `DocumentExportSettings` singleton model in `cases/models.py`.

### How It Works

1. `DocumentExportSettings.FontFamily` is a `TextChoices` enum — the database stores the short key (e.g. `arial`) and the model exposes a `font_family_css` property that returns the full CSS font stack string (e.g. `Arial, sans-serif`).
2. `_generate_pdf_from_document()` in `cases/services.py` reads `export_settings.font_family_css` and injects it into the HTML `<body style="font-family: ...">` tag before passing the HTML to WeasyPrint.
3. The `DocumentExportSettingsSerializer` includes `font_family` so it is readable and writable via the settings API endpoint.
4. The frontend `DocumentExportSettingsCard` renders a MUI `Select` dropdown populated with the same choices.

### Adding a New Font

1. **Add the choice** to `DocumentExportSettings.FontFamily` in `cases/models.py`:

    ```python
    ROBOTO = "roboto", "Roboto"
    ```

2. **Add the CSS stack** to `DocumentExportSettings._FONT_CSS`:

    ```python
    "roboto": "Roboto, sans-serif",
    ```

3. **Ensure the font is available on the server.** WeasyPrint renders PDFs server-side, so the font must be installed on the host OS (e.g. via a system package). Web-safe fonts (Arial, Georgia, etc.) are already present on most Linux distributions. For custom fonts, install the font files and verify WeasyPrint can find them via `fontconfig`.

4. **Generate and apply a migration:**

    ```bash
    python manage.py makemigrations cases
    python manage.py migrate
    ```

5. **Add a `MenuItem`** to the `Select` in `DocumentExportSettingsCard.js`:

    ```jsx
    <MenuItem value="roboto">Roboto</MenuItem>
    ```

6. Update the Cypress test `mockSettings` and `defaultSettings` objects and add a test case if needed.
