# Deployment

This guide takes a Linux server from nothing to a running Tractor, using Docker Compose. Work through the steps in order.

Once Tractor is running, [Configuration](configuration.md) lists every setting and [Operations](operations.md) covers looking after it: upgrades, backups, logs and tuning.

---

## What you need

- **A Linux server with Docker Engine and the Docker Compose plugin.** Run the commands in this guide as a user who can run `docker`.
- **Enough memory.** Training a model peaked at 16–19GB of RAM in tests, so allow at least 32GB if you'll train models on this server. [Worker count](operations.md#worker-count) has figures from a host with 8 CPUs, 32GB of RAM and a 20GB GPU.
- **An NVIDIA GPU (recommended).** It makes detection several times faster, and the contextual AI needs one. The host needs the NVIDIA drivers and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html).
- **A TLS terminator and a domain name.** Tractor serves plain HTTP and expects something in front of it to handle HTTPS, such as Caddy, cloudflared or a load balancer.
- **PostgreSQL 14 or later.** A managed database service is recommended. A PostgreSQL 15 container is included for trying Tractor out.
- **Internet access while you set up.** Building the images, the first start and pulling the contextual AI model all download from the internet.

---

## 1. Get the code

Clone the repository on the server:

```bash
git clone https://github.com/msped/tractor.git
cd tractor
```

The clone is on `main`, the latest code. To deploy a specific release instead, check out its tag from the Releases page with `git checkout <tag>`.

Run every command in these guides from that directory.

---

## 2. Decide how to set it up

These choices decide the settings in the next step. Where files are stored and the retention period are hard to change once Tractor holds cases, so settle them now.

