# Developer Setup

This guide covers setting up a development environment for Tractor.

## Prerequisites

- Python 3.13 or later
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- Node.js 24 (with npm 11 or later)
- PostgreSQL 15 **or** MySQL 8.0+ (see [Database Configuration](#database-configuration))
- Docker (optional, for database)
- [Ollama](https://ollama.com/) (optional, for contextual AI redaction)

## Backend Setup

```bash
# Clone the repository
git clone https://github.com/msped/tractor
cd tractor

# Create and activate virtual environment
uv venv env
source env/bin/activate  # On Windows: env\Scripts\activate

# Install dependencies
uv sync

# Copy environment file
cp .env.example .env

# Run migrations
python manage.py migrate

# Download the GLiNER model (required on first setup)
python manage.py download_model

# Start the development server
python manage.py runserver
```

In a separate terminal, start the task queue:

```bash
python manage.py qcluster
```

## Frontend Setup

```bash
cd frontend

# Install dependencies
npm install

# Copy environment file
cp .env.example .env

# Start the development server
npm run dev
```

The application will be available at `http://localhost:3000`.

## Linting

### Backend linting

```bash
ruff check .          # Run linter
ruff format --check . # Check formatting
ruff format .         # Auto-format code
```

### Frontend linting

```bash
cd frontend
npm run lint          # Run ESLint
```

## Running Tests

### Backend

```bash
python manage.py test                           # Run all tests
python manage.py test cases.tests.test_views    # Run specific module
coverage run manage.py test && coverage report  # With coverage (90% threshold)
```

### Frontend

```bash
cd frontend
npm run cy:run      # Headless
npm run cy:open     # Interactive
npm run cy:test     # With coverage (80% threshold)
```

!!! note
    The pages directory is required by Cypress to stop the following error: ```Error:   x   Using `export * from '...'` in a page is disallowed. Please use `export { default } from '...'` instead.```

## Ollama (Contextual AI)

Tractor can use a locally-hosted LLM via [Ollama](https://ollama.com/) to perform contextual analysis of documents. This is optional — the other three NLP models work without it.

It needs a GPU: an NVIDIA card, or Apple Silicon with Ollama installed natively. Docker on macOS can't reach the Mac's GPU, so the `ollama` container runs on CPU there. On CPU alone Gemma takes minutes per document, which isn't worth it, so leave `OLLAMA_ENABLED` off without a GPU.

### Install and start Ollama

Download and install Ollama from [ollama.com](https://ollama.com/), then pull the model:

```bash
ollama pull gemma4:e4b
```

`gemma4:e4b` is the standard model; see [Choosing a model](#choosing-a-model) before using another.

Ollama must be running before starting the Django server. On macOS it starts automatically as a background service after installation. To verify it is running:

```bash
curl http://localhost:11434/api/tags
```

### Enable in Django

Set the following in your `.env`:

```bash
OLLAMA_ENABLED=True
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=gemma4:e4b
```

If `OLLAMA_ENABLED` is not set or is `False`, the Gemma extraction stage is skipped entirely and document processing continues with the other three models.

### Customise chunking (optional)

Large documents are split into overlapping chunks before being sent to Ollama. The defaults work for most cases:

```bash
OLLAMA_CHUNK_SIZE=4000    # characters per chunk (default: 4000)
OLLAMA_CHUNK_OVERLAP=200  # overlap between chunks (default: 200)
OLLAMA_NUM_CTX=16384      # context window per request, in tokens (default: 16384)
OLLAMA_TIMEOUT=120        # seconds to wait for one chunk's reply (default: 120)
OLLAMA_MAX_CONCURRENT=1   # chunks sent to Ollama at once, across all workers (default: 1)
```

On Apple Silicon or a smaller GPU, Gemma can take a few minutes per chunk. A chunk that runs past `OLLAMA_TIMEOUT` is skipped, and the worker logs `Gemma took longer than …`. Raise the setting if you see that line. All of a document's chunks run inside one background task, which django-q stops after 30 minutes, so keep chunks-per-document × `OLLAMA_TIMEOUT` well below that.

When several documents process at once, the workers take turns at Ollama: a chunk is sent only while its worker holds one of `OLLAMA_MAX_CONCURRENT` slots, and `OLLAMA_TIMEOUT` starts then. Keep it equal to the `OLLAMA_NUM_PARALLEL` your Ollama runs with (1 unless you set it), or the extra requests queue inside Ollama and their wait counts against the timeout again. The production compose file sets the two to match; a native Ollama needs `OLLAMA_NUM_PARALLEL` set by hand.

`OLLAMA_NUM_CTX` has to hold the prompt, the chunk, the model's reasoning and its answer. Models that think before answering, such as `gemma4:e4b`, can use most of Ollama's usual 4096-token default on reasoning alone and stop without an answer. When that happens the worker logs `Gemma reply cut off at the … context limit` and that chunk contributes no suggestions. Raise `OLLAMA_NUM_CTX`, or lower `OLLAMA_CHUNK_SIZE` on a host short of memory, since a larger context uses more of it.

### Gap-fill minimum (optional)

Gemma's Operational Data suggestions cover only the text the other detectors left uncovered. A long passage another detector partly marked is cut into the pieces around those marks. Any Gemma Operational Data suggestion shorter than this is dropped, whether it is a piece or a whole span nothing overlaps. Surrounding whitespace and separator punctuation don't count towards the length:

```bash
GEMMA_GAP_FILL_MIN_CHARS=30  # shortest Gemma Operational Data suggestion kept, in characters (default: 30)
```

Lower it to keep more short suggestions, which adds more coverage but also more scraps for reviewers. Raise it to drop more of them. The default was chosen from evaluations in which suggestions under 30 characters were nearly all outside the highlighted text, many of them short system printouts.

### Choosing a model

The standard model is `gemma4:e4b`, and it is the default for `OLLAMA_MODEL`. The default prompt, `OLLAMA_NUM_CTX`, `OLLAMA_TIMEOUT` and `GEMMA_GAP_FILL_MIN_CHARS` were all tuned against it, and it is what the docs assume.

You can use any model Ollama serves by setting `OLLAMA_MODEL`, for example a smaller one such as `gemma3:1b` on a GPU with less memory. It will be quicker but less thorough. Expect to retune when you change model:

- **The prompt** (Settings page, **Contextual AI Prompt**): models differ in how literally they follow it.
- **`OLLAMA_NUM_CTX` and `OLLAMA_CHUNK_SIZE`**: a model that thinks before answering needs room for its reasoning.
- **`OLLAMA_TIMEOUT`**: larger models and slower hosts need longer per chunk.
- **`GEMMA_GAP_FILL_MIN_CHARS`**: a model that marks passages differently leaves different leftovers.

The extractor asks Ollama for a JSON answer in a fixed schema, with each passage typed `OP_DATA` or `PII`. A model that can't keep to that schema returns nothing usable, and may need changes to `training/extractors/gemma_extractor.py`.

---

## Native libraries (macOS)

If PDF export fails with library errors, or `psycopg2` cannot find libpq at import time, Homebrew's libraries are not on the dynamic linker path:

```bash
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:/opt/homebrew/opt/libpq/lib:$DYLD_FALLBACK_LIBRARY_PATH
```

The first path covers WeasyPrint's cairo and pango; the second covers libpq, which Homebrew keeps keg-only. Worth putting in your shell profile — the test suite needs both.

## Database Configuration

Tractor supports PostgreSQL and MySQL. Configure the connection using **one** of the two methods below — `DATABASE_URL` takes priority if both are set.

### Option A: Connection URL (recommended)

Set a single `DATABASE_URL` variable in `.env`. The URL scheme selects the database engine automatically:

| Scheme             | Engine     | Example                                            |
|--------------------|------------|----------------------------------------------------|
| `postgresql://`    | PostgreSQL | `postgresql://user:pass@localhost:5432/tractor`    |
| `mysql://`         | MySQL      | `mysql://user:pass@localhost:3306/tractor`         |

```bash
# .env
DATABASE_URL="postgresql://tractor:secret@localhost:5432/tractor"
```

### Option B: Individual variables (legacy / Docker Compose default)

If `DATABASE_URL` is not set, the app falls back to the individual `POSTGRES_*` variables. This is the existing behaviour and requires no changes for current deployments.

```bash
# .env
POSTGRES_DB=tractor
POSTGRES_USER=tractor
POSTGRES_PASSWORD=secret
POSTGRES_HOST=localhost   # default: localhost
POSTGRES_PORT=5432        # default: 5432
```

### PostgreSQL build dependencies

`psycopg2` is built from source, so it needs `pg_config` and a compiler present before `uv sync` will succeed. The Docker image installs these already; a bare server does not, and the failure appears as a `psycopg2` build error partway through the sync:

```bash
# Debian/Ubuntu
sudo apt-get install libpq-dev python3-dev libffi-dev build-essential

# macOS (Homebrew)
brew install libpq
```

On macOS, libpq also needs to be on the dynamic linker path at runtime — see [Native libraries (macOS)](#native-libraries-macos) above.

### MySQL driver

MySQL requires `mysqlclient`, which is **not** in `pyproject.toml` because it needs system-level MySQL client libraries. Install it separately after activating the virtual environment:

```bash
# Debian/Ubuntu
sudo apt-get install python3-dev default-libmysqlclient-dev build-essential
uv pip install mysqlclient

# macOS (Homebrew)
brew install mysql-client
uv pip install mysqlclient
```

MySQL 8.0 or later is required. Tractor does not use any PostgreSQL-only field types, so migrations apply cleanly to MySQL without modification.

---

## Microsoft SSO (optional)

Microsoft Entra ID login is disabled by default and only activates when the three `BETTER_AUTH_MICROSOFT_*` env vars are set.

### Azure App Registration

1. In the [Azure portal](https://portal.azure.com) go to **Entra ID → App registrations → New registration**.
2. Under **Redirect URIs**, add a **Web** URI pointing at your frontend:
   - Local dev: `http://localhost:3000/api/auth/oauth2/callback/microsoft`
   - Production: `https://yourdomain.com/api/auth/oauth2/callback/microsoft`
3. Note the **Application (client) ID** and **Directory (tenant) ID** from the Overview page.
4. Under **Certificates & secrets**, create a new client secret and copy the value immediately.

### Frontend env vars

Add to `frontend/.env`:

```bash
BETTER_AUTH_MICROSOFT_CLIENT_ID=<application-client-id>
BETTER_AUTH_MICROSOFT_CLIENT_SECRET=<client-secret-value>
BETTER_AUTH_MICROSOFT_TENANT_ID=<directory-tenant-id>
```

`BETTER_AUTH_MICROSOFT_TENANT_ID` defaults to `common` (multi-tenant) if omitted. Set it to your specific tenant ID to restrict login to your organisation's accounts.

Once set, a **Sign in with Microsoft** button appears on the login page automatically.

### Django Social Application

Django's allauth layer also needs a Social Application record to validate the Microsoft token. In Django admin (`/admin/`) go to **Social applications → Add**:

- **Provider**: Microsoft Graph
- **Name**: Microsoft (or any label)
- **Client ID**: your Azure Application (client) ID
- **Secret key**: your Azure client secret
- **Sites**: move your site to Chosen sites

Without this record the `POST /api/account/microsoft` backend call will fail.

---

## Environment Variables

### Django settings

The project uses split settings under `backend/settings/`:

| Module                          | Used when                          |
|---------------------------------|------------------------------------|
| `backend.settings.development`  | Local development (default)        |
| `backend.settings.production`   | Production / Docker                |

`manage.py` defaults to `backend.settings.development`, so `DJANGO_SETTINGS_MODULE` does not need to be set locally. The development settings hardcode `DEBUG=True` and `ALLOWED_HOSTS=["*"]` so those do not need to be in your local `.env` either.

### Backend (.env)

| Variable                   | Purpose                                                                 |
|----------------------------|-------------------------------------------------------------------------|
| `SECRET_KEY`               | Django secret key for cryptographic signing                             |
| `JWT_SIGNING_KEY`          | Key for signing JWT tokens                                              |
| `DATABASE_URL`             | Full connection URL — takes priority over individual vars               |
| `POSTGRES_DB`              | PostgreSQL database name (used when `DATABASE_URL` is not set)          |
| `POSTGRES_USER`            | PostgreSQL username (used when `DATABASE_URL` is not set)               |
| `POSTGRES_PASSWORD`        | PostgreSQL password (used when `DATABASE_URL` is not set)               |
| `POSTGRES_HOST`            | PostgreSQL host (default: `localhost`)                                  |
| `POSTGRES_PORT`            | PostgreSQL port (default: `5432`)                                       |
| `OLLAMA_ENABLED`           | Enable the Gemma contextual AI stage (`True`/`False`, default: `False`) |
| `OLLAMA_HOST`              | Ollama API base URL (default: `http://localhost:11434`)                 |
| `OLLAMA_MODEL`             | Ollama model name to use (default: `gemma4:e4b`)                        |
| `OLLAMA_CHUNK_SIZE`        | Characters per document chunk sent to Ollama (default: `4000`)          |
| `OLLAMA_CHUNK_OVERLAP`     | Overlap between chunks in characters (default: `200`)                   |
| `GEMMA_GAP_FILL_MIN_CHARS` | Shortest Gemma Operational Data suggestion kept (default: `30`)         |

### Frontend (frontend/.env)

| Variable                              | Purpose                                                                     |
|---------------------------------------|-----------------------------------------------------------------------------|
| `BETTER_AUTH_SECRET`                  | better-auth secret for session signing and encryption                       |
| `BETTER_AUTH_URL`                     | Server-side base URL of the frontend (e.g. `http://localhost:3000`)         |
| `INTERNAL_API_HOST`                   | Backend origin for server-side requests and the dev proxy (optional — defaults to `http://localhost:8000`) |
| `BETTER_AUTH_MICROSOFT_CLIENT_ID`     | Microsoft Entra ID client ID (optional)                                     |
| `BETTER_AUTH_MICROSOFT_CLIENT_SECRET` | Microsoft Entra ID client secret (optional)                                 |
| `BETTER_AUTH_MICROSOFT_TENANT_ID`     | Microsoft Entra ID tenant ID (optional — defaults to `common`)              |

!!! note
    The browser talks to its own origin using relative URLs; Next.js rewrites (`next.config.mjs`) proxy `/api` and `/media` to the backend in dev, so no public backend URL needs to be configured. The `BETTER_AUTH_MICROSOFT_*` variables are only required if SSO is being configured.

## Case reference length

A case reference is at most 6 characters, set by `max_length` on `Case.case_reference` in `cases/models.py`. To allow longer references, change `max_length` there and generate a migration with `make be-makemigrations`.
