# Operations

This page covers looking after Tractor once it's deployed. The commands assume `COMPOSE_FILE` is set in `.env`, as [Deployment](deployment.md#choose-the-compose-files) describes, and run from the directory Tractor was cloned into.

---

## Checking Tractor is healthy

Run the checks in [Deployment](deployment.md#6-check-its-working) after every upgrade or settings change, and whenever something seems wrong.

A document whose processing dies, for example because its worker process ran out of memory, is marked **Error** within a few minutes, and the user can re-submit it. See [When processing dies](../dev/processing.md#when-processing-dies).

### Checking the GPU is in use

On a GPU host, check after every `up`, and whenever processing is slower than usual or the worker logs `Gemma took longer than`:

```bash
# Should list the GPU
docker compose exec ollama nvidia-smi -L

# Once a document has been processed, PROCESSOR should read "100% GPU"
docker compose exec ollama ollama ps

# Should print True
docker compose exec worker python -c "import torch; print(torch.cuda.is_available())"
```

If `nvidia-smi` prints `Failed to initialize NVML: Unknown Error`, `ollama ps` reads `100% CPU`, or the worker prints `False`, the container has lost access to the GPU and is running on the CPU. A container that has run for a long time can lose it, often after the Docker or systemd daemon on the host reloads. `up` won't fix it, because nothing in the container's settings has changed. Recreate the service instead:

```bash
docker compose up -d --force-recreate --no-deps ollama   # or worker
```

---

## Logs

```bash
docker compose logs -f worker              # follow one service
docker compose logs --since 1h backend     # the last hour
```

| Service    | Logs |
|------------|------|
| `worker`   | Document processing, exports, training and scheduled jobs |
| `backend`  | API errors, and setup on start |
| `frontend` | Sign-in errors |
| `nginx`    | Every request |
| `ollama`   | The contextual AI model loading and its requests |

`LOG_LEVEL` sets how much Tractor logs (default `INFO`).

For each document with the contextual AI on, the worker logs a line per chunk (`Gemma: report.docx — chunk 2/3 done in 16.5s, 4 suggestions`), any wait for Ollama of a second or more, a total with the number of chunks lost, and how many suggestions were kept (`Gap-fill: report.docx — kept 5 suggestions from 7 Gemma spans`).

**Treat logs as personal data.** Worker logs include document filenames, which can contain names.

**Limit their size.** Docker keeps every container's log in full by default, so logs grow until the disk fills. To cap them, set log rotation in `/etc/docker/daemon.json`:

```json
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "5" }
}
```

Then restart Docker (`sudo systemctl restart docker`) and recreate the containers (`docker compose up -d --force-recreate`). The setting applies only to containers created after it.

---

## Backups and restore

Tractor doesn't back itself up. Back up three things, together:

| What | Where it is | What's in it |
|------|-------------|--------------|
| The database | Your managed database, or the `postgres_data` volume | Cases, redactions, decisions, the audit log, settings and accounts |
| Uploaded files | The `media_volume` volume, or your S3 bucket or Azure container | Original documents and export packages |
| Trained models | The `nlp_models_volume` volume | Models Tractor has trained. They can't be downloaded again; only another training run replaces them |

Also keep a copy of `.env` and `frontend/.env` somewhere safe, apart from the backups, as Tractor can't run without the secrets in them.

The other volumes don't need backing up: `static_volume` is rebuilt on every start, and the contextual AI model in `ollama_data` can be pulled again.

### Taking a backup

With a managed database or cloud storage, use your provider's backups for those, and copy only what's left from the server. With the bundled database and local storage, run:

```bash
mkdir -p backups
git rev-parse HEAD > backups/tractor-version.txt
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > backups/tractor-db.dump
docker compose exec -T backend tar czf - -C /app/mediafiles . > backups/tractor-media.tar.gz
docker compose exec -T backend tar czf - -C /app/nlp_models . > backups/tractor-models.tar.gz
```

- **Run it out of hours.** A document uploaded between the database dump and the file copy ends up in one but not the other.
- **Copy the backups off the server**, encrypted, as they hold everything Tractor does.
- **Keep them only as long as you need to.** A deleted case stays in every backup taken before it was deleted, until that backup is deleted too. Set your backup retention to match your retention obligations.

### Restoring

Restore onto the same version of Tractor that took the backup, then upgrade. A newer version's database has tables the backup doesn't know about.

1. Follow [Deployment](deployment.md) steps 1–3, using the saved env files. Before step 3, check out the version in `tractor-version.txt`:

    ```bash
    git checkout "$(cat backups/tractor-version.txt)"
    ```

2. Build the images and start only the database:

    ```bash
    docker compose build
    docker compose up -d db
    until docker compose exec -T db pg_isready -q; do sleep 1; done
    ```

3. Restore the database and the volumes. `--entrypoint tar` runs `tar` in a one-off container instead of the backend's startup, so nothing touches the database meanwhile:

    ```bash
    docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < backups/tractor-db.dump
    docker compose run --rm --no-deps -T --entrypoint tar backend xzf - -C /app/mediafiles < backups/tractor-media.tar.gz
    docker compose run --rm --no-deps -T --entrypoint tar backend xzf - -C /app/nlp_models < backups/tractor-models.tar.gz
    ```

    With a managed database, restore it through your provider instead of the first command.

4. Start everything, then run the checks in [Deployment](deployment.md#6-check-its-working), and pull the contextual AI model again if you use it:

    ```bash
    docker compose up -d
    ```

5. [Upgrade](#upgrading) to the release you want.

Test a restore on a spare server before you rely on your backups.

---

## Upgrading

Take a backup first. Then read the [Changelog](../reference/changelog.md) entries for the releases you're moving past, as some changes need a step on an existing server. Then, from the checkout:

```bash
OLD=$(git rev-parse HEAD)
git pull                       # or: git fetch --tags && git checkout <tag>
docker compose pull
docker compose up --build -d

# nginx only picks up a changed nginx/default.conf when it is recreated
git diff --quiet "$OLD" HEAD -- nginx/ || docker compose up -d --force-recreate nginx
```

`up` only recreates a service whose image or settings have changed. `nginx/default.conf` is mounted into nginx as a single file, and `git pull` writes a changed file as a new one, so a running nginx keeps the old configuration until it's recreated. The last command does that, only when something under `nginx/` changed.

Then run the checks in [Deployment](deployment.md#6-check-its-working) again.

---

## Worker count

`QCLUSTER_WORKERS` (default `4`) sets how many documents the worker processes at once. Each worker process loads its own copy of the models, so each one adds memory. On a GPU host, the card's memory runs out before the server's RAM does.

To change it, set `QCLUSTER_WORKERS` in `.env`, then recreate the worker and count its processes:

```bash
docker compose up -d --force-recreate --no-deps worker
docker compose logs worker | grep -c "ready for work"   # one per worker
```

The table shows a batch of 15 test documents of 4,800–8,500 characters each, on a server with 8 CPUs, 32GB of RAM and a 20GB NVIDIA card. Throughput was measured on a warm run of 300 documents, except with the contextual AI on.

| Setup | Workers | Median per document | Documents per hour | Peak GPU memory | Lowest available RAM |
|---|---|---|---|---|---|
| Contextual AI on | 4 | 78 s | 171 | 18.2GB | 15.4GB |
| Contextual AI off | 4 | 0.8 s | 16,145 | 13.5GB | 17.0GB |
| Contextual AI off | 6 | 1.0 s | 19,383 | 18.3GB | 11.0GB |
| Contextual AI off | 8 | — | — | filled the card | 5.9GB |
| Contextual AI off, no GPU | 4 | 4.3 s | 3,106 | — | 15.7GB |

- **The contextual AI takes almost all of the processing time.** With it on, keep 4 workers on a 20GB card: it already peaks at 18.2GB.
- **Without it, 6 workers gave about 20% more throughput than 4.** Neither RAM nor CPU was used up.
- **At 8 workers, the card's memory filled and the NVIDIA driver hung.** That froze the server until it was power-cycled, while RAM still had 5.9GB free. Stay at 6 or fewer on a 20GB card, and check `nvidia-smi` with every worker busy before raising it.
- **Without a GPU** (and so without the contextual AI), 4 workers managed about 4 seconds per document.

These are short test documents. Long documents take longer and use more memory per worker.

### Long PDFs and memory

A worker loads the PDF layout models on its first PDF and keeps them, on top of its other models. Finding a PDF's headings, paragraphs and tables then takes memory for each page read at once, so a worker reads `PDF_STRUCTURE_PAGE_CHUNK` pages at a time (default 20).

In early tests on a development machine, using only the CPU, a process with just the layout models loaded peaked at:

| Pages at a time | Peak memory, 39-page PDF |
|---|---|
| 10 | 2.8GB |
| 20 (default) | 3.1GB |
| All 39 | 4.2GB |

Read all at once, a 100-page PDF reached 6.9GB. At 20 pages at a time it levelled off at about 3.5GB.

These figures haven't been measured on a server yet. Until they are, plan for each worker to peak at about 7GB of RAM: 3–4GB for its other models, and up to about 3.5GB more while it reads a long PDF. A worker that hasn't had a PDF stays at 3–4GB. After a long one, it may not give all of the memory back.

- **Choose the worker count for long PDFs arriving together.** Four workers each reading one could need about 28GB, before PostgreSQL, the backend and Ollama (about 4GB). On a 32GB server, use 2 workers with the contextual AI on, or 3 with it off. Four workers need more than 32GB.
- **Fewer workers saves more than smaller chunks.** Going from 20 pages at a time to 10 saved about 0.3GB per worker.
- **On a GPU host, the layout models use the card's memory too**, with a copy in each worker. How much hasn't been measured, and the worker counts in the table above were measured without PDF layout detection. Four workers and the contextual AI already peaked at 18.2GB of a 20GB card, so check `nvidia-smi` while every worker reads a PDF before relying on that count.

If the server runs short, lower `QCLUSTER_WORKERS`, then recreate the worker as above.

---

## Training and memory

Model training runs on the CPU, inside one of the worker processes. At the default span-length ceiling of 40 (`SPANCAT_MAX_SPAN_TOKENS`), training peaked at 16–19GB of RAM in the runs measured so far. The peak grows with the ceiling and with the number of reviewed documents, so leave headroom as more are reviewed. See [Span-length ceiling](../dev/training.md#span-length-ceiling).

Before training begins, the other worker processes restart and load no models until training ends, and the training worker drops its own. Measured on a 32GB server with four workers and the contextual AI loaded:

- With every worker's models still loaded, available memory fell to about 1.5GB during training.
- With the workers restarted, about 16.6GB was available before training. That rose to about 24.5GB with Ollama's prompt cache turned off, which `docker-compose-prod.yml` does (see [Ollama settings](configuration.md#ollama-settings-in-docker-compose-prodyml)).
- With the cache still on, available memory fell to about 1.7GB at the training peak of 18.6GB. With it off, the peak should leave about 9GB free. That figure is an estimate; it hasn't been measured during a full run yet.

So a 32GB server has room for training at ceiling 40 only with the cache off, and not much to spare. On a smaller server, or at a higher ceiling, check the worker log at the start of a run:

```bash
docker compose logs worker | grep "Available memory before training"
```

The figure takes the container's memory limit into account. If a run dies partway through and the server's kernel log shows the out-of-memory killer, the server needs more RAM or a lower ceiling.

**Document processing pauses while training runs.** Users can still upload and re-submit documents. Those documents show **Waiting for training** and start automatically, oldest first, when the run ends, and the case page shows a banner meanwhile. Training first waits for any document already processing to finish, then took 33–45 minutes on that 32GB server at ceiling 40. Exports keep working throughout. Schedule training out of hours, and avoid starting a manual run while people are processing documents. See [The training window](../dev/training.md#the-training-window).

---

## Scheduled jobs

The worker runs these on its own, so it must always be running:

| When | Job |
|------|-----|
| Daily at 02:00 UTC | Deletes cases past their retention date, if `AUTO_CASE_DELETION_ENABLED` is on |
| Daily at 02:00 UTC | Clears original files from finished cases, if `DELETE_ORIGINAL_FILES` is on |
| Every 5 minutes | Marks documents whose processing died as **Error** |
| Every 5 minutes | Starts documents left waiting by a training run that was stopped before it finished, and clears that run from the queue |
| On the schedule administrators set | Model training. See [Model Training](../user-guide/training.md) |

The jobs are saved to the database each time the backend starts, and each checks its setting when it runs. See [How retention works](configuration.md#how-retention-works).
