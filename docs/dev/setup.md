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

# Download the models (about 1.3GB). Without this, each is fetched the first
# time a document needs it
python manage.py download_models

# Start the development server
python manage.py runserver
```

In a separate terminal, start the task queue:

```bash
python manage.py qcluster
```

### Models

`download_models` downloads every model Tractor uses, and skips any that are already there: GLiNER, Docling's PDF layout and table models and, if `OLLAMA_ENABLED` is on, the [contextual AI](#ollama-contextual-ai) model.

To try a different model from the one Tractor ships with, name it. The others are downloaded as usual:

| Option | Model | Setting that uses it |
| --- | --- | --- |
| `--gliner=<name>` | A GLiNER model on HuggingFace, e.g. `urchade/gliner_large-v2.1` | `GLINER_MODEL` |
| `--docling=<name>` | A Docling layout model on HuggingFace, e.g. `docling-project/docling-layout-egret-large`. The table model has no alternative | `DOCLING_MODEL` |
| `--ollama=<name>` | A model from Ollama's library, e.g. `gemma3:1b`. It's pulled even if `OLLAMA_ENABLED` is off | `OLLAMA_MODEL` |

The option only downloads the model. To use it, set its setting in `.env` to the same name. With the setting in place, `download_models` needs no option.

`--force` downloads again even if a model is already there, and `--no-ollama` leaves out the contextual AI model.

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

Download and install Ollama from [ollama.com](https://ollama.com/). It must be running before starting the Django server. On macOS it starts automatically as a background service after installation. To verify it is running:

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

Ollama must be running. Then pull the model set by `OLLAMA_MODEL`:

```bash
python manage.py download_models
```

`gemma4:e4b` is the standard model; see [Choosing a model](../running/configuration.md#choosing-a-model) before using another.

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

On Apple Silicon or a smaller GPU, Gemma can take a few minutes per chunk. A chunk that runs past `OLLAMA_TIMEOUT` is skipped, and the worker logs `Gemma took longer than …`. Raise the setting if you see that line.

A native Ollama needs `OLLAMA_NUM_PARALLEL` set by hand to match `OLLAMA_MAX_CONCURRENT` (both 1 unless you set them); the production compose file does this itself. See [Contextual AI](../running/configuration.md#contextual-ai) for what each setting does, including `GEMMA_GAP_FILL_MIN_CHARS`.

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

Microsoft Entra ID login is off unless the `BETTER_AUTH_MICROSOFT_*` env vars are set. Follow [Microsoft sign-in](../running/deployment.md#8-microsoft-sign-in-optional) in the deployment guide, with two differences for local development:

- Register the redirect URI `http://localhost:3000/api/auth/oauth2/callback/microsoft`.
- Restart `npm run dev` after changing `frontend/.env`, instead of `docker compose up -d`.

The Social Application record in the Django admin is needed locally too: without it, the backend's `POST /api/account/microsoft` call fails.

---

## Environment Variables

### Django settings

The project uses split settings under `backend/settings/`:

| Module                          | Used when                          |
|---------------------------------|------------------------------------|
| `backend.settings.development`  | Local development (default)        |
| `backend.settings.production`   | Production / Docker                |

`manage.py` defaults to `backend.settings.development`, so `DJANGO_SETTINGS_MODULE` does not need to be set locally. The development settings hardcode `DEBUG=True` and `ALLOWED_HOSTS=["*"]` so those do not need to be in your local `.env` either.

### What to set locally

[Configuration](../running/configuration.md) lists every setting. Locally you need only:

- **`.env`:** `SECRET_KEY`, `JWT_SIGNING_KEY` and the database (see [Database Configuration](#database-configuration)). With a native Ollama, also `OLLAMA_HOST=http://localhost:11434`, as the default is the Docker hostname.
- **`frontend/.env`:** `BETTER_AUTH_SECRET`, and `BETTER_AUTH_URL=http://localhost:3000`.

`INTERNAL_API_HOST` defaults to `http://localhost:8000`, the Django dev server. The browser talks to its own origin using relative URLs, and Next.js rewrites (`next.config.mjs`) proxy `/api` and `/media` to the backend in dev, so no public backend URL needs to be configured.

## Case reference length

A case reference is at most 6 characters, set by `max_length` on `Case.case_reference` in `cases/models.py`. To allow longer references, change `max_length` there and generate a migration with `make be-makemigrations`.
