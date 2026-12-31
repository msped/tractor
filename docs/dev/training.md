# Model Training

This page covers how Tractor trains its SpanCat model: what it learns from, how the code is laid out, how training shares the server with document processing, and the span-length ceiling. For training from an administrator's point of view, see the [Model Training user guide](../user-guide/training.md).

## What it learns from

A run collects its corpus from two sources (`collect_training_data_detailed` in `training/tasks.py`), each on its own or both together:

- **Training documents**: Word files uploaded on the Training page, with the text to learn highlighted in colours that map to labels (`HIGHLIGHT_COLOR_TO_LABEL`). Every one is used on every run.
- **Case redactions**: from up to 500 of the most recently uploaded completed documents. Only `Redaction.objects.trainable()` counts: redactions a person accepted, excluding Data Subject Information and anything withheld under an exemption template marked not trainable. Of those, only Operational Data becomes a label. Third-Party PII is left out because it starts as GLiNER's suggestions, and training on them would teach SpanCat GLiNER's mistakes.

**Control documents are left out.** The collector skips any training document or case document whose text matches a control document, and logs how many. Texts match when `text_hash` (`detection/extraction.py`) is the same, which ignores case and spacing. This is the check that counts, because it runs on the text the model is about to learn from. `evaluation/overlap.py` also refuses matching uploads in both directions, so an administrator finds out early. A control document is compared with case documents only from runs that succeeded or are still running, since no other run left a model behind. Hashes are stored on `TrainingDocument` and `ControlDocument`, and rows from before they existed are hashed the first time they're needed.

Text a run doesn't label stays in its document, where SpanCat reads it as a negative. So a redaction a reviewer missed teaches the model that the text is fine.

Each run shuffles its examples and holds back a random fifth to score the model, so scores from different runs aren't measured on the same documents. A new model isn't used until an administrator activates it.

## Code layout

Training is split in two so it can run with or without the application:

- **`training/spancat.py`**: the training itself, independent of Django. Building the pipeline, aligning annotations to tokens, dividing over-long annotations, and the epoch loop with early stopping. Nothing here reads the database, the settings module or the clock. Two callbacks let a caller reach in: `should_stop(stage)`, which raises to abandon a run, and `on_epoch(record)`, for progress.
- **`training/tasks.py`**: everything that belongs to the application. Collecting the corpus from `TrainingDocument` and case `Redaction` rows, claiming the single training slot, honouring a Stop from the UI via `TrainingControl`, and registering the finished model.

## Recording a run

`train_model` creates a `TrainingRun` row as soon as it claims the training slot, with status `running`, and records how the run ended:

- **succeeded**: the new model is linked to the row.
- **skipped**: the corpus had fewer than `MIN_TRAINING_EXAMPLES` (75) examples. Nothing was trained.
- **stopped**: Stop was pressed, at any stage from waiting for documents onwards.
- **failed**: an exception. The task still re-raises it, so the traceback reaches django-q and the worker log.
- **abandoned**: the run was killed outright, so it couldn't record anything itself. See below.

The run's source documents (`TrainingRunTrainingDoc`, `TrainingRunCaseDoc`) are linked as soon as the corpus is collected, so a run that ends any other way still shows what it collected. A training document is only marked `processed` when the run succeeds.

A run refused because another is live gets no row. The outcome is written before the slot is released, so a row is only left `running` by a run that was killed outright.

`close_abandoned_runs` relies on that. A row that's `running` while no run is live (`TrainingControl.is_running` is false) belongs to a killed run, so it marks the row `abandoned`, with `finished_at` set to the run's last heartbeat. Two places call it:

- The `forget_abandoned_training_run` job, every 5 minutes, whether or not there's a queue row to remove. A killed run shows as abandoned within about 20 minutes: the stale heartbeat plus the job interval.
- `_claim_run`, before it overwrites the dead run's heartbeat and before the new run's row exists.

It locks the `TrainingControl` row while it checks and writes, so a new run can't claim the slot in between and have its own row marked. Rows are saved one at a time rather than with `update()`, so the change reaches the audit log like every other outcome.

`error` holds the reason for a run that didn't succeed. `failure_reason` writes it from the exception's type, never from its message: spaCy's alignment errors quote document text, and `TrainingRun` is registered with auditlog, so the message could put case data in both. A known failure (`MemoryError`, `OSError` with `ENOSPC`) gets a fixed message, and anything else gets the exception's class name and a pointer to the worker log. Add a case to `failure_reason` to give another failure its own message.

