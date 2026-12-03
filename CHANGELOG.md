# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **SpanCat now runs on an NVIDIA GPU during document processing.** spaCy needs `cupy` to use an NVIDIA GPU, and the image didn't have it, so SpanCat ran on the CPU even on a GPU host. `cupy-cuda12x` is now a dependency on Linux x86_64. A worker given the GPU by `docker-compose-prod.gpu.yml` loads SpanCat onto it and logs `Loading SpanCat model … on the GPU.`. On a test host with an RTX 4000 Ada, SpanCat ran 4.8× faster over the same 10 documents, with identical spans, and a document took 50 s instead of 64 s. SpanCat draws its GPU memory through PyTorch's allocator, so it shares one pool with GLiNER. Each worker process loads its own copy: with all four loaded and Gemma in Ollama, a 20GB card had about 15GB in use. Training stays on the CPU, because at a ceiling of 40 one training batch needed 18.5GB of GPU memory and ran out on that card. A larger card, of about 40GB or more, could train on the GPU, but that isn't enabled or tested (see `docs/dev/architecture.md`). Training also switches spaCy back to the CPU explicitly, so a run in a worker that has already processed documents doesn't follow SpanCat onto the GPU. Macs and other platforms are unchanged

- **Sign-ins, document views and downloads are now in the audit log.** Each is an access entry (`ACCESS`), and a new event column in the Django admin's audit log says which kind: `login`, `login_failed`, `view` or `download`. A sign-in, by password, by Microsoft or to the Django admin, is logged against the account. A failed password sign-in is logged against the account it named, without an actor, or against the typed username when no account has it. The password is never recorded, and an attempt the login throttle turns away is not logged. Opening a document on the review or view page logs a view of the document. The view page now loads through the review endpoint to do this, as the plain document endpoint is also polled for status by the case's document list. Downloading an original document, a disclosure package or a training document logs a download of its record. Downloads are logged only where Django serves media files itself, which is production: with `DEBUG` on, Django's static file helper serves them and nothing is logged. Sign-outs are not logged: signing out ends the session in the frontend without telling Django

- **Every page has its own browser tab title**, such as "Cases | Tractor", "Review Document | Tractor" or "Settings | Tractor", instead of the bare URL. Titles are deliberately generic: a case's reference and a document's filename are left out, because tab titles end up in browser history and a filename can contain a person's name

- **Gemma's operational suggestions now fill the gaps other detectors leave.** Gemma reads a document in context, so it can mark a whole free-text log entry or narrative passage, but deduplication dropped any Gemma span that overlapped another detector's span in full, and those passages nearly always overlap a part SpanCat already found. So almost everything Gemma added was thrown away before a reviewer saw it. Each Gemma Operational Data span is now cut down to the text no other detector or span rule covers, of any type, and each remaining piece becomes its own pending Operational Data suggestion with the AI (Contextual) source. Text another detector marked keeps that detector's suggestion, so nothing is relabelled or suggested twice. Pieces are trimmed of surrounding whitespace and separator punctuation. A Gemma span nothing overlaps is suggested whole, as before. Either kind is dropped if, trimmed, it has no letter or digit or is shorter than `GEMMA_GAP_FILL_MIN_CHARS` (default 30 characters, chosen by replaying evaluation output: shorter suggestions were almost all outside the highlights, many of them short system printouts), so the queue isn't cluttered with scraps. Gemma's Third-Party PII output still drops on any overlap, because it was much noisier. An accepted piece is ordinary accepted Operational Data and feeds SpanCat training (see ADR-0005)

- **Each document records how long its processing took.** A document now keeps when the worker started and finished its latest processing run (`processing_started_at`, `processing_finished_at`), and the worker logs the duration on success. Time spent waiting in the queue is not counted. The times are set whether processing ends ready for review, with nothing extracted, or in a crash, and are cleared when a document is resubmitted. Previously the only record was django-q's task history, which is trimmed, so how long processing took, for example with the Gemma stage on, could not be checked afterwards

- **An occurrence report's role-dependent fields are now withheld as third-party information unless the data subject is the reporting person.** The reported time, summary and original incident report each come out as one pending Third-Party PII suggestion covering the label and its value, including any lines the value wraps onto. A field ends at a blank line or at the next line that starts with a label: a capitalised label of up to four words, then a colon followed by a space or the end of the line. So a wrapped line such as `advised as follows: the matter will be filed` stays inside the field. A detector span that crosses a field's edge keeps only its part outside the field. Previously the reported time went undetected and was disclosed, and the summary and original incident report were redacted under the wrong category, as operational data. The data subject's role is read from their own line in the document's `Involved persons:` section, and only a line the identity matcher confirms unambiguously counts. Dates of birth are read in the identity matcher's formats, including long-form dates such as `2 January 1960`, and a line whose date of birth cannot be read never counts as the data subject's on the name alone. Every uncertain reading withholds the fields: no matching line, a match on a shared surname only, a line with no role, matching lines that disagree, or more than one `Involved persons:` section in the document. A document without that section is processed exactly as before. The suggestion carries no rationale, is never reattributed to the data subject, and is auto-accepted like any other in auto-accept mode. This is the first rule run by a new span-rule step in the extraction pipeline. The step runs on each detector's output before priority deduplication, so a rule can drop detector spans and add its own, which outrank every detector. The occurrence-report wording is committed as declarative rule data (`training/span_rules.py`, see ADR-0001)

- **When the data subject is the reporting person, an occurrence report's role-dependent fields are now disclosed.** The reported time, summary and original incident report are left unredacted. Previously SpanCat put one operational span over each whole summary and original-incident-report line, and the reviewer had to reverse it on every report the data subject made. From every detector's output, the rule drops each span within one of these fields that either reaches into its label or covers its whole value, including any lines the value wraps onto. A span that crosses a field's edge keeps only its part outside the field, so it neither partly redacts the disclosed field nor discloses the text around it. Spans lying strictly inside the value are kept, so a third party named in the summary stays redacted even when only a lower-priority detector found them, because the rule runs before priority deduplication. "Person reporting" counts when it is any one of the data subject's roles, including combined roles such as `Person reporting; Victim`. Every uncertain reading still withholds the fields. No redaction row records the disclosure and no rationale is written, an accepted exception to "no suggestion is silently discarded" (see ADR-0001). An operational code inside a disclosed field, such as a closure code, is disclosed unless a detector finds it on its own