| Decision | Choices | Set with |
|----------|---------|----------|
| Database | A managed service (recommended), or the bundled `db` container | `DATABASE_URL` or `POSTGRES_*`, and `COMPOSE_PROFILES=db` for the bundled container |
| Where uploaded files are stored | A Docker volume on this server (default), Amazon S3 or Azure Blob Storage | `MEDIA_STORAGE`: see [Media storage](configuration.md#media-storage) |
| GPU | With or without | `COMPOSE_FILE` |
| Contextual AI | On (GPU only) or off (default) | `OLLAMA_ENABLED` |
| Where HTTPS is handled | On this server, or on another machine | `NGINX_BIND_ADDRESS`: see [Network access](#network-access) |
| Retention period | Years a case is kept (default 6) | `CASE_RETENTION_YEARS`. A case's retention date is set when it's created, so a later change doesn't move existing cases |
| Deletion at the retention date | Automatic (default), or by an administrator | `AUTO_CASE_DELETION_ENABLED`: see [How retention works](configuration.md#how-retention-works) |
| Microsoft sign-in | With or without | See [step 8](#8-microsoft-sign-in-optional) |

---

## 3. Configure

### Create the env files

Tractor uses two env files:

| File            | Used by                       | Contains                                  |
|-----------------|-------------------------------|-------------------------------------------|
| `.env`          | Docker Compose, backend, worker, db | Compose settings, Django secrets, database and storage |
| `frontend/.env` | frontend                      | Sign-in secrets and Microsoft sign-in     |

Copy the examples and make them readable by your user only, as both hold secrets:

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
chmod 600 .env frontend/.env
```

### Choose the Compose files

Add these lines to `.env`. Docker Compose reads them from the project directory, so every `docker compose` command in these guides picks up the right files without `-f`.

```bash
# Without a GPU
COMPOSE_FILE=docker-compose-prod.yml

# Or, with an NVIDIA GPU
COMPOSE_FILE=docker-compose-prod.yml:docker-compose-prod.gpu.yml

# And only with the bundled database
COMPOSE_PROFILES=db
```

!!! warning
    Without `COMPOSE_FILE`, `docker compose` in this directory uses `docker-compose.yml`, the development stack, instead. An explicit `-f` also replaces `COMPOSE_FILE`, so a command with `-f docker-compose-prod.yml` alone runs without the GPU.

`docker-compose-prod.gpu.yml` gives the GPU to two services: `ollama`, for the contextual AI, and `worker`, which processes documents, so GLiNER and SpanCat run on the GPU too. Model training stays on the CPU. See [GPU acceleration](../dev/detection.md#gpu-acceleration).

### Fill in the required settings

Generate each secret with `openssl rand -hex 32`, using a different value for each.

In `.env`:

```bash
DJANGO_SETTINGS_MODULE=backend.settings.production
SECRET_KEY=<secret>
JWT_SIGNING_KEY=<secret>
ALLOWED_HOSTS=tractor.example.org,backend,localhost
FRONTEND_ORIGIN=https://tractor.example.org

# A managed database
DATABASE_URL=postgresql://tractor:<password>@db.example.org:5432/tractor

# Or the bundled database
POSTGRES_DB=tractor
POSTGRES_USER=tractor
POSTGRES_PASSWORD=<secret>
POSTGRES_HOST=db
```

- `ALLOWED_HOSTS` needs `backend`, because the frontend container calls the backend directly, and `localhost` for the checks in [step 6](#6-check-its-working).
- The bundled database creates its database and user from `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD` on its first start only. `.env.example` leaves them empty and there is no default, so set all three before the first start.

In `frontend/.env`:

```bash
BETTER_AUTH_SECRET=<secret>
BETTER_AUTH_URL=https://tractor.example.org
```

To use the contextual AI, also set `OLLAMA_ENABLED=True` in `.env`. Leave it off without a GPU: on the CPU it takes minutes per document, which outweighs the review time it saves.

Everything else has a default. [Configuration](configuration.md) lists every setting.

### Network access

nginx serves plain HTTP on port 80 and expects a TLS terminator in front of it. By default the port is published on the host's loopback address only (`127.0.0.1:80`), so nothing off the host can connect to it directly. A TLS terminator running on the same host reaches nginx at `http://127.0.0.1:80`.

If the TLS terminator runs on another machine, such as a cloud load balancer, set `NGINX_BIND_ADDRESS=0.0.0.0` in `.env` to publish the port on every interface. Then restrict who can reach it with a firewall outside the host, such as your cloud provider's network firewall or security group, and not with `ufw` or `firewalld`. On Linux, Docker publishes ports by writing its own firewall rules, which take effect before host firewalls see the traffic, so port 80 stays reachable from outside even when `ufw` says it is closed.

The TLS terminator must pass on the `X-Forwarded-Proto` header, add the client's address to the end of `X-Forwarded-For` (or replace the header with it) without a port number, and accept uploads of at least 100MB, as one upload can be several documents of up to 100MB each.

The sign-in limit is counted per client address, and expects one TLS terminator in front of nginx. With more proxies than that, people signing in through the same one share a limit. Azure Application Gateway adds the port by default, which gives every new connection a fresh limit, so remove it with a rewrite rule.

---

## 4. Start Tractor

On a GPU host, first check that Docker can see the GPU:

```bash
docker run --rm --gpus all ubuntu nvidia-smi
```

If that fails on an older Docker release, run `sudo nvidia-ctk runtime configure --runtime=docker` and restart Docker. Recent releases find the GPU through CDI without that step.

Then build and start the stack:

```bash
docker compose up --build -d
```

On the first start, the `backend` container migrates the database, collects static files and downloads the GLiNER model and the PDF layout models (about 500MB) from HuggingFace, which can take several minutes. Both are kept in the `nlp_models_volume` volume, so they're downloaded only once. The `worker` waits until the backend reports healthy. Follow it with `docker compose logs -f backend`. If setup fails, the backend never becomes healthy and the worker doesn't start.

| Service    | What it does                                                          |
|------------|-----------------------------------------------------------------------|
| `backend`  | The Django API, served by Gunicorn                                    |
| `worker`   | Processes documents and runs exports, training and scheduled jobs     |
| `frontend` | The Next.js web app                                                   |
| `nginx`    | Sends requests to the backend and frontend, and serves static files   |
| `ollama`   | Runs the contextual AI model. It always starts, but is used only when `OLLAMA_ENABLED` is on |
| `db`       | PostgreSQL, only with `COMPOSE_PROFILES=db`                           |

Every service restarts automatically, so the stack comes back after the server reboots.

---

## 5. Pull the contextual AI model

Skip this step if `OLLAMA_ENABLED` is off.

```bash
docker compose exec backend python manage.py download_models
```

The backend downloaded the other models when it started, so this skips them and pulls the one set by `OLLAMA_MODEL`, which defaults to `gemma4:e4b`. It's stored in the `ollama_data` volume, so it's downloaded only once. It used about 5GB of GPU memory. To use a different model, see [Choosing a model](configuration.md#choosing-a-model).

---

## 6. Check it's working

```bash
# Every service should be running, and backend "healthy"
docker compose ps

# Backend: the Django admin login page should return 200
curl -s -o /dev/null -w "%{http_code}\n" -H "X-Forwarded-Proto: https" http://localhost/admin/login/

# Frontend: should return 200
curl -s -o /dev/null -w "%{http_code}\n" http://localhost/

# Worker: should show "Q Cluster <name> [DjangORM] running." and one
# "ready for work" line per worker process
docker compose logs worker | grep -E "running\.|ready for work"
```

In production Django redirects plain-HTTP requests to HTTPS. The `X-Forwarded-Proto` header tells it the request arrived over HTTPS, as your TLS terminator would, so the check gets the page instead of a `301`.

The frontend image's build log shows `BetterAuthError: You are using the default secret`. This is expected: the image is built without `frontend/.env`, which is read only when the container starts. If the same error appears in `docker compose logs frontend` once the stack is up, `BETTER_AUTH_SECRET` is missing from `frontend/.env`.

On a GPU host, also run the checks in [Checking the GPU is in use](operations.md#checking-the-gpu-is-in-use).

---

## 7. Create the first administrator

The stack starts with no user accounts. Create the first administrator from the backend container:

```bash
docker compose exec backend python manage.py createsuperuser
```

For a scripted deployment, pass the password through the environment rather than the prompt:

```bash
docker compose exec -e DJANGO_SUPERUSER_PASSWORD="$ADMIN_PASSWORD" backend \
  python manage.py createsuperuser --noinput --username admin --email admin@example.com
```

Sign in to Tractor with that username and password. Further accounts are created by an administrator in the Django admin at `/admin/` (**Users → Add user**). Accounts signing in through Microsoft are created on first sign-in.

---

## 8. Microsoft sign-in (optional)

Username and password sign-in is always available. To let people sign in with Microsoft Entra ID as well:

1. In the [Azure portal](https://portal.azure.com), go to **Entra ID → App registrations → New registration**.
2. Under **Redirect URIs**, add a **Web** URI of `BETTER_AUTH_URL` followed by `/api/auth/oauth2/callback/microsoft`, for example `https://tractor.example.org/api/auth/oauth2/callback/microsoft`.
3. Note the **Application (client) ID** and **Directory (tenant) ID** from the Overview page.
4. Under **Certificates & secrets**, create a client secret and copy its value straight away.
5. Add them to `frontend/.env`:

    ```bash
    BETTER_AUTH_MICROSOFT_CLIENT_ID=<application-client-id>
    BETTER_AUTH_MICROSOFT_CLIENT_SECRET=<client-secret-value>
    BETTER_AUTH_MICROSOFT_TENANT_ID=<directory-tenant-id>
    ```

    Without `BETTER_AUTH_MICROSOFT_TENANT_ID`, accounts from any Microsoft tenant can sign in. Set it to restrict sign-in to your organisation.

6. Run `docker compose up -d` so the frontend picks up the new settings. The **Sign in with Microsoft** button then appears on the login page.
7. The backend also needs the app's details. In the Django admin at `/admin/`, go to **Social applications → Add** and fill in:
    - **Provider**: Microsoft Graph
    - **Name**: Microsoft, or any label
    - **Client ID**: the application (client) ID
    - **Secret key**: the client secret
    - **Sites**: move your site to **Chosen sites**

    Without this record, Microsoft sign-in fails at the backend.

---

## Next steps

- **Set up backups** before Tractor holds real cases. See [Backups and restore](operations.md#backups-and-restore).
- **Read [Your responsibilities when you deploy](../security.md#your-responsibilities-when-you-deploy)**, such as encrypting data at rest.
- **Set up the app** for your team: exemption templates, export settings and the training schedule. See [System Settings](../user-guide/settings.md).