The Training page's banner shows a toast when the run it was watching ends failed or abandoned. It reads `latest_run` from the status endpoint, and compares it with the latest run when it started watching. A queued run stopped before it starts gets no row, so without that comparison the banner would announce an older run's failure. An abandoned run usually isn't marked until after the banner has stopped watching, so it rarely gets a toast; its history row turns red when the job marks it.

## Scoring on the control set

Runs can't be compared by their own scores, because each is measured on a different fifth of its own examples. `evaluation.tasks.score_model` runs any model over the control set instead. ADR-0008 records what is counted and why; `evaluation/scoring.py` does the counting. It then scores the whole detection process with that model in it (ADR-0009).

- **When.** A successful run queues a score for its new model if there are control documents (`score_new_model`). It does so after releasing the training slot and the documents held by the training window, so they go first. Failing to queue it doesn't change the run's outcome. Administrators can also score one model, or every model with either set of figures missing or out of date.
- **One at a time.** Several scores run as a chain: each task queues the next when it finishes, so they take one worker between them.
- **Which model.** It loads the model it was given from its own folder, not through `SpanCatModelManager`, which holds the active one. It uses the same device as document processing.
- **The whole process.** `evaluation/whole_process.py` runs a control document through the same code as a case document: `extract_entities_from_text` on the original file, `resolve_spans`, and `find_buried_identity` for the data subject's name inside a wider span. `build_default_pipeline` is given the model being scored (`spancat_nlp`) and `contextual_ai=False`. If the file no longer gives the text stored at upload, the highlights' offsets can't be trusted, so it fails with a reason. A document without a data subject is left out. One Presidio snapshot serves every document, so a recognizer edited part-way doesn't mix two configurations.
- **Memory.** The worker drops its cached models first and restarts afterwards (`training/worker_memory.py`). `POST /models/<id>/score` returns 409 while a training run is live, and a score that was already queued when a run started is recorded as failed.
- **Activating.** `evaluation/comparison.py` decides whether `set-active` needs confirming. A model with nothing marked or highlighted has no figure for that share, which counts as 0 here. It warns and never blocks (ADR-0008). Only the trained model's figures are compared.
- **Recording.** Each attempt is a `ModelScore` row with the raw counts per document for the trained model and the whole process, and a fingerprint for each. The figures are worked out from the counts when read. The trained model's are saved first, while the score is still running, so an attempt that fails or is killed after that keeps them. A set is out of date when its fingerprint isn't the one in `ControlDocument.current_fingerprints()`. The trained model's covers the documents' text and highlights. The whole process's also covers the data subjects, the custom recognizers and `GLINER_MODEL`. A change to the code, such as a built-in pattern or a span rule, isn't covered, so score the models again after an upgrade that changes detection.
- **Failures.** A problem in the whole process is recorded in `whole_process_error`, and the score still succeeds. `failure_reason` writes the reason from the exception's type. The exception isn't raised again and its message isn't logged, because it could quote a control document. A killed worker can't record anything, so a score that has run for longer than the task time limit (`Q_CLUSTER["timeout"]`) is shown as failed. One that hasn't started is given until `Q_CLUSTER["retry"]`, because it may only be waiting behind documents or other scores. That is also when django-q delivers a killed worker's task again, which carries on with the rest of the chain.

## The training window

SpanCat training runs on the CPU inside one of the django-q workers and peaks at about 16GB of RAM. Every worker also keeps the models it loaded while processing documents, about 3.6GB each on a GPU host. To stop a training run from running the host out of memory, document processing is held while a run is live, and the workers' memory is freed before training begins. This period is the **training window**. It's always on and has no setting.

**Open and closed.** The window is open while `TrainingControl.is_running` is true: a run has claimed the training slot and its heartbeat is fresh. It opens when `train_model` claims the slot in a worker, not when the task is queued or scheduled. It closes when the run releases the slot in its `finally` block, whether it finished, failed or was stopped. A run that's killed outright stops holding once its heartbeat is older than `STALE_AFTER` (15 minutes), without anything clearing it.

**Holding documents.** While the window is open:

- `Document.start_processing`, the single enqueue point for uploads and resubmits, sets the document to `WAITING` ("Waiting for training") instead of queueing it.
- The processing task checks the window when it starts, before loading any models, and sets `WAITING` if it's open. This covers documents queued before the window opened. The check and the document's start time are written under a lock on the `TrainingControl` row, so a run can't claim the slot in between. Locks are always taken in the same order, `TrainingControl` row first and then `Document` row, so the two paths can't deadlock.
- Cancelling a `WAITING` document makes it `UNPROCESSED`, so it isn't released later.
- Exports and every other task run as normal. Only document processing is held.

**Waiting for running documents.** Once the run has claimed the slot, it waits until `Document.being_processed()` is empty: documents that are `PROCESSING` and have a start time. A queued document has no start time and holds no memory, so the run doesn't wait for it. Its task holds it as `WAITING` when a worker picks it up. While it waits, the run keeps its heartbeat fresh and honours Stop, and the Training page shows how many documents it's waiting for. The wait counts against training's 7,200-second task timeout. That leaves plenty of room, because a processing task can't outlive the 1,800-second cluster timeout.

**Freeing worker memory** (`training/worker_memory.py`). Dropping a worker's cached models frees at most about 1.3GB, because the rest is held by the process itself. Restarting it frees about 3.6GB. A django-q worker can only be restarted from inside: after each task, django-q2's worker loop calls `rss_check()`, which reads `Conf.MAX_RSS`, and leaves cleanly if it's over the limit. A task that sets `Conf.MAX_RSS = 1` therefore makes its own worker leave once the task's result is queued. The sentinel starts a replacement, which loads no models until its next document. A test pins this behaviour, so a django-q2 upgrade that changes it fails loudly. Never kill an idle worker from outside. An idle worker holds the task queue's read lock while it waits on the queue, so killing it deadlocks the whole cluster.

1. The run queues one `recycle_idle_worker` task for each other worker (`workers - 1`).
2. Each recycle task records its process ID in a `WorkerRecycle` row, then waits until every recycle task has been picked up, or 30 seconds pass. Waiting together means each idle worker takes exactly one. Without it, one worker could finish its task and take a second one, and another idle worker would keep its models. A worker busy with an export doesn't hold the others up for longer than the 30 seconds.
3. The run waits up to 60 seconds for the recycle tasks' results. If not all of them arrive in time, it logs a warning and trains anyway.
4. The training worker can't restart itself before training, because it's the one running it. It drops its own cached models instead: GLiNER, SpanCat and the Presidio snapshot with its spaCy model. Then it runs `gc` and, on a CUDA host, empties PyTorch's GPU cache. About 2.3GB stays behind.
5. The run logs the memory available to it, using the container's cgroup limit when that's lower than the host's figure, and then trains.

When the run ends, however it ends, `train_model` also sets `Conf.MAX_RSS = 1` in its `finally` block. The training worker then restarts too, handing back what's left of the training peak.

**Releasing.** After releasing the slot, `train_model`'s `finally` block starts every `WAITING` document through `start_processing`, oldest upload first. It releases the slot first, because otherwise `start_processing` would only hold them again. If releasing fails, the error is logged rather than raised, so it can't hide a training error. The `release_waiting_documents` job in `cases/schedules.py` runs every 5 minutes as a backstop. It starts `WAITING` documents when no run is live, and does nothing while one is. After a killed run, held documents start within about 20 minutes: the stale heartbeat plus the job interval.

