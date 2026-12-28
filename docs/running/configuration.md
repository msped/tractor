# Configuration

Tractor is configured through two env files: `.env` for Docker Compose, the backend and the worker, and `frontend/.env` for the frontend. [Deployment](deployment.md#3-configure) covers the settings every server needs. This page lists all of them.

---

## How settings take effect

Containers read the env files when they are created, not when they restart. After changing either file, run:

```bash
docker compose up -d
```

with no service name, so Compose recreates every service that reads the file: `backend`, `worker` and `db` for `.env`, and `frontend` for `frontend/.env`. `docker compose restart` keeps the old values, and so does `up -d backend` for the services it doesn't name, so a worker left on the old `.env` behaves differently from the backend.

---

## Backend (`.env`)

### Core

| Variable                 | Description | Default |
|--------------------------|-------------|---------|
| `DJANGO_SETTINGS_MODULE` | Settings module. Must be `backend.settings.production`: the worker and management commands otherwise use the development settings | Required |
| `SECRET_KEY`             | Django secret key. Tractor won't start without it | Required |
| `JWT_SIGNING_KEY`        | Signs the API's access tokens. Tractor won't start without it | Required |
| `ALLOWED_HOSTS`          | Comma-separated hostnames Tractor answers to. Include `backend`, as the frontend container calls the backend directly, and `localhost` for the checks in [Deployment](deployment.md#6-check-its-working) | Required |
| `FRONTEND_ORIGIN`        | Public origin the frontend is served from, such as `https://tractor.example.org`. Used for the Microsoft sign-in callback and as the only allowed CORS origin | Required |
| `USE_HTTPS`              | Redirects HTTP to HTTPS, sends HSTS for one year and marks cookies secure-only. Set to `false` only for a test deployment served over plain HTTP | `true` |
| `LOG_LEVEL`              | Level for Tractor's own log messages: `DEBUG`, `INFO`, `WARNING` or `ERROR` | `INFO` |

### Database

Set either `DATABASE_URL` or the `POSTGRES_*` variables. `DATABASE_URL` takes priority if both are set.

| Variable            | Description | Default |
|---------------------|-------------|---------|
| `DATABASE_URL`      | Connection URL, such as `postgresql://tractor:<password>@db.example.org:5432/tractor`. Characters in the password that have a meaning in URLs, such as `@`, `/` or `:`, must be percent-encoded | — |
| `POSTGRES_DB`       | Database name | Required without `DATABASE_URL` |
| `POSTGRES_USER`     | Database user | Required without `DATABASE_URL` |
| `POSTGRES_PASSWORD` | Database password | Required without `DATABASE_URL` |
| `POSTGRES_HOST`     | Database host. Use `db` for the bundled container | `localhost` |
| `POSTGRES_PORT`     | Database port | `5432` |

### Docker Compose

Docker Compose reads these from `.env` itself. Tractor doesn't use them.

| Variable             | Description | Default |
|----------------------|-------------|---------|
| `COMPOSE_FILE`       | Compose files to use, separated by `:`. See [Choose the Compose files](deployment.md#choose-the-compose-files) | `docker-compose.yml`, the development stack |
| `COMPOSE_PROFILES`   | `db` to run the bundled PostgreSQL container | — |
| `NGINX_BIND_ADDRESS` | Host address nginx's port 80 is published on. See [Network access](deployment.md#network-access) | `127.0.0.1` |
| `GUNICORN_WORKERS`   | Gunicorn worker processes for the backend | `3` |
| `GUNICORN_TIMEOUT`   | Seconds before Gunicorn restarts a stuck backend worker | `120` |

### Processing and training

| Variable                  | Description | Default |
|---------------------------|-------------|---------|
| `QCLUSTER_WORKERS`        | Documents the worker processes at once. Each worker process loads its own copy of the models, so on a GPU host the card's memory sets the limit. See [Worker count](operations.md#worker-count) | `4` |
| `GLINER_MODEL` | HuggingFace ID of the GLiNER model that finds names, organisations, places and dates of birth. The backend downloads it when it next starts. Tractor is tested with the default only | `urchade/gliner_medium-v2.1` |
| `DOCLING_MODEL` | HuggingFace ID of the Docling layout model that finds a PDF's headings, paragraphs and tables. The backend downloads it when it next starts. Tractor is tested with the default only | `docling-project/docling-layout-heron` |
| `PDF_STRUCTURE_PAGE_CHUNK` | Pages of a PDF read at a time when finding its headings, paragraphs and tables. Fewer uses less memory on a long PDF. The result is the same. At least 1. See [Long PDFs and memory](operations.md#long-pdfs-and-memory) | `20` |
| `PDF_STRUCTURE_MAX_PAGES` | Longest PDF, in pages, whose headings, paragraphs and tables are found. A longer one is read as plain text, and the worker logs `Reading PDF … as plain text`. `0` reads every PDF as plain text. The default is provisional: it hasn't been timed on a server yet | `200` |
| `SPANCAT_MAX_SPAN_TOKENS` | Longest span, in tokens, a trained model can learn or suggest. Raising it grows training's peak memory quickly. Takes effect on the next training run. See [Span-length ceiling](../dev/training.md#span-length-ceiling) | `40` |

### Contextual AI

| Variable                   | Description | Default |
|----------------------------|-------------|---------|
| `OLLAMA_ENABLED`           | Turns on the contextual AI stage. Needs a GPU | `False` |
| `OLLAMA_HOST`              | Ollama's URL. Tractor refuses any host other than the local host or the bundled `ollama` container | `http://ollama:11434` |
| `OLLAMA_MODEL`             | Model Ollama runs. See [Choosing a model](#choosing-a-model) | `gemma4:e4b` |
| `OLLAMA_CHUNK_SIZE`        | Characters per chunk of document sent to the model | `4000` |
| `OLLAMA_CHUNK_OVERLAP`     | Characters each chunk overlaps the one before | `200` |
| `OLLAMA_NUM_CTX`           | Context window per request, in tokens. Too small and a reply is cut off: the worker logs `Gemma reply cut off` | `16384` |
| `OLLAMA_TIMEOUT`           | Seconds to wait for the model's reply to one chunk, from when the chunk's turn comes. A chunk that times out is skipped and the worker logs `Gemma took longer than`. Check first that [the GPU is in use](operations.md#checking-the-gpu-is-in-use) | `120` |
| `OLLAMA_MAX_CONCURRENT`    | Chunks all workers together send to Ollama at once. See [Sharing Ollama between workers](#sharing-ollama-between-workers) | `1` |
| `GEMMA_GAP_FILL_MIN_CHARS` | Shortest Operational Data suggestion from the contextual AI that's kept, in characters, not counting surrounding whitespace and separator punctuation. The contextual AI's suggestions cover only text the other detectors left, so this drops the scraps left around their marks. Lower keeps more short suggestions for reviewers, higher drops more. In evaluations, suggestions under 30 characters were nearly all outside the text that should have been redacted | `30` |

### Retention and deletion

| Variable                           | Description | Default |
|------------------------------------|-------------|---------|
| `CASE_RETENTION_YEARS`             | Years a case is kept. Read when a case is created, so changing it doesn't move existing cases' retention dates | `6` |
| `AUTO_CASE_DELETION_ENABLED`       | Deletes cases automatically once their retention date has passed | `true` |
| `RETENTION_WARNING_DAYS`           | Days before its retention date that a disclosed case appears on the Retention Review page as upcoming | `30` |
| `DELETE_ORIGINAL_FILES`            | Clears original uploaded files from finished cases | `false` |
| `DELETE_ORIGINAL_FILES_AFTER_DAYS` | Days a finished case must go without changes before its original files are cleared | `30` |

See [How retention works](#how-retention-works) below.

### File storage

| Variable                  | Description | Default |
|---------------------------|-------------|---------|
| `MEDIA_STORAGE`           | Where uploaded documents and export packages are stored: `local`, `s3` or `azure`. See [Media storage](#media-storage) | `local` |
| `AWS_STORAGE_BUCKET_NAME` | S3 bucket | — |
| `AWS_S3_REGION_NAME`      | S3 region | `us-east-1` |
| `AWS_ACCESS_KEY_ID`       | S3 access key | — |
| `AWS_SECRET_ACCESS_KEY`   | S3 secret key | — |
| `AZURE_ACCOUNT_NAME`      | Azure storage account | — |
| `AZURE_ACCOUNT_KEY`       | Azure storage account key | — |
| `AZURE_CONTAINER`         | Azure Blob container | — |

---

## Frontend (`frontend/.env`)

| Variable                              | Description | Default |
|---------------------------------------|-------------|---------|
| `BETTER_AUTH_SECRET`                  | Signs and encrypts sign-in sessions | Required |
| `BETTER_AUTH_URL`                     | Public URL of the site, such as `https://tractor.example.org`. Used for Microsoft sign-in callbacks and to decide whether cookies are secure-only | Required |
| `BETTER_AUTH_MICROSOFT_CLIENT_ID`     | Microsoft Entra application (client) ID. See [Microsoft sign-in](deployment.md#8-microsoft-sign-in-optional) | — |
| `BETTER_AUTH_MICROSOFT_CLIENT_SECRET` | Microsoft Entra client secret | — |
| `BETTER_AUTH_MICROSOFT_TENANT_ID`     | Microsoft Entra tenant ID. Without it, accounts from any tenant can sign in | `common` |

Microsoft sign-in is turned on only when both the client ID and the client secret are set. `docker-compose-prod.yml` sets `INTERNAL_API_HOST`, the backend's address inside Docker, so it doesn't go in this file.

---

## Media storage

By default, uploaded documents and export packages are stored in the `media_volume` Docker volume on the server. To store them in Amazon S3 or Azure Blob Storage instead, set `MEDIA_STORAGE` and the storage's settings in `.env`, then run `docker compose up -d`. The packages for both are already in the image.

Whichever you choose, the browser fetches every file through Tractor: the backend checks the user is signed in, records the download in the audit log, and reads the file from the storage. Keep the bucket or container private, as nothing needs to reach it except Tractor.

Choose before Tractor holds cases. Changing `MEDIA_STORAGE` later doesn't move existing files.

### Amazon S3

```bash
MEDIA_STORAGE=s3
AWS_STORAGE_BUCKET_NAME=your-bucket-name
AWS_S3_REGION_NAME=eu-west-2
AWS_ACCESS_KEY_ID=your-access-key
AWS_SECRET_ACCESS_KEY=your-secret-key
```

The access key needs to read, write and delete objects in the bucket.

### Azure Blob Storage

```bash
MEDIA_STORAGE=azure
AZURE_ACCOUNT_NAME=your-storage-account
AZURE_ACCOUNT_KEY=your-account-key
AZURE_CONTAINER=your-container-name
```

---

## How retention works

Every case gets a retention date when it's created. For an adult data subject, or when no date of birth is recorded, it's `CASE_RETENTION_YEARS` after the case was created. For a minor, it's `CASE_RETENTION_YEARS` after their 18th birthday.

### Automatic case deletion

With `AUTO_CASE_DELETION_ENABLED=true`, the worker deletes every case whose retention date has passed, once a day at 02:00 UTC. Deleting a case removes its documents, redactions, exports and audit history. It can't be undone, so check `CASE_RETENTION_YEARS` meets your organisation's retention obligations before Tractor holds real cases.

With it set to `false`, administrators delete disclosed cases from the **Retention Review** page instead. Cases that were never disclosed aren't listed there, and stay until someone deletes them from their own page. See [Retention Review](../user-guide/retention.md). Administrators can see whether automatic deletion is on in the **Auto Case Deletion** card on the **Settings** page.

Changing the setting needs `docker compose up -d`, like any other.

### Original file deletion

With `DELETE_ORIGINAL_FILES=true`, the worker clears the original uploaded files from finished cases once a day at 02:00 UTC. A case counts as finished when its status is Completed, Closed, Withdrawn, Under Review or Error, and it hasn't changed for `DELETE_ORIGINAL_FILES_AFTER_DAYS` days.

Review and exports keep working, as they use the text Tractor extracted, which is kept in the database. A cleared original can't be recovered.

---

## Contextual AI

The contextual AI runs a language model in the `ollama` container, on the same server. It needs a GPU, and is off until `OLLAMA_ENABLED=True`. [Deployment](deployment.md#5-pull-the-contextual-ai-model) covers pulling the model.

### Choosing a model

The standard model is `gemma4:e4b`, the default for `OLLAMA_MODEL`. The default prompt, `OLLAMA_NUM_CTX`, `OLLAMA_TIMEOUT` and `GEMMA_GAP_FILL_MIN_CHARS` were all tuned against it, and it's what these docs assume. It used about 5GB of GPU memory at the default `OLLAMA_NUM_CTX`.

You can use any model Ollama serves, for example a smaller one such as `gemma3:1b` on a GPU with less memory. It will be quicker but less thorough. Pull it with `python manage.py download_models --ollama=<name>`, set `OLLAMA_MODEL` to match, and expect to retune:

- **The prompt** (Settings page, **Contextual AI Prompt**): models differ in how literally they follow it.
- **`OLLAMA_NUM_CTX` and `OLLAMA_CHUNK_SIZE`**: a model that thinks before answering needs room for its reasoning.
- **`OLLAMA_TIMEOUT`**: larger models and slower hosts need longer per chunk.
- **`GEMMA_GAP_FILL_MIN_CHARS`**: a model that marks passages differently leaves different leftovers.

Tractor asks the model for a JSON answer in a fixed schema, with each passage typed `OP_DATA` or `PII`. A model that can't keep to that schema returns nothing usable, and may need changes to `detection/extractors/gemma_extractor.py`.

### Chunks and time limits

Tractor sends a document to the model in chunks of `OLLAMA_CHUNK_SIZE` characters. All of a document's chunks run inside one background task, which stops after 30 minutes, so keep chunks per document × `OLLAMA_TIMEOUT` well below that.

`OLLAMA_NUM_CTX` has to hold the prompt, the chunk, the model's reasoning and its answer. Models that think before answering, such as `gemma4:e4b`, can use most of Ollama's usual 4,096-token default on reasoning alone and stop without an answer. When that happens the worker logs `Gemma reply cut off at the … context limit` and that chunk adds no suggestions. Raise `OLLAMA_NUM_CTX`, or lower `OLLAMA_CHUNK_SIZE` on a host short of memory, as a larger context uses more of it.

### Sharing Ollama between workers

The workers take turns at Ollama. A worker sends a chunk only while it holds one of `OLLAMA_MAX_CONCURRENT` slots, so `OLLAMA_TIMEOUT` measures the model's own work, not time spent waiting behind other documents' chunks. `docker-compose-prod.yml` sets Ollama's `OLLAMA_NUM_PARALLEL` from `OLLAMA_MAX_CONCURRENT`, so the two always match: set only `OLLAMA_MAX_CONCURRENT`.

More slots pay off when several documents process at once. A document's chunks go to the model one after another, so a document processing alone takes as long with 3 slots as with 1. On a 20GB card, three long documents (26 chunks each) processing together took 1,601–1,772 seconds with 1 slot, close to the 30-minute limit, because each spent most of that waiting for its turn. With `OLLAMA_MAX_CONCURRENT=3` they took 984–1,032 seconds. Each chunk ran about 1.7× slower sharing the GPU (38 seconds on average, at most 70, against an `OLLAMA_TIMEOUT` of 120), and the GPU peaked at about 17.3GB in use.

Each extra slot needs its own context in GPU memory: the model took about 1.5GB more with 3 slots than with 1. Check `nvidia-smi` with every worker busy before raising it. With four workers' SpanCat and GLiNER and the model loaded, a 20GB card had about 5GB free.

### Ollama settings in `docker-compose-prod.yml`

- **`OLLAMA_KEEP_ALIVE=-1`** keeps the model loaded instead of unloading it after 5 idle minutes. Loading it again took 55 seconds on the first chunk after a quiet spell. The cost is that the model holds its GPU memory all the time. It still loads once whenever the `ollama` container is created or restarted, so the first document after that takes about 50 seconds longer.
- **`LLAMA_ARG_CACHE_RAM=0`** turns off Ollama's prompt cache. By default it grows to 8GB of the server's RAM as documents are processed, and restarting the workers doesn't free it. Each document is different, so it saved about 1 second a chunk at most, and it left training without enough memory on a 32GB server (see [Training and memory](operations.md#training-and-memory)). With it off, Ollama stayed at about 4GB instead of 10–11GB, and its log says `prompt cache is disabled`.