- **A standalone sweep for the SpanCat span-length ceiling** (`scripts/sweep_spancat.py`). The ceiling decides what the model can ever predict — an annotation longer than it is never proposed as a candidate, so it cannot be learned — and raising it grows peak memory far faster than it grows coverage. That trade-off was previously unmeasurable without standing up the whole application on a machine big enough to reach the interesting end of it. The script trains at several ceilings from a folder of highlighted DOCX files alone, with no database, settings, task queue or containers, and reports precision, recall, F1, per-epoch history, wall clock and peak memory for each as JSON and a markdown table. `--corpus-only` answers the coverage half in seconds without training anything: span lengths are a property of the corpus and the tokenizer, not of the ceiling, so one pass reports what share of annotations every candidate ceiling would leave unreachable. Each ceiling trains in its own subprocess, so its peak memory is its own rather than the high-water mark of every run before it, and a ceiling killed for exhausting memory does not take the other ceilings' results with it. The first sweep (127 documents, 18,492 annotations, on a 4-vCPU/32GB machine) measured F1 0.9704 at a ceiling of 40 for 16.0GB peak memory, F1 0.9720 at 56 for 26.5GB, and 64 OOM-killed above 31.2GB — so 40 stays the default, and memory rather than time is the binding constraint

- **The data subject's own contact details are now recognised as theirs, not marked as a third party's.** A phone number, address, email, postcode, NHS or NI number sitting in the same block as a name that matches the case record is proposed as Data Subject Information, with the reason shown next to it: *"In the same table row as "BLOGGS, Joe", which matches the name recorded on this case."* Previously only the data subject's name and date of birth were ever identified as theirs, so their own landline was redacted from a disclosure made to them. A block is a table row, a paragraph, a heading, or — for pasted text and PDFs, which carry no structure — a line; records pasted out of a source system arrive one per line, which is the shape attribution reads. Attribution is deliberately unwilling to guess: a block containing two people, or none, resolves to nothing and the detail stays third-party, as does any span whose detected kind is unrecognised. Over-redaction is the direction this is built to fail in, because the opposite failure discloses someone else's details
- **Correcting a wrong attribution makes it stick for the rest of the case.** Once a reviewer marks a detail as Third-Party PII, it is never proposed as the data subject's again in that case, so a correction is made once rather than repeated on every document that contains the same text. The correction is read back off the reviewer's own decision — the reclassified redaction is the record, with its provenance — so there is nothing to keep in step with it. A match against the name or date of birth held on the case record is unaffected, being recognition rather than a guess, and nothing carries between cases: whose a phone number is depends entirely on the case
- **Inferred data subject information waits for confirmation.** Unlike a name or date of birth taken from the case record — which is recognition of the case's own entry, and so is accepted on sight — an attribution is the system's reading of a layout, and nothing has confirmed it. Those suggestions are created pending, carrying their reasoning, and the document cannot be marked complete until a reviewer has decided on each one. (Auto-accept review mode covers them like any other suggestion, as that mode's whole contract is that decisions are pre-made and checked against the document itself.) Case-wide propagation now waits for a human too: it fires when a reviewer accepts a redaction as Data Subject Information — whether by highlighting text, changing a suggestion's type, or confirming an inference — and no longer on a machine-made label, which would have broadcast an unconfirmed guess to every document in the case

- **Person-name detection for record-style layouts.** Names written as `SURNAME, Forename`, `SURNAME, Forename Middlename`, `SURNAME, I.` or with an honorific (`Mr Alan Turing`) are now matched as whole names by built-in pattern recognizers. The NER model reads these layouts poorly — an all-caps surname at the start of a record scans as a heading, so it returned the surname alone, below the confidence threshold, or nothing at all, and a name split into fragments cannot be attributed to anyone. A bare `Forename Surname` is deliberately *not* pattern-matched: with no comma, full stop or title there is no structural signal separating it from ordinary capitalised prose (`Police HQ`, `Domestic Incident`), so that case stays with the NER models. Note that Presidio compiles patterns case-insensitively by default, which would make capitalisation — the entire signal here — meaningless; these patterns scope it off explicitly
- **The data subject's own details are now labelled as Data Subject Information instead of being dropped.** A span matching the name or date of birth held against the case is created as a DS_INFO redaction, accepted on sight under its own provenance (`Data subject record match`) — this is the case owner's own entry recognised in the document, not an inference, so it needs no confirmation. The reviewer sees in purple what the system believes is the data subject's, and can correct it. Previously the suggestion was discarded outright, so the system's belief about whose data it was never reached the person reviewing it: a wrong call could not be seen, corrected, or audited. Operational markings are never reattributed — they stay operational even inside the data subject's own details, because what makes them redactable is the marking, not whose record they appear in

### Changed

- **Deleting a case now deletes its audit history too.** A case deleted by hand, in bulk from the retention settings, by the retention task or from the Django admin takes with it every audit log entry about the case and its documents, redactions, context notes, internal reviews, exports and training-run links, and the Django admin's change history for them. Those entries held the data subject's name and date of birth, filenames and the redacted text, and outlived the case, so a retention deletion left the personal data in the log. Entries for records deleted earlier, such as redactions removed during review, are found too: each entry is now tagged with its case or document. Entries written before this change have no tag and are matched by the ids of the case's remaining records instead, so an older entry for a record already deleted stays. Nothing records the deletion itself: the case's own deletion entry goes with the rest

- **GPU passthrough is now an override file, `docker-compose-prod.gpu.yml`, instead of commented blocks to uncomment in `docker-compose-prod.yml`.** Uncommenting left a local edit in a tracked file, which then got in the way of every `git pull` and branch switch on the host. Add the override with a second `-f`, or set `COMPOSE_FILE=docker-compose-prod.yml:docker-compose-prod.gpu.yml` in `.env`. It gives the GPU to both `ollama` and `worker`. **A host that uncommented the blocks:** discard that edit before pulling (`git checkout -- docker-compose-prod.yml`) and add the override, or the next `up` runs without the GPU
- **nginx's port 80 is now published on the host's loopback address only, by default.** It was published as `80:80`, on every interface. Docker publishes ports with its own firewall rules, which take effect before `ufw` or `firewalld` see the traffic, so on a fresh host the site, including `/admin/`, was reachable from the internet even with `ufw` closing port 80. A TLS terminator on the same host, such as cloudflared or Caddy, reaches nginx at `127.0.0.1:80` as before. **Breaking for a deployment whose TLS terminator or load balancer is on another machine:** set `NGINX_BIND_ADDRESS=0.0.0.0` in `.env` before the next `up`, and restrict access with a firewall outside the host
- **The worker's Gemma timeout message now points at the GPU first.** It said to raise `OLLAMA_TIMEOUT` on a slow Ollama host. On a test host the real cause was an Ollama container that had lost its GPU and was running Gemma on the CPU, and raising the timeout would have hidden that behind six-minute documents. The message now says to check that `ollama ps` shows the model on the GPU, and to raise `OLLAMA_TIMEOUT` only if it does and the GPU is just slow
- **The built-in Contextual AI prompt now asks for Operational Data as well as third-party information.** The old default asked Gemma only for passages disclosing something about a third party and never mentioned operational information, so on a fresh install Gemma returned no Operational Data at all and gap-filling (ADR-0005) had nothing to add. The new default asks for both types the extractor accepts: Operational Data, such as internal log entries and their narrative, investigative actions, interview and exhibit details, and staff and system identifiers; and Third-Party PII. It asks for whole passages rather than fragments. Against 15 highlighted documents on `gemma4:e4b`, it found 65–78% of the operational text the trained model missed in two runs, against none for the old default. A prompt already saved in Settings is not changed on upgrade: click **Reset to default** in the Contextual AI Prompt dialog and save to use the new one
- **The Ollama image is pinned to `ollama/ollama:0.40.17`** in both compose files, instead of `latest`. A fresh deployment could otherwise pull a newer Ollama than the one Gemma's settings were tested with, and two hosts could run different versions. 0.40.17 is the version the stack was tested with on an NVIDIA GPU, with structured output and the context-length setting. Upgrading is now a deliberate change of the tag
- **SpanCat training is now separable from Django.** The training itself — building the pipeline, aligning annotations, dividing over-long ones, the epoch loop — moved to `training/spancat.py`, which reads no database, settings or clock; collecting the corpus, claiming the training slot, honouring a Stop from the UI and registering the finished model stay in `training/tasks.py` and reach in through a `should_stop` and an `on_epoch` callback. This is what lets a sweep train exactly the way the application does instead of a copy of it that quietly drifts. Behaviour of a run started from the UI or the scheduler is unchanged

### Removed

- The `train_spancat` management command. It existed to run training outside django-q's per-task timeout and redelivery, both of which are now handled (`retry` raised above the task timeout, with a stoppable run and a heartbeat), so a run can simply be started from the application. Training off-box no longer needs the application at all — see `scripts/sweep_spancat.py`

### Fixed

- **Gemma no longer loses chunks when several documents process at once.** Ollama works on one request at a time and queues the rest, and `OLLAMA_TIMEOUT` counted the time a request spent in that queue. With four documents processing on a GPU test host, three chunks timed out at exactly 120 seconds while still waiting their turn, and their suggestions were lost. The workers now take turns at Ollama instead: a chunk is sent only while its worker holds one of `OLLAMA_MAX_CONCURRENT` slots (default 1, a Postgres advisory lock), and the timeout starts then. Waiting workers queue in Postgres, which serves them before a worker that has just sent a chunk, so documents processing at once take turns chunk by chunk and a long document can't hold Ollama for its whole run. A run cancelled while waiting stops within 5 seconds without sending anything more. `docker-compose-prod.yml` sets Ollama's `OLLAMA_NUM_PARALLEL` from `OLLAMA_MAX_CONCURRENT`, so the two match, and sets `OLLAMA_KEEP_ALIVE=-1` so Gemma stays loaded: loading it again after 5 idle minutes added 55 seconds to the first chunk. The worker now also logs Gemma's progress at INFO, naming the document on each line: each chunk's time and suggestions, any wait for Ollama of a second or more, a total with the number of chunks lost, and how many suggestions gap-fill kept
- **The audit log now records who made each change through the app.** Every entry from the web app or an API key was saved with no actor, so the log showed what changed but never who changed it. Only changes made in the Django admin had one. The audit middleware read the user before the request reached the API view, and the API authenticates its JWT and API-key callers inside the view, so at that point every caller looked anonymous. The user is now read when the entry is saved, after authentication. Each entry also keeps the actor's email (`actor_email`), shown in the admin and searchable, so it still names the person after their account is deleted. Changes made by background work, such as processing a document, still have no actor. Entries written before this fix stay without one
- **Bulk decisions are now in the audit log.** Accepting, rejecting or resetting several redactions at once wrote nothing to the log: accepting a selection or every match of a text across the case, auto-accept, and case-wide and data-subject propagation all change redactions with a single database update, which the audit log never sees. So who accepted a redaction was only on record when it was decided on its own. Each of these now writes one entry per redaction it changes, in the same format as a single decision and with the user who made it, and a redaction the decision leaves unchanged gets no entry. Opening and closing an internal review also now logs the case's status change. Each bulk decision now runs one more query to lock and read the rows it changes, and one audit insert per changed redaction
- **Settings, custom recognizers, API keys and user accounts are now in the audit log.** Changes to the export, review-workflow and LLM prompt settings, to custom recognizers with their patterns and deny-list terms, to a redaction's context note, to API keys and to user accounts were not recorded. An API key's hash and last-used time are left out. A user's last-login time is left out, and a password change is recorded with the hash masked
- **Cancelling a document while it is processing now sticks.** Cancel removed the task from the queue, which only helps before the worker starts it. For a document already being processed it deleted the redactions and set the document back to Unprocessed, but the running task checked the status only once, at the start. When extraction finished it wrote the text and redactions and marked the document Ready for Review, undoing the cancel: on a test host, a cancel 5 seconds into processing was overwritten 55 seconds later with 225 redactions. The task now remembers the processing run it started under, and before each write of its results it locks the document and checks it is still that run's. If the document was cancelled, resubmitted under a new run, or deleted in the meantime, the old run discards its results and logs `discarding this run's results`. That also stops a cancel-then-resubmit from having two runs write redactions to the same document, and a document deleted mid-processing no longer ends in an unhandled save error. A cancelled run also stops early instead of finishing work it will throw away: it checks before the detectors start and before each Gemma chunk, and skips the rest, logging how many Gemma chunks it skipped. A chunk already sent to Gemma, and the other detectors once started, still run to the end, so a cancel takes effect within about one chunk. Before, a cancelled run kept the GPU busy until the end, which slowed any run behind it: on a test host, a resubmitted document took 124 seconds instead of about 64 while the cancelled run finished alongside it. A crash after a cancel no longer marks the document Error. An upload no longer wipes the run it was just given: the upload saved the document a second time to set its filename, writing back an empty task id. A run without its id could not tell a resubmit from its own run: on a test host, after a cancel and a resubmit a few seconds later, the cancelled run went through all 3 Gemma chunks and wrote its results, and the resubmitted run discarded its own. A document is also now queued and given its run in one transaction, so the worker can never start a run before the document records it.
- **Removing a merged or grouped redaction in review shows one message, not one per part.** Clicking a highlight with the Remove tool removes every part of the card it belongs to, and each part showed its own "Suggestion reverted to pending." or "Redaction deleted." toast, so one click on a long merged passage stacked several. It now shows a single message with the count, such as "3 suggestions reverted to pending." or "1 redaction deleted and 2 suggestions reverted to pending." Removing a single item reads as before. Redo of a removal no longer shows a message, the same as redo of a single remove
- **The site no longer answers 502 after a rebuild until nginx is restarted.** nginx resolved `backend` and `frontend` to IP addresses once, at startup. `docker compose up -d --build` recreates those containers, and they can come back on different addresses, so nginx kept sending requests to the old ones. nginx now re-resolves both names through Docker's DNS every 10 seconds, so a rebuild is picked up within that window. nginx also starts, and keeps running, before the backend and frontend exist, answering 502 until they come up, where before it exited with `host not found in upstream`. This needs nginx 1.27.3 or later: on a host whose `nginx:alpine` image was pulled before that, run `docker compose -f docker-compose-prod.yml pull nginx` before `up`. **On an existing host, recreate nginx once after `up`** with `docker compose -f docker-compose-prod.yml up -d --force-recreate nginx`, adding `-f docker-compose-prod.gpu.yml` if the host uses it. `up` only recreates nginx when its image or settings change, and `nginx/default.conf` is bind-mounted as a single file, so a running nginx keeps the old file after a `git pull` and the fix isn't active until it's recreated
- **The worker's own log lines now appear in its container log.** django-q sets up its logging only when no logger above it has a handler, and the root logger has one, so its lines fell to root's `WARNING` level. The worker log stayed empty while the worker ran normally, and the deployment guide's check that the worker is running could not be made. django-q now logs at `LOG_LEVEL` (default `INFO`) through the same handler as the app's loggers: cluster start and stop, each worker process becoming ready, and each task processed
- **Downloading a disclosure package or training document works in production again.** The API put the requesting host in front of every local file link. When the browser asked, the link pointed at the public host, and the download code took any full URL for a cloud-storage link carrying its own access, so it opened it without the sign-in token and the media view answered 401. When the page's data came from the frontend server, which reaches Django over the internal network, the link pointed at `http://backend:8000`, which the browser can't reach at all. Local development hid both, because there Django serves media files without sign-in. The API now returns the storage's own URL: a path (`/media/...`) for local storage, which the frontend fetches through the signed-in API client, and the presigned URL unchanged for S3 or Azure, which still opens directly. The frontend also fetches any full URL on the app's own host with the sign-in token
- **Gemma's operational suggestions are now created as Operational Data.** Gemma reports each passage as `OP_DATA` or `PII`, but suggestions are typed from detector labels (`OPERATIONAL`, `THIRD_PARTY`), and an unrecognised label falls back to Third-Party PII. So every operational passage Gemma found was suggested as Third-Party PII, under the wrong type for review, export and training. The Gemma stage now reports detector labels like every other detector
- **Switching the active SpanCat model now takes effect for every document.** The switch was made in the web process, which loaded the model there and marked it active, but documents are processed by the worker's processes, each of which loaded a model on its first document and kept it. After a switch, processes that had already loaded a model went on using the old one while fresh ones used the new one, so consecutive documents could be processed by different models until each process was eventually recycled. The worker now checks which model is active on every document and loads it when it has changed. Setting a model active only marks it in the database, after checking its files exist; it no longer loads a full copy of the model into the web process, where nothing used it
- **A slow Gemma chunk can now be waited for.** Ollama's reply to each chunk had a fixed 120-second limit, so on a CPU-only or Apple Metal host a chunk that took longer was abandoned and its suggestions lost, with only a generic error logged. The limit is now `OLLAMA_TIMEOUT` (default unchanged at 120 seconds), and hitting it logs an error naming the setting to raise
- **A fresh production deployment no longer crashes the backend on first start.** The backend and worker containers share an entrypoint, so both ran database migrations at the same moment against an empty database; one lost the race with `relation ... already exists`, and with no restart policy it stayed down. Both also downloaded GLiNER into the same shared volume at once. Startup setup — migrations, `collectstatic` and the GLiNER download — now runs only in the backend, and the worker starts once the backend reports that setup has finished. Every production service now restarts unless stopped, so the stack also comes back after a host reboot
- **One slow request no longer blocks the whole API.** Gunicorn ran a single synchronous worker with its 30-second default timeout, so while one request hung every other user waited behind it. It now runs three workers with a 120-second timeout, adjustable with `GUNICORN_WORKERS` and `GUNICORN_TIMEOUT`
- **The Gemma stage no longer comes back empty on most chunks.** Requests to Ollama set no context length, so Ollama used its own default, often 4096 tokens. `gemma4:e4b` reasons before it answers, and on a 4000-character chunk the prompt plus that reasoning filled the window, so the reply stopped before any answer was written. The empty reply was treated as "nothing to redact", so on a production run four of five chunks contributed nothing and nothing was logged; a fifth was cut off partway through its JSON and logged only as a parse error. The context length is now set on every request from `OLLAMA_NUM_CTX` (default 16384). A reply cut off at that limit is logged as an error naming the setting, and an empty reply is logged as a warning, instead of either passing as a chunk with no findings
- **Sign-in works on HTTPS deployments again.** The frontend's server-side calls to Django — sign-in, token refresh and server-rendered API requests — go straight to the backend container rather than through nginx, so they carried no `X-Forwarded-Proto` header. With `USE_HTTPS` on, Django took them for plain HTTP and redirected them to `https://backend:8000`, which has no TLS, so every sign-in failed with "Sign-in is temporarily unavailable" and the stalled request held a Gunicorn worker until it timed out. These calls now tell Django the scheme the site is publicly served on, read from `BETTER_AUTH_URL` the same way the refresh cookie's `Secure` flag is decided, so an HTTP-only deployment is unaffected
- **Redacted table rows with empty cells now collapse in Remove text exports.** A run of fully-redacted table rows is meant to become a single row with `[...]` in its first cell, but an empty cell counted as unredacted content. So a redacted label beside a blank value, such as `Remarks:` with nothing after it, kept its own `[...]` row and split the run around it, and a table whose only content was redacted labels with blank values was printed instead of dropped. Empty cells are now ignored when deciding whether a row or table is fully redacted. The collapsed row keeps its empty cells so the table's edge stays straight
- **Scheduled training can now be created.** The training page's schedule card sends its task arguments as an object, which the schedules API rejected as "Not a valid string", so no schedule was ever created and scheduled training has never run. The API now accepts an object and stores it in the Python literal form django-q's scheduler reads back, so a scheduled run trains on the source it was created with
- **A third party sharing the data subject's surname is no longer silently dropped from review.** Data subject matching treated any detected entity whose words were all drawn from the stored name as being the data subject, so for a data subject "Joe Bloggs" a bare "Bloggs" referring to a different person entirely matched — and the handling for a match was to discard the suggestion, meaning no redaction row was created at all. That third party's name was not redacted, not flagged, and never appeared in the review queue for anyone to catch; cases involving relatives, where two people share a surname, are exactly where it triggered. Identity is now decided by a dedicated matcher (`cases/identity.py`) that answers yes, no, or *can't tell*, and only an unambiguous match is treated as the data subject. Anything uncertain — a shared surname, a forename alone, or a span that swallows a second person alongside the data subject — stays third-party and stays in the queue. Name comparison is order-free and punctuation-insensitive, so "BLOGGS, Joe", "Mr Joe Bloggs" and "O'Brien"/"OBrien" are recognised as before, and a date of birth now corroborates or refutes a name rather than being matched in isolation
- The review page no longer mistakes ordinary machine-accepted redactions for auto-accept review mode. The mode was inferred from the presence of any redaction accepted by something other than a human, which was already wrong for propagated acceptances and would now fire on nearly every document; it is reported by the API from the setting itself
- **Training and inference now read a Word document identically.** Two separate implementations of "turn a DOCX into NER text" existed — one inline in the training task, one in `training/extraction.py` — and they disagreed on every document they were given. The training side kept blank paragraphs the pipeline drops, and it walked `paragraph.runs`, which silently omits runs nested inside hyperlinks: that text, and any highlight an annotator had applied to it, never reached the training data at all. SpanCat was therefore trained on strings the pipeline never produces. Both paths now share a single walk of the document, with a test asserting the two outputs are identical so they cannot drift apart again. Annotation spans are also trimmed of surrounding whitespace before training — spaCy silently discards any span it cannot align to token boundaries, so a highlight overrunning its word by a space was being thrown away unreported

---

## [0.6.0] - 2026-08-11

### Added

- **Auto-accept review mode**: admin toggle (Settings → Review Workflow) that automatically accepts all NER redaction suggestions when a document is processed. Reviewers must scroll through the full document before marking it complete, and auto-accepted redactions are excluded from SpanCat training
- **Data subject information propagation**: accepting a DS_INFO redaction automatically finds and accepts matching text (including plural/singular variations) across all other reviewable documents in the case; newly uploaded documents inherit the case's accepted DS_INFO terms on processing
- **Retention management**: Settings page for global automatic case deletion, lists of cases past or approaching their retention review date, and bulk case deletion
- **Disclosure style option** on document export settings: redactions in disclosure PDFs rendered as black bars or removed entirely (adjacent removals merge into a single `[...]` marker; fully redacted rows, cells, and lines are suppressed)
- Case list search and filtering
- Drag-and-drop document upload
- `Document.start_processing()` method to transition a document into processing state and dispatch the async task
- Paste Text tab (alpha) on the Add Document dialog — allows creating a document by pasting plain text directly, without uploading a file. The pasted content is stored as a `.txt` file and processed through the same NER pipeline as uploaded documents. Table formatting is not preserved.
- **Structured application logging**: an explicit `LOGGING` config wires the `cases`, `training`, `authentication` and `django.request` loggers to stderr with timestamps, level, logger name and source line. Django's default configuration only handles the `django` logger, behind a `require_debug_true` filter — so with `DEBUG=False` every application `logger.info` was discarded outright, and errors reached the console only via Python's `lastResort` handler (WARNING and above, unformatted, no context). Level is configurable with `LOG_LEVEL`
- **API exception handler** (`backend.exception_handler`): unhandled exceptions now return a JSON `detail` carrying a short reference id that also appears on the logged traceback, so a user-reported error can be tied back to a stack trace without a reproduction — previously they surfaced as an HTML 500 page with no machine-readable body, leaving the frontend nothing to display. Field-validation errors gain a `detail` alongside their per-field data, handled 4xx are logged at INFO, and 5xx with a traceback
- Makefile with backend and frontend targets for run, test, lint, format, and migrations
- `sec-audit` Makefile target (`be-audit`, `be-check-deploy`, `fe-audit`): report-only local scans for Python/npm dependency CVEs (pip-audit, npm audit) and Django's `check --deploy` production checklist

### Security

- WeasyPrint PDF export no longer fetches external resources while rendering — a custom URL fetcher rejects everything except `data:` URIs, closing off local-file-read and SSRF vectors via crafted document content or export header/footer/watermark settings
- Fixed a CSS string-escaping bug in export header/footer/watermark text where a value ending in a backslash could break out of the quoted CSS string and inject arbitrary CSS (backslashes are now escaped before quotes)
- **BREAKING:** Password login (`/api/account/login`) is now rate-limited to 10 requests/minute per IP, mitigating brute-force and credential-stuffing attacks. API clients must handle `429 Too Many Requests` from this endpoint, which it never previously returned
- Custom recognizer regex patterns are now rejected at creation time if they exhibit catastrophic backtracking (ReDoS), probed under a wall-clock timeout; pattern length is also capped
- DOCX uploads are now rejected if their declared inflated size or compression ratio is abnormally large (zip bomb protection), before the file is loaded into memory for text extraction
- Added a `Content-Security-Policy` header to the frontend, restricting scripts/styles/images/connections to the app's own origin and blocking clickjacking/`<base>`/form-hijack vectors
- **BREAKING:** Media files are now served through an authenticated backend view instead of directly by the web server; the view returns 404 for directory paths and files missing from storage. Any existing direct link to a `/media/` URL will now require authentication, and unauthenticated integrations relying on those URLs will stop working
- Case API endpoints hardened: bulk redaction update payloads are validated (400 on missing/invalid fields), export requests return 409 while an export is already processing, and `case_reference` length limits are enforced in forms
- Blank entries filtered from `ALLOWED_HOSTS`

### Fixed

- **Sign-in failures now report what actually happened.** Every failure mode in the credentials path — wrong password, rate limiting, a Django 5xx, and network/TLS failures — was collapsed into `401 "Invalid username or password"` with the underlying error discarded unlogged. A production outage (`SECURE_SSL_REDIRECT` 301-ing the internal plain-HTTP call, failing the TLS handshake) therefore presented as bad credentials, and was slow to diagnose because nothing recorded the real cause. Failed backend calls are now classified as `credentials` / `throttled` / `upstream` / `network`, logged server-side with that classification, and returned as 401, 429 or 503 with a message matching the actual fault. The login form renders the server's message instead of hardcoding "check your credentials", so a rate-limited user is told to wait rather than to re-check a password that was never wrong. The same treatment is applied to token refresh and to the Microsoft SSO path, which previously had no error handling at all
- No error message from `auth.js` ever reached the browser: `APIError.from(status, "message")` passes a bare string where better-call expects a response *body object*, so every error serialised to an empty `{}`. Messages are now passed as `{ message }`
- A failed token refresh no longer ends the session unless the refresh token itself was rejected — a backend restart or the 15 s refresh timeout previously triggered the same forced logout as a genuine expiry, losing unsaved work
- Requests queued behind an in-flight token refresh now settle when that refresh fails, instead of leaving their promises pending forever behind a spinner
- Data subject information is no longer removed from removal-style disclosure exports — with the disclosure style set to Removal, accepted DS_INFO redactions were collapsed into `[...]` markers exactly like third-party PII, defeating the purpose of the disclosure document. The document view page had the same blind spot: its final preview blacked out DS_INFO along with everything else, and now leaves it readable (the color-coded view keeps its purple highlight)
- DS_INFO terms edged with punctuation (e.g. collar numbers like `#071234`, or `O'Brien (Jr.)`) now propagate across case documents — the word-boundary regex around each term never matched when the term started or ended with a non-word character
- Custom recognizer changes now take effect on the next processed document in all processes — including qcluster workers — without a restart. Presidio analyzers are served from an immutable per-document snapshot whose freshness is a content fingerprint of the recognizer tables, replacing the signal-based cache invalidation that only worked in the web process and missed bulk/queryset edits. Engine builds are also now thread-safe and load half as many spaCy instances.
- Case-decision propagation no longer leaks machine-accepted redactions into SpanCat training data — propagated decisions were previously indistinguishable from human accepts and contaminated every training run since auto-accept shipped
- A human re-confirming an auto-accepted redaction is now recorded as a human decision and included in SpanCat training (previously it stayed excluded)
- Admin-only UI elements (Retention Review nav item, API Keys, LLM Prompt Settings, and Retention Settings cards) not appearing until a hard page refresh after logging in. Root causes: (1) the `customSession` plugin renamed `isAdmin` → `is_admin`, causing a mismatch with the raw field name stored in better-auth's JWE cookie cache; (2) better-auth's `atomListeners` does not include the custom `/sign-in/username` endpoint, so `useSession()` was never notified to re-fetch after login. Fixed by keeping the field as `isAdmin` throughout and explicitly calling `authClient.$store.notify("$sessionSignal")` after a successful login.
- SpanCat training now extracts highlighted text from table cells in training documents, not just body paragraphs. Previously, any annotations in occurrence report tables (e.g. Link/No columns, involved-officer blocks) were silently ignored.
- Data subject name filter now handles inverted name formats (e.g. "COOPER, ALEX" in a document matching the stored name "Alex Cooper") using word-set subset comparison.
- Cancel document processing now actually removes the queued task — `OrmQ.key` holds the cluster name, not the task id, so the old lookup never matched
- Retention cleanup now deletes original files from storage rather than only clearing the database reference
- Export package generation no longer silently overwrites documents with identical sanitised filenames
- File downloads use absolute storage URLs natively (cloud storage backends) and defer blob URL revocation until after the download starts
- Per-thread database connections closed after parallel pipeline extractor stages, preventing connection exhaustion in the worker
- Microsoft SSO login no longer fails with an nginx 400 "Request Header Or Cookie Too Large". better-auth defaults to caching the OAuth provider's tokens (Microsoft access/id/refresh) in a chunked `account_data` cookie; Azure AD tokens are large enough that this ballooned to hundreds of KB across cookie chunks, which the browser then replayed on every request. Disabled via `storeAccountCookie: false` — the Microsoft tokens are exchanged for Django JWTs once at login and never used again — and the nginx header buffers were trimmed back to a modest bump accordingly
- better-auth endpoints routed to the frontend in the nginx production config
- Training document upload returns 400 when no file is provided
- Explicitly provided case retention dates are preserved instead of being overwritten by the DOB-derived default; model creation detected via `_state.adding` for UUID-pk models
- `Document.save()` derives `file_type` in the same format as the serializer (leading dot) and no longer overwrites caller-set fields
- `OLLAMA_ENABLED` environment variable boolean conversion
- Training Documents now use media settings overide to stop test data being uploaded to the directroy.

### Changed

- **Backend-owned span merging**: all span-merge rules now live in one backend module (`cases/span_merging.py`) covering both the review sidebar and export removal collapse. The review API ships a status-independent `merge_structure` block of merge pairs; the frontend merge implementation is replaced by rule-free partition mechanics, so accept/reject decisions still re-render instantly with no extra requests. Behaviour-identical relocation (phase 1 of the unification); display and export merge rules are unchanged
- **Redaction decision provenance**: the `auto_accepted` boolean is replaced by a `decided_by` column recording who made each decision (human reviewer, auto-accept mode, case-decision propagation, or DS_INFO propagation). All accept/reject operations must state their provenance — enforced at the API, ORM, and database-constraint level — and SpanCat training selection is now owned by a single canonical `trainable()` queryset. The `auto_accepted` API field is preserved read-only, so the frontend contract is unchanged
- Custom Presidio recognizers now run as the highest-priority extraction stage, so admin-configured patterns can no longer be overridden by learned SpanCat predictions
- DS_INFO propagation consolidated into a plan/apply module (`cases/ds_info_propagation.py`) with a read-only planning phase and a single writer of propagation acceptance state
- `training/services.py` split into `training/extraction.py` (document structure extraction and `DocumentStructure` dataclass) and `training/pipeline.py` (`ExtractionPipeline` and `build_default_pipeline`)
- `GLiNERModelManager` and `SpanCatModelManager` now inherit from `_ModelManagerBase`, giving each subclass independent singleton state and eliminating shared class-level `_instance`/`_lock`
- Task routing for the `cases` app centralised in `cases/tasks.py`; unhandled exceptions during document processing now log the traceback and mark the document `ERROR` rather than propagating silently
- Frontend services now use a shared `throwApiError` utility for consistent API error handling
- **Error messages across the app now show the backend's own explanation** instead of a generic "please try again". Around 50 call sites discarded the message `throwApiError` had already extracted, so a backend rejection (case already exported, document in the wrong status, permission denied) rendered as an invitation to retry something that could never succeed. A shared `resolveErrorMessage` decides on whether the server explained itself rather than on status class: it shows the server's reason when there is one — including 5xx responses, which now carry a support reference worth quoting — falls back to the caller's message when the response carried none (network failure, timeout, nginx HTML), and logs anything that is not a clean 4xx to the browser console so a reported failure can be recovered from the user's session
- `RedactionComponent` state logic extracted into `useRedactionState` hook; mark-all-in-case logic extracted into `useMarkAllInCase` hook
- SpanCat superset extension rule: when SpanCat predicts a span that strictly contains a same-label custom Presidio span (e.g. it captures "OIC / HUGHES, R. #0723222" while Presidio only matched "HUGHES, R. #0723222"), SpanCat's wider span replaces the narrower one instead of being dropped. This is intentionally limited to the SpanCat stage.
- SpanCat training task timeout increased from the cluster-wide 1800 s to 7200 s; ngram candidate sizes capped at 1–20 (was 1–50) to reduce memory pressure on large document sets; case document input capped at 500 most-recent documents per training run

---

## [0.5.1] - 2026-05-09

### Changed

- Bumped Python dependencies: Django 5.2.12 → 5.2.14, lxml 5.4.0 → 6.1.0, Pillow 12.1.1 → 12.2.0, pypdf 6.9.2 → 6.10.2, python-dotenv 1.1.0 → 1.2.2
- Bumped JS dependencies: fast-uri 3.1.0 → 3.1.2, postcss 8.4.31 → 8.5.14 (also added as a direct override to resolve transitive version conflict)

---

## [0.5.0] - 2026-05-09

### Security

- XSS prevention: table HTML in DocumentViewer now sanitised with DOMPurify before rendering
- JWT session callback no longer exposes `refresh_token` to client-side React components — only `access_token`, `user`, and `error` are returned
- ExemptionTemplate create/update/delete now restricted to admin users (`IsAdminUser`)
- `.docx` upload validation now checks magic bytes with `zipfile.is_zipfile()` in addition to file extension
- `SECRET_KEY` and `JWT_SIGNING_KEY` now raise a `ValueError` at startup if not set, preventing Django from starting with `None` signing keys

### Changed

- Licence changed from AGPL v3 to Mozilla Public License 2.0
- Authentication migrated from NextAuth to better-auth for improved session management
- Minimum training data threshold raised from 25 to 75 examples before a SpanCat training run will proceed
- `OLLAMA_CHUNK_SIZE` and `OLLAMA_CHUNK_OVERLAP` are now loaded from environment variables (previously only worked as Django settings overrides)

### Documentation

- CONTRIBUTING.md setup commands updated to use `uv` instead of `pip`/`venv`
- `docs/dev/setup.md` now includes the `python manage.py download_model` step required for first-time bare-metal setup
- `docs/dev/deployment.md` worker warning made more prominent; optional env var defaults clarified; Gemma model guidance updated
- `docs/dev/architecture.md` now documents the custom Presidio recognizer integration
- `docs/index.md` updated to correctly describe a four-model pipeline
- `docs/user-guide/training.md` added — covers scheduled training, manual training, uploading training documents, monitoring runs, and activating models
- `docs/user-guide/getting-started.md` typo fixes
- `frontend/.env.example` now includes `INTERNAL_API_HOST`
- `SECURITY.md` expanded with production security requirements
- `README.md` now includes a production deployment section
- `mkdocs.yml` updated to include the new training user guide

---

## [0.4.0] - 2026-04-19

### Added

- **Four-model NLP pipeline**: Gemma (via Ollama) added as a fourth extraction stage, performing contextual document analysis using a locally-hosted LLM. Results labelled `source=LLM` and shown with an **AI (Contextual)** badge in the review sidebar. Controlled by `OLLAMA_ENABLED` — fully optional
- **GPU acceleration**: GLiNER and SpanCat models now automatically use CUDA (NVIDIA) or MPS (Apple Silicon) via `_get_device()` in `training/loader.py`. NVIDIA GPU passthrough for the Ollama container supported via `docker-compose.gpu.yml`
- **Document chunking for Ollama**: Large documents automatically split into overlapping chunks before Gemma processing, with character offset correction before results are merged (`OLLAMA_CHUNK_SIZE` / `OLLAMA_CHUNK_OVERLAP`)
- **Custom Presidio recognizers**: Administrators can define organisation-specific entity patterns (regex with confidence scores, or deny lists) from Settings. Changes take effect immediately via signal-based singleton invalidation
- **LLM system prompt configuration**: The prompt sent to Gemma is configurable from Settings → Contextual AI Prompt and stored in a singleton model
- **Parallel NLP processing**: GLiNER, Presidio, and Gemma extractors now run concurrently to reduce document processing time
- Accessibility improvements: skip navigation link, `aria-current` on active sidebar item, autocomplete on login fields, `dvh` viewport units, reduced-motion CSS
- Dark/light mode toggle stored in context

### Changed

- Training section renamed to **Model Management** in the UI and API (`/api/model-management/`)
- Training documents are removed from the list when their associated training run is deleted

### Fixed

- Gemma extraction character offsets corrected for chunked documents (#102, #103)

---

## [0.3.0] - 2026-04-10

### Added

- **Three-model hybrid NER pipeline**: SpanCat (trained, highest priority) + GLiNER (zero-shot THIRD_PARTY) + Presidio (pattern-based THIRD_PARTY PII and OPERATIONAL refs). Replaces previous SpanCat + `en_core_web_lg` approach. Results deduplicated with priority SpanCat > GLiNER > Presidio
- GLiNER zero-shot model for THIRD_PARTY PII detection (names, orgs, locations, DOB, addresses) — works without training data
- Presidio with custom UK pattern recognisers: postcodes, NI numbers, NHS numbers, crime references, collar numbers
- `download_model` management command to fetch a GLiNER model from HuggingFace and register it as the active model
- Merged redaction display: adjacent same-type spans within a 2-character gap combined into a single sidebar item with a split action
- Bulk accept/reject for grouped redactions (same text + type) via `PATCH /api/cases/document/<id>/redactions/bulk/`
- Bulk redaction type change on merged items
- Isolated constituent management for merged redactions — split items can be individually accepted/rejected/type-changed
- Undo/redo support for redaction accept/reject actions; buttons moved into the redaction sidebar
- **Exemption templates**: predefined rejection reasons selectable when rejecting redactions, managed via Settings
- **Table extraction**: tables in DOCX and PDF documents extracted and rendered in the document viewer and exports
- **Export font selection**: configurable typeface for generated PDF exports
- **Header/footer/watermark**: customisable document header, footer, and watermark applied to exported PDFs
- **Production Docker Compose** (`docker-compose-prod.yml`): Gunicorn, nginx, django-q worker, optional managed database and Ollama services
- **Cloud media storage**: Amazon S3 and Azure Blob Storage backends alongside local filesystem, configured via `MEDIA_STORAGE`
- **MySQL support** as an alternative database backend
- **API key authentication**: external services authenticate with `Authorization: Api-Key <key>`. Keys stored as SHA-256 hashes, managed by admin users only
- `SessionWatcher` component for automatic redirect on session expiry
- Training status banner showing when a training run is in progress
- Original file auto-deletion after a configurable retention threshold
- `DS_INFORMATION` redactions excluded from disclosure PDF export
- Cancel document processing: in-progress documents can be cancelled, resetting to unprocessed status
- Training run and training document views in Django admin
- Resizable redaction sidebar with drag handle
- Font size control in document review and view
- Cumulative model training using all previous training data
- Automatic cleanup of model files from disk when a model entry is deleted
- JWT refresh token blacklisting: rotated tokens are blacklisted, preventing reuse
- MkDocs documentation site with user guide and developer guide
- Ruff linter integration

### Changed

- Migrated Python dependency management from `pip`/`requirements.txt` to `uv`/`pyproject.toml`
- Upgraded Python from 3.10 to 3.13
- Dockerfile and CI updated for `uv` and Python 3.13
- Settings page introduced to consolidate model management, training, and export configuration
- Navigation sidebar replacing the top header bar; user profile/logout button in sidebar
- Updated dependencies to address CVEs
- Removed unused `ocrmac` dependency

### Fixed

- Training documents reset to unprocessed when their associated training run is deleted
- Merged table cells no longer rendered as duplicated content
- Scroll behaviour when navigating merged redaction split/remove items
- Token refresh error handling and session expiry redirect
- Mismatched entity label types between SpanCat and NER models
- Unauthenticated users could access the training page
- Duplicate characters from inclusive/exclusive character offset mismatch
- Tables not displaying correctly alongside redactions
- Hydration warnings from client/server date mismatches
- Redaction context not saving due to function being overwritten

---

## [0.1.0] - 2025-01-07

### Added

- Document upload and text extraction (PDF, Word)
- Named Entity Recognition using spaCy for automatic redaction suggestions
- Accept/reject workflow for redactions
- Case management with status tracking
- Document export with original, edited, and redacted versions
- Custom SpanCat model training from accepted redactions
- Manual training document upload
- Scheduled training via django-q2
- Model versioning and activation
- Microsoft Entra ID SSO authentication
- JWT-based API authentication
- Audit logging for compliance
- WCAG 2.2 AA accessibility compliance (partial)

### Security

- Django CSRF protection enabled
- XSS prevention via template auto-escaping
- SQL injection prevention via ORM
- Environment-based secrets management