**A killed run's task.** django-q deletes a task's queue row only when the task finishes, and a worker that takes a task locks its row until pickup plus `retry` (7,500 s). A killed run never finishes, so django-q would start it again about two hours later. The `forget_abandoned_training_run` job (`training.tasks.forget_abandoned_run`, every 5 minutes) removes it once the run's heartbeat is stale, and marks the run's `TrainingRun` abandoned (see [Recording a run](#recording-a-run)). It removes only rows a worker took no later than the dead run claimed the slot. A row still waiting in the queue, or one a worker took since, is a new run and stays. The Training page's status ignores the same rows, so it stops saying training is in progress as soon as the heartbeat goes stale. A killed run also leaves an empty model folder in `nlp_models/`, because it never reaches the clean-up in its `except` block.

**No memory check before training.** Training doesn't refuse or delay itself when free memory looks low. Its peak depends on the span-length ceiling and the corpus, so any fixed threshold would be a guess, and it could refuse training on a host where it fits. With processing held and the other workers restarted, training is by far the largest process, so it's the one the kernel's out-of-memory killer picks. The available-memory log line shows whether a failed run was short of memory, and [Operations](../running/operations.md#training-and-memory) states what training needs.

**What users see.** A held document shows a "Waiting for training" chip, and the document list keeps polling it until it starts. The case page shows a banner while the window is open. Its data comes from `GET /api/training-window`, which any signed-in user can read, because the training status endpoint is for administrators only.

## Span-length ceiling

`SPANCAT_MAX_SPAN_TOKENS` (default 40) sets the ngram suggester's maximum size, which is a hard ceiling on what the model can predict: a gold annotation longer than it is never proposed as a candidate, so it can't be learned and counts as a false negative at evaluation. Raising it costs roughly linear extra time but grows peak memory considerably faster, and worsens the ratio of negative to positive candidates. So a higher ceiling isn't automatically better, and the trade-off is worth measuring rather than guessing.

`scripts/sweep_spancat.py` measures it. It trains at several ceilings and reports precision, recall, F1, wall clock and peak RSS for each, needing only a folder of highlighted DOCX files (no database, settings, queue or containers), so the sweep can run on a machine rented for the purpose:

```bash
# What share of annotations each ceiling could never predict (seconds, no training)
uv run scripts/sweep_spancat.py --docs ~/training_docs --corpus-only

# Train at three ceilings and compare them
uv run scripts/sweep_spancat.py --docs ~/training_docs --ceilings 20,40,64 --out sweep/
```

Run it through `uv run` (or an activated venv) rather than `./scripts/sweep_spancat.py`. The shebang is `/usr/bin/env python3`, which on a fresh server is the system interpreter and has none of the dependencies.

Each ceiling trains in its own subprocess, so its peak memory is its own rather than the high-water mark of every run before it, and a ceiling killed for exhausting memory doesn't take the other results with it. Results land in `sweep/results.json` and `sweep/summary.md`, with each model at `sweep/ceiling_<n>/model`.

Always run `--corpus-only` first. It takes seconds, proves the corpus arrived and parses, and reports the coverage half of the trade-off, which is often enough to settle the question without training anything.

### Measured results (2026-10-25)

On a DigitalOcean 4-vCPU/32GB dedicated droplet, against a 127-document corpus of 18,492 annotations:

| Ceiling | P | R | F1 | Peak RSS | Train | Spans split |
| --- | --- | --- | --- | --- | --- | --- |
| 40 | 0.9808 | 0.9601 | 0.9704 | 16.0 GB | 34.8 min | 221 |
| 56 | 0.9824 | 0.9618 | 0.9720 | 26.5 GB | 46.7 min | 83 |
| 64 | — | — | OOM-killed | >31.2 GB | — | 60 |

Memory, not time, is the binding constraint: roughly 0.5GB per ceiling token at this corpus size, and it scales with the corpus too. 56 bought +0.0016 F1, a handful of spans on a 25-document dev set, for 66% more memory, so **40 remains the default**. 64 needs a 48–64GB machine and recovers 23 more annotations than 56; it isn't worth chasing.

### Running it on a rented machine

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

The absolute path to `uv` in the tmux command is deliberate: tmux doesn't start a login shell, so `uv` isn't on its `PATH`. A GPU droplet is wasted here, because training always runs on the CPU (see [Training on a GPU](#training-on-a-gpu)). Pick memory-optimised instead.

Two things to know about comparing the output to a production run. The sweep trains from documents only, so it can't reproduce a `--source both` run that also drew on case redactions. And `path` is read-only on the models API, so a model trained this way is registered by hand once copied into `nlp_models/`:

```bash
python manage.py shell -c "
from detection.models import Model
Model.objects.create(name='ceiling_64', path='/app/nlp_models/ceiling_64',
                     is_active=False, precision=0.97, recall=0.91, f1_score=0.94)"
```

## Training on a GPU

Training always runs on the CPU: `build_pipeline` calls `require_cpu()`. At a ceiling of 40 the first training batch alone needed 18.5GB of GPU memory and ran out on a 20GB card.

Training on a larger GPU is possible but isn't shipped, and hasn't been tested. It would mean `build_pipeline` calling `use_gpu_if_available()` instead of `require_cpu()`. Batches start at 4 documents and grow by 0.1% per batch, so over a 12-epoch run on the current corpus they only reach about 5 documents. The 18.5GB first batch therefore gives a rough guide: a card with about 40GB or more should cope at a ceiling of 40, and ceiling 56 needs more. The card would also need to be free during training, because in production the workers' models and Gemma already take about 15GB of it.
