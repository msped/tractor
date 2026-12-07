# Production Deployment

This guide covers deploying Tractor using Docker Compose.

---

## Prerequisites

- Docker and Docker Compose installed on the host
- A domain name (for production)
- PostgreSQL credentials

---

## Get the code

Clone the repository on the host:

```bash
git clone https://github.com/msped/tractor.git
cd tractor
```

The clone is on `main`, the latest code. To deploy a specific release instead, check out its tag from the Releases page with `git checkout <tag>`.

Run every command in this guide from that directory.

---

## Environment Variables

Tractor uses two env files:

| File            | Used by             | Contains                                 |
|-----------------|---------------------|------------------------------------------|
| `.env`          | backend, worker, db | Django secrets, database, storage config |
| `frontend/.env` | frontend            | better-auth, Microsoft SSO, API host     |

Copy the examples and fill in the values:

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
chmod 600 .env frontend/.env
```

Both files hold secrets, so `chmod 600` makes them readable by your user only.

Containers read the env files when they are created, not when they restart. After changing either file, run `docker compose -f docker-compose-prod.yml up -d` with no service name, so Compose recreates every service that reads it: `backend`, `worker` and `db` for `.env`, and `frontend` for `frontend/.env`. `docker compose restart` keeps the old values, and so does `up -d backend` for the services it doesn't name, so a worker left on the old `.env` behaves differently from the backend.

### Backend (`.env`)

| Variable                 | Description                                   | Example                    |
|--------------------------|-----------------------------------------------|----------------------------|
| `SECRET_KEY`             | Django secret key                             | Long random string         |
| `JWT_SIGNING_KEY`        | JWT token signing key                         | Long random string         |
| `DJANGO_SETTINGS_MODULE` | Settings module path                          | `backend.settings.production` |
| `DEBUG`                  | Enable debug mode (optional — defaults to `False` in production) | `False` |
| `ALLOWED_HOSTS`          | Comma-separated allowed hostnames — must include `backend` when running in Docker, as the frontend container calls the backend directly | `localhost,backend,yourdomain.com` |
| `FRONTEND_ORIGIN`        | Public origin the frontend is served from. Used for the Microsoft OAuth callback and, in production, as the sole allowed CORS origin. In development, CORS is open (`CORS_ORIGIN_ALLOW_ALL = True`). | `https://yourdomain.com` |
| `DATABASE_URL`           | Database URL for connection (optional — takes priority over individual vars) | |
| `POSTGRES_DB`            | Database name (required unless `DATABASE_URL` is set) | `tractor`          |
| `POSTGRES_USER`          | Database user (required unless `DATABASE_URL` is set) | `tractor`          |
| `POSTGRES_PASSWORD`      | Database password (required unless `DATABASE_URL` is set) |                |
| `POSTGRES_HOST`          | Database host (optional, default: `localhost`; use `db` in Docker) | `db` |
| `POSTGRES_PORT`          | Database port (optional, default: `5432`)     | `5432`                     |
| `MEDIA_STORAGE`          | Storage backend (`local`, `s3`, `azure`)      | `local`                    |
| `OLLAMA_ENABLED`         | Enable the Gemma contextual AI stage (`True`/`False`, default `False`) | `True` |
| `OLLAMA_HOST`            | Ollama API URL — use `http://ollama:11434` in Docker | `http://ollama:11434` |
| `OLLAMA_MODEL`           | Ollama model name (default `gemma4:e4b`)      | `gemma4:e4b`               |
| `OLLAMA_CHUNK_SIZE`      | Characters per chunk sent to Ollama (optional) | `4000`                   |
| `OLLAMA_CHUNK_OVERLAP`   | Overlap between chunks in characters (optional) | `200`                   |
| `QCLUSTER_WORKERS`       | Worker processes in the `worker` container, each processing one document at a time (optional, default `4`). Each loads its own copy of the models, so on a GPU host the card's memory sets the limit. See [Worker count](#worker-count) | `4` |
| `GUNICORN_WORKERS`       | Gunicorn worker processes for the backend (optional, read by Compose) | `3` |
| `GUNICORN_TIMEOUT`       | Seconds before Gunicorn restarts a stuck worker (optional, read by Compose) | `120` |
| `NGINX_BIND_ADDRESS`     | Host address nginx's port 80 is published on (optional, read by Compose, default `127.0.0.1`). See [Network access](#network-access) | `0.0.0.0` |
| `OLLAMA_TIMEOUT`         | Seconds to wait for Gemma's reply to one chunk, from when the chunk's turn comes (optional, default `120`). A chunk that times out is skipped and the worker logs `Gemma took longer than`. Check first that [the GPU is in use](#checking-the-gpu-is-in-use); raise this only if it is and the GPU is slow | `300` |
| `OLLAMA_NUM_CTX`         | Context window per Ollama request, in tokens (optional, default `16384`). Too small and a thinking model's reply is cut off; the worker logs `Gemma reply cut off` | `16384` |
| `OLLAMA_MAX_CONCURRENT`  | How many chunks all workers together send to Ollama at once (optional, default `1`). `docker-compose-prod.yml` sets Ollama's `OLLAMA_NUM_PARALLEL` to match. Each extra slot needs its own context in VRAM. See [Ollama](#ollama-contextual-ai) | `1` |
| `GEMMA_GAP_FILL_MIN_CHARS` | Shortest Gemma Operational Data suggestion kept, whether a piece cut around other detectors' spans or a whole span nothing overlaps (optional, default `30`). Lower keeps more short suggestions for reviewers, higher drops more | `30` |

### Frontend (`frontend/.env`)

| Variable                              | Description                                                                            | Example                  |
|---------------------------------------|----------------------------------------------------------------------------------------|--------------------------|
| `INTERNAL_API_HOST`                   | Backend URL reachable from the frontend container (Docker network hostname)             | `http://backend:8000`    |
| `BETTER_AUTH_SECRET`                  | better-auth secret for session signing and encryption                                  | Long random string       |
| `BETTER_AUTH_URL`                     | Public base URL / identity of the frontend (server-side; OAuth callbacks, cookie flags) | `https://yourdomain.com` |
| `BETTER_AUTH_MICROSOFT_CLIENT_ID`     | Microsoft Entra application (client) ID (optional — see below)                         |                          |
| `BETTER_AUTH_MICROSOFT_CLIENT_SECRET` | Microsoft Entra client secret (optional — see below)                                   |                          |
| `BETTER_AUTH_MICROSOFT_TENANT_ID`     | Microsoft Entra tenant ID (optional — defaults to `common` for multi-tenant)           |                          |

Username/password login is always available. Microsoft SSO is only enabled when `BETTER_AUTH_MICROSOFT_CLIENT_ID` and `BETTER_AUTH_MICROSOFT_CLIENT_SECRET` are both set — `BETTER_AUTH_MICROSOFT_TENANT_ID` is optional and defaults to `common`. Omit the Microsoft vars entirely if you don't need SSO.

#### Azure App Registration

In your Azure App Registration, add the following **Web** redirect URI:

```
https://yourdomain.com/api/auth/oauth2/callback/microsoft
```

This must match `BETTER_AUTH_URL` with the path `/api/auth/oauth2/callback/microsoft` appended. Once the env vars are set, the **Sign in with Microsoft** button appears on the login page automatically.

---

## Docker Compose (Production)

The production stack (`docker-compose-prod.yml`) runs the following services:

| Service    | Description                                                                         |
|------------|-------------------------------------------------------------------------------------|
| `backend`  | Django app served by Gunicorn on port 8000                                          |
| `worker`   | Django-Q task queue for async jobs (export, training)                               |
| `frontend` | Next.js app served on port 3000                                                     |
| `nginx`    | Reverse proxy on port 80, serves static files directly; proxies `/media/` to Django |
| `ollama`   | Locally-hosted LLM inference server (contextual AI) — see below                    |
| `db`       | PostgreSQL 15 database (optional — see below)                                       |

### Network access

nginx serves plain HTTP on port 80 and expects a TLS terminator in front of it, such as Caddy, a tunnel like cloudflared, or a load balancer. By default the port is published on the host's loopback address only (`127.0.0.1:80`), so nothing off the host can connect to it directly. A TLS terminator running on the same host reaches nginx at `http://127.0.0.1:80`.

If the TLS terminator runs on another machine, such as a cloud load balancer, set `NGINX_BIND_ADDRESS=0.0.0.0` in `.env` to publish the port on every interface. Then restrict who can reach it with a firewall outside the host, such as your cloud provider's network firewall or security group, and not with `ufw` or `firewalld`. On Linux, Docker publishes ports by writing its own firewall rules, which take effect before host firewalls see the traffic, so port 80 stays reachable from outside even when `ufw` says it is closed.

### Ollama (Contextual AI)

The `ollama` service runs the locally-hosted LLM used for contextual document analysis. The service always starts with the production stack, but the Gemma stage is **off by default**. Set `OLLAMA_ENABLED=True` in `.env` to use it. With it off, the other three NLP models continue to operate normally.

The Gemma stage needs a GPU. On CPU alone it takes minutes per document, which outweighs the review time it saves, so leave `OLLAMA_ENABLED` off on a host without one.

Once the stack is up (see [Database](#database) for the `up` command), pull the model inside the running container:

```bash
docker compose -f docker-compose-prod.yml exec ollama ollama pull gemma4:e4b
```

The pulled model must match `OLLAMA_MODEL`, which defaults to `gemma4:e4b`. That is the standard model: the default prompt and the Ollama and gap-fill settings were tuned against it. `gemma4:e4b` used about 5GB of VRAM at the default `OLLAMA_NUM_CTX` on an NVIDIA GPU. You can use any model available through Ollama to suit your GPU, for example a smaller one on a card with less memory. Expect to retune the prompt and settings when you do, and a model that can't keep to the extractor's JSON schema may need code changes. See [Choosing a model](setup.md#choosing-a-model).

The model is persisted in the `ollama_data` Docker volume, so it only needs to be downloaded once.

The `backend` and `worker` containers reach Ollama at `http://ollama:11434` (the Docker service hostname). Set `OLLAMA_HOST=http://ollama:11434` in `.env`.

The workers take turns at Ollama. A worker sends a chunk only while it holds one of `OLLAMA_MAX_CONCURRENT` slots (default `1`), so `OLLAMA_TIMEOUT` measures Gemma's own work, not time spent waiting behind other documents' chunks. `docker-compose-prod.yml` sets Ollama's `OLLAMA_NUM_PARALLEL` from `OLLAMA_MAX_CONCURRENT`, so the two always match: set only `OLLAMA_MAX_CONCURRENT`. Each extra slot needs its own context in VRAM, so check `nvidia-smi` with every worker busy before raising it. With four workers' SpanCat and GLiNER and Gemma loaded, a 20GB card had about 5GB free.

On a GPU host, more slots pay off when several documents process at once. A document's chunks go to Gemma one after another, so a document processing alone takes as long with 3 slots as with 1. On a 20GB card, three long documents (26 Gemma chunks each) processing together took 1,601–1,772 seconds with 1 slot, close to the 1,800-second task time limit, because each spent most of that waiting for its turn. With `OLLAMA_MAX_CONCURRENT=3` they took 984–1,032 seconds. Each chunk ran about 1.7× slower sharing the GPU (38 seconds on average, at most 70, against `OLLAMA_TIMEOUT` of 120), and the GPU peaked at about 17.3GB in use. Gemma alone took about 1.5GB more with 3 slots than with 1.

`docker-compose-prod.yml` also sets `OLLAMA_KEEP_ALIVE=-1`, so Gemma stays loaded instead of unloading after 5 idle minutes. Loading it again took 55 seconds on the first chunk after a quiet spell. The cost is that Gemma holds its VRAM all the time. Gemma still loads once whenever the `ollama` container is created or restarted, for example after an upgrade that changes its settings, so the first document after that takes about 50 seconds longer.

It also sets `LLAMA_ARG_CACHE_RAM=0`, which turns off the prompt cache in Ollama's llama-server. By default that cache grows to 8GB of host RAM as documents are processed, and restarting the workers doesn't free it, because it lives in the `ollama` container. Each document is different, so the cache saved about 1 second a chunk at most. With it on, it left SpanCat training without enough memory on a 32GB host (see [Training and memory](#training-and-memory)). With it off, llama-server stayed at about 4GB instead of 10–11GB, and the log says `prompt cache is disabled`.

The worker logs Gemma's progress for each document: a line per chunk (`Gemma: report.docx — chunk 2/3 done in 16.5s, 4 suggestions`), a wait for Ollama of a second or more, a total with the number of chunks lost, and how many suggestions gap-fill kept (`Gap-fill: report.docx — kept 5 suggestions from 7 Gemma spans`).

#### NVIDIA GPU passthrough

On a host with an NVIDIA GPU, add the `docker-compose-prod.gpu.yml` override to the stack. It gives the GPU to two services:

- `ollama`, for the Gemma stage.
- `worker`, which runs document processing, so GLiNER and SpanCat run on the GPU too. SpanCat training stays on the CPU, because one training batch needs more GPU memory than a 20GB card has. A larger card could train on the GPU, but that isn't enabled: see [GPU Acceleration](architecture.md#gpu-acceleration).

Each worker process loads its own copy of SpanCat and GLiNER onto the GPU the first time it processes a document. With all four loaded and `gemma4:e4b` in Ollama, a 20GB card had about 15GB in use. On a smaller card, check `nvidia-smi` once several documents have been processed.

This needs the NVIDIA drivers and the [nvidia-container-toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html) on the host. To check the GPU is visible to Docker before bringing the stack up:

```bash
docker run --rm --gpus all ubuntu nvidia-smi
```

If that fails on an older Docker release, run `sudo nvidia-ctk runtime configure --runtime=docker` and restart Docker. Recent releases find the GPU through CDI without that step.

Then bring the stack up with both files:

```bash
docker compose -f docker-compose-prod.yml -f docker-compose-prod.gpu.yml up --build -d
```

Every later `up` needs both files as well. An `up` with `docker-compose-prod.yml` alone recreates `ollama` and `worker` without the GPU. To avoid typing both, set them in `.env`, which Compose reads from the project directory:

```bash
COMPOSE_FILE=docker-compose-prod.yml:docker-compose-prod.gpu.yml
```

Then run `docker compose` with no `-f` at all, for example `docker compose up --build -d`. An explicit `-f` replaces `COMPOSE_FILE`, so the commands elsewhere in this guide need their `-f docker-compose-prod.yml` dropped.

##### Checking the GPU is in use

Check after every `up`, and whenever processing is slower than usual or the worker logs `Gemma took longer than`:

```bash
# Should list the GPU
docker compose -f docker-compose-prod.yml exec ollama nvidia-smi -L

# Once a document has been processed, PROCESSOR should read "100% GPU"
docker compose -f docker-compose-prod.yml exec ollama ollama ps
```

If `nvidia-smi` prints `Failed to initialize NVML: Unknown Error`, or `ollama ps` reads `100% CPU`, the container has lost access to the GPU and Gemma is running on the CPU. A container that has run for a long time can lose it, often after the Docker or systemd daemon on the host reloads. `up` won't fix it, because nothing in the container's settings has changed. Recreate the service instead:

```bash
docker compose -f docker-compose-prod.yml -f docker-compose-prod.gpu.yml up -d --force-recreate --no-deps ollama
```

The worker can lose the GPU the same way. Check it with `docker compose -f docker-compose-prod.yml exec worker python -c "import torch; print(torch.cuda.is_available())"`, and if it prints `False`, recreate `worker` with the same command.

### Task Queue (worker)

!!! warning
    The `worker` service is **required** for document export and model training. Without it, these operations will queue but never complete. Always ensure the worker is running in production.

The `worker` service runs `python manage.py qcluster`, which is required for all asynchronous tasks — document export (PDF generation) and model training. It shares the same Docker image as the backend and reads the same `.env` file.

#### Worker count

`QCLUSTER_WORKERS` (default `4`) sets how many documents the worker processes at once. Each worker process loads its own copy of the models, so each one adds memory. On a GPU host, the card's memory runs out before the host's RAM does.

To change it, set `QCLUSTER_WORKERS` in `.env`, then recreate the worker. A container keeps the settings it was created with, so a plain restart doesn't pick up the change:

```bash
docker compose -f docker-compose-prod.yml -f docker-compose-prod.gpu.yml up -d --force-recreate --no-deps worker
docker compose -f docker-compose-prod.yml -f docker-compose-prod.gpu.yml logs worker | grep -c "ready for work"   # one per worker
```

The table shows a batch of 15 test documents of 4,800–8,500 characters each on a host with 8 CPUs, 32GB of RAM and a 20GB NVIDIA card. Throughput was measured on a warm run of 300 documents, except with Gemma on.

| Setup | Workers | Median per document | Documents per hour | Peak GPU memory | Lowest available RAM |
|---|---|---|---|---|---|
| Gemma on | 4 | 78 s | 171 | 18.2GB | 15.4GB |
| Gemma off | 4 | 0.8 s | 16,145 | 13.5GB | 17.0GB |
| Gemma off | 6 | 1.0 s | 19,383 | 18.3GB | 11.0GB |
| Gemma off | 8 | — | — | filled the card | 5.9GB |
| Gemma off, no GPU | 4 | 4.3 s | 3,106 | — | 15.7GB |

- **Gemma takes almost all of the processing time.** With it on, keep 4 workers on a 20GB card: it already peaks at 18.2GB.
- **Without Gemma, 6 workers gave about 20% more throughput than 4.** Neither RAM nor CPU was used up.
- **At 8 workers, the card's memory filled and the NVIDIA driver hung.** That froze the host until it was power-cycled, while RAM still had 5.9GB free. Stay at 6 or fewer on a 20GB card. Check `nvidia-smi` with every worker busy before raising it.
- **Without a GPU** (Gemma off, as it needs one), 4 workers managed about 4 seconds per document.

These are short test documents. Long documents take longer and use more memory per worker.

Only the `backend` container runs startup setup (database migrations, `collectstatic` and the first-run GLiNER download). The `worker` starts once the backend reports healthy, so on a fresh deployment it waits until that setup has finished, which can take several minutes while GLiNER downloads. If setup fails, the backend never becomes healthy and the worker does not start. Check `docker compose -f docker-compose-prod.yml logs backend`.

All services except `nginx` use `restart: unless-stopped`, and `nginx` uses `restart: always`, so the stack comes back after a host reboot.

### Training and memory

SpanCat training runs on the CPU, inside one of the worker processes. At the default span-length ceiling of 40 (`SPANCAT_MAX_SPAN_TOKENS`), the training process peaked at 16–19GB of RAM in the runs measured so far. The peak grows with the ceiling and with the size of the corpus, so leave headroom as more documents are reviewed. See [Span-Length Ceiling](architecture.md#span-length-ceiling).

Before training begins, the other worker processes restart and load no models until training ends, and the training worker drops its own. Measured on a 32GB host with four workers and Gemma loaded:

- With every worker's models still loaded, available memory fell to about 1.5GB during training.
- With the workers restarted, about 16.6GB was available before training. That rose to about 24.5GB with Ollama's prompt cache turned off, which `docker-compose-prod.yml` now does (see [Ollama](#ollama-contextual-ai)).
- With the cache still on, available memory fell to about 1.7GB at the training peak of 18.6GB. With it off, the peak should leave about 9GB free. That figure is an estimate; it hasn't been measured during a full run yet.

So a 32GB host has room for training at ceiling 40 only with the cache off, and not much to spare. On a smaller host, or at a higher ceiling, check the worker log at the start of a run:

```bash
docker compose -f docker-compose-prod.yml logs worker | grep "Available memory before training"
```

The figure takes the container's memory limit into account. If a run dies partway through and the host's kernel log shows the out-of-memory killer, the host needs more RAM or a lower ceiling.

**Document processing pauses while training runs.** Users can still upload and resubmit documents. Those documents show **Waiting for training** and start automatically, oldest first, when the run ends, and the case page shows a banner meanwhile. Training first waits for any document already processing to finish, then took 33–45 minutes on that 32GB host at ceiling 40. Exports keep working throughout. Schedule training out of hours, and avoid starting a manual run while people are processing documents. See [The training window](architecture.md#the-training-window) for how it works.

### Database

For production, use a managed PostgreSQL service (e.g. RDS, Azure Database for PostgreSQL). It handles backups, upgrades and failover, none of which the bundled container does. The bundled `db` service, behind the Docker Compose `db` profile, is for trying Tractor out or for small deployments where you take on those jobs yourself.

**With a managed database (recommended):**

Set either `DATABASE_URL` or the individual `POSTGRES_*` variables in `.env` pointing at your database host, then run without the `db` profile:

```bash
docker compose -f docker-compose-prod.yml up --build -d
```

**With the bundled database:**

```bash
docker compose -f docker-compose-prod.yml --profile db up --build -d
```

The bundled container creates its database and user from the same `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD` that Django connects with. `.env.example` leaves them empty and there is no default, so set all three (for example `tractor` for the first two) before the first `up`. The database is created on the first start only, so changing these afterwards needs the `postgres_data` volume removed.

### Verify

```bash
# Check all services are running (backend should show "healthy")
docker compose -f docker-compose-prod.yml ps

# Backend: the Django admin login page should return 200
curl -s -o /dev/null -w "%{http_code}\n" -H "X-Forwarded-Proto: https" http://localhost/admin/login/

# Frontend: should return 200
curl -s -o /dev/null -w "%{http_code}\n" http://localhost/

# Worker: should show "Q Cluster <name> [DjangORM] running." and one
# "ready for work" line per worker process
docker compose -f docker-compose-prod.yml logs worker | grep -E "running\.|ready for work"
```

When the frontend image is built, its build log shows `BetterAuthError: You are using the default secret`. This is expected: the image is built without `frontend/.env`, which is read only when the container starts, and the build carries on. If the same error appears in `docker compose -f docker-compose-prod.yml logs frontend` after the stack is up, `BETTER_AUTH_SECRET` is missing from `frontend/.env`.

In production Django redirects plain-HTTP requests to HTTPS. The `X-Forwarded-Proto` header tells it the request arrived over HTTPS, as your TLS terminator would, so the check gets the page instead of a `301`. `localhost` must be in `ALLOWED_HOSTS` for these checks.

On a GPU host, also run the checks in [Checking the GPU is in use](#checking-the-gpu-is-in-use).

### Create the first administrator

The stack starts with no user accounts. Create the first administrator from the backend container:

```bash
docker compose -f docker-compose-prod.yml exec backend python manage.py createsuperuser
```

For a scripted deployment, pass the password through the environment rather than the prompt:

```bash
docker compose -f docker-compose-prod.yml exec -e DJANGO_SUPERUSER_PASSWORD="$ADMIN_PASSWORD" backend \
  python manage.py createsuperuser --noinput --username admin --email admin@example.com
```

Sign in to Tractor with that username and password. Further accounts are created by an administrator in the Django admin at `/admin/` (**Users → Add user**). Accounts signing in through Microsoft SSO are created on first sign-in.

### Upgrading

Read the `CHANGELOG.md` entries for the releases you are moving past first. Some changes need a step on an existing host. Then, from the checkout:

```bash
OLD=$(git rev-parse HEAD)
git pull                       # or: git fetch --tags && git checkout <tag>
docker compose -f docker-compose-prod.yml pull
docker compose -f docker-compose-prod.yml up --build -d

# nginx only picks up a changed nginx/default.conf when it is recreated
git diff --quiet "$OLD" HEAD -- nginx/ || \
  docker compose -f docker-compose-prod.yml up -d --force-recreate nginx
```

Use the same `-f` files and `--profile` flags on every command as on your first `up`: add `-f docker-compose-prod.gpu.yml` on a GPU host, and `--profile db` with the bundled database.

`up` only recreates a service whose image or settings have changed. `nginx/default.conf` is bind-mounted into nginx as a single file, and `git pull` writes a changed file as a new one, so a running nginx keeps the old config until it is recreated. That's what the last command does, and only when something under `nginx/` changed.

Then run the [Verify](#verify) checks again.

---

## Media File Storage

By default, uploaded documents are stored on the local filesystem inside a Docker volume (`media_volume`). For production deployments with multiple replicas or external backups, cloud storage is recommended.

Set `MEDIA_STORAGE` in `.env` to switch backends. **No changes to Docker files are needed** — nginx always proxies `/media/` requests to Django, which then either serves the file from the local volume or issues a redirect to the cloud storage URL depending on the configured backend.

> **Note:** nginx does not mount `media_volume` and does not serve media files directly. All `/media/` requests go through Django, which is what makes local and cloud storage work identically from nginx's perspective.

### Local (default)

No additional configuration required. Files are stored in the `media_volume` Docker volume, accessible by both `backend` and `worker`.

```bash
MEDIA_STORAGE=local
```

### Amazon S3

`django-storages[s3]` must be installed in the backend image. Add it to `pyproject.toml` and run `uv lock` so it is picked up when the image is built:

```bash
uv add "django-storages[s3]"
```

Then set env vars in `.env`:

```bash
MEDIA_STORAGE=s3
AWS_STORAGE_BUCKET_NAME=your-bucket-name
AWS_S3_REGION_NAME=us-east-1
AWS_ACCESS_KEY_ID=your-access-key
AWS_SECRET_ACCESS_KEY=your-secret-key
```

Rebuild so the package is installed into the image:

```bash
docker compose -f docker-compose-prod.yml up --build -d
```

The `media_volume` remains mounted but is unused when S3 is active.

### Azure Blob Storage

`django-storages[azure]` must be installed in the backend image. Add it to `pyproject.toml` and run `uv lock` so it is picked up when the image is built:

```bash
uv add "django-storages[azure]"
```

Then set env vars in `.env`:

```bash
MEDIA_STORAGE=azure
AZURE_ACCOUNT_NAME=your-storage-account
AZURE_ACCOUNT_KEY=your-account-key
AZURE_CONTAINER=your-container-name
```

Rebuild so the package is installed into the image:

```bash
docker compose -f docker-compose-prod.yml up --build -d
```

The `media_volume` remains mounted but is unused when Azure is active.

---

## Static Files

Static files are collected into the `static_volume` Docker volume during container startup (via `collectstatic`) and served directly by nginx at `/static/`. No additional configuration is required.

---

## NLP Models

### GLiNER

The GLiNER model (`urchade/gliner_medium-v2.1`) is downloaded from HuggingFace on first startup and saved to `nlp_models/` inside the container. The `backend` container's entrypoint handles this automatically, so no manual steps are required.

The `nlp_models_volume` Docker volume persists the model across container rebuilds so it is only downloaded once. The download is skipped on subsequent starts if the model directory already exists.

The backend container requires internet access on first startup to reach HuggingFace. Subsequent starts are fully offline.

### SpanCat

The SpanCat model is trained from user-accepted redactions via the training pipeline. It is also stored in `nlp_models_volume` and is optional — document processing works without it, falling back to GLiNER, Presidio, and Gemma.

### Gemma (Ollama)

The Gemma model is pulled and stored inside the `ollama_data` volume (see the [Ollama section](#ollama-contextual-ai) above). No backend container configuration is needed beyond the env vars.

---

## Case Retention

Tractor calculates a retention date for every case when it is created. For adult data subjects the date is `created_at + CASE_RETENTION_YEARS` years. For minors it is the data subject's 18th birthday plus `CASE_RETENTION_YEARS` years.

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `CASE_RETENTION_YEARS` | `6` | Number of years to retain cases before they become eligible for deletion. |
| `AUTO_CASE_DELETION_ENABLED` | `true` | When `true`, a scheduled daily task (`delete_cases_past_retention_date`) automatically deletes cases whose retention date has passed. Set to `false` to require manual deletion via the Retention Review page. |
| `RETENTION_WARNING_DAYS` | `30` | Number of days before the retention date at which a case appears on the Retention Review page as "upcoming". |

### Automatic deletion

When `AUTO_CASE_DELETION_ENABLED=true`, the `delete_cases_past_retention_date` task runs once a day at 02:00 UTC via the `worker` service. It deletes all cases where `retention_review_date < today`. The job's schedule (`delete_old_cases_daily`) is written to the database every time migrations run, and the task checks the setting each time it runs, so changing it needs only a worker restart. The current status of this setting is visible to administrators on the **Settings** page under the **Auto Case Deletion** card.

> **Note:** Automatic deletion is permanent. Ensure your `CASE_RETENTION_YEARS` value meets your organisation's data retention obligations before enabling.

### Manual review

When automatic deletion is disabled, administrators must periodically visit the **Retention Review** page to inspect and manually delete overdue and upcoming cases. See the [user guide](../user-guide/settings.md#retention-review) for details.

---

## Original File Auto-Deletion

Tractor can automatically clear original uploaded files after a case reaches a terminal state (Completed, Closed, Withdrawn, Under Review, or Error) and has not been updated for a configurable number of days. This reduces storage usage over time while leaving redaction review and exports fully functional — all extracted text is stored in the database.

This feature is **disabled by default**. To enable it, set the following in `backend/settings/base.py` (or override in your environment-specific settings file):

```python
DELETE_ORIGINAL_FILES = True
DELETE_ORIGINAL_FILES_AFTER_DAYS = 30  # adjust as needed
```

A scheduled task (`delete_original_files_daily`) runs once a day at 02:00 UTC via the `worker` service. It finds all documents where:

- the parent case status is terminal, **and**
- the case's `updated_at` timestamp is older than the configured threshold.

`django-cleanup` handles physical file deletion from storage (local or cloud) when the field is cleared.

> **Note:** Once an original file is deleted it cannot be recovered. Exported redacted PDFs and disclosure packages are unaffected.

---

## WeasyPrint (PDF Export)

WeasyPrint dependencies (Cairo, Pango, GDK-Pixbuf) are installed in the backend Docker image. No additional host configuration is needed.
