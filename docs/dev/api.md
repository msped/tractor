# API and Authentication

The backend's REST API is served under `/api/`, except `/api/auth/`, which belongs to better-auth in the Next.js frontend. Every endpoint needs a signed-in user or an API key. **Admin** marks endpoints that need an administrator (`is_staff`).

## Endpoints

### Accounts (`/api/account/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/account/login` | Sign in with username and password (throttled) |
| POST | `/account/logout` | Sign out. Blocks the refresh token sent as `refresh` |
| GET, PUT, PATCH | `/account/user` | The current user |
| POST | `/account/token/verify` | Verify an access token |
| POST | `/account/token/refresh` | Exchange a refresh token for a new access token |
| POST | `/account/microsoft` | Sign in with a Microsoft Entra ID token |
| GET, POST | `/account/api-keys` | List or create API keys. Admin |
| DELETE | `/account/api-keys/<id>` | Revoke an API key. Admin |

### Cases

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET, POST | `/cases` | List or create cases |
| GET, PUT, PATCH, DELETE | `/cases/<case_id>` | A case. A delete returns 409 with the reason while the case has to be kept (see `cases/deletion.py`). Changing the retention date of a case that is disclosed or being exported returns 403 unless you're an administrator |
| POST | `/cases/<case_id>/export` | Generate the disclosure package. The first one returns 400 with the reason if the case's retention date is today or earlier |
| GET | `/cases/<case_id>/exports` | Past disclosure packages |
| GET | `/cases/<case_id>/exports/<export_id>/diff` | Redactions changed between a package and the one before |
| GET | `/cases/<case_id>/diff` | Live redactions against the latest disclosure |
| POST | `/cases/<case_id>/reviews` | Open an internal review |
| POST | `/cases/<case_id>/reviews/complete` | Complete the review: re-export and re-lock |
| POST | `/cases/<case_id>/reviews/abandon` | Abandon the review: restore the snapshot and re-lock |
| POST | `/cases/<case_id>/redactions/bulk-by-text` | Accept or reject every pending redaction of the same text and type across the case |

### Documents

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET, POST | `/cases/<case_id>/documents` | List or upload documents |
| GET, PUT, PATCH, DELETE | `/cases/documents/<document_id>` | A document. `processing_error` says why it's in Error, and `processing_issues` lists [problems that didn't stop it being processed](processing.md#problems-that-dont-stop-processing) |
| POST | `/cases/documents/<document_id>/resubmit` | Process again |
| POST | `/cases/documents/<document_id>/cancel` | Cancel processing |
| GET | `/cases/documents/processing` | Every document running, queued or waiting for a training run, across all cases. Each has its case's id and reference, its `state`, when it was queued, started and finished, `processing_error` and `processing_issues`. See [Document Processing](processing.md#what-administrators-can-list). Admin |
| GET | `/cases/documents/processing/ended` | The same for documents whose latest run has ended, newest first and paginated (`page`, `page_size`). `?state=finished` or `?state=error` gives only those. Admin |
| GET | `/cases/<case_id>/document/<document_id>/review` | A document with everything the review page needs |

### Redactions

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET, POST | `/cases/document/<document_id>/redaction` | List or create redactions. `?include=merge_structure` adds the merge links |
| GET, PUT, PATCH, DELETE | `/cases/document/redaction/<id>` | A redaction, including accepting and rejecting it |
| PATCH | `/cases/document/<document_id>/redactions/bulk` | Accept, reject or retype several redactions |
| POST, DELETE | `/cases/document/redaction/<id>/context` | Add or remove a redaction's context note |
| GET, POST | `/cases/document/redaction/<id>/propagation` | Preview or apply case-wide Data Subject Information propagation |

### Settings

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET, PATCH | `/cases/settings/export` | Export settings. Admin |
| GET, PATCH | `/cases/settings/review-workflow` | Automatic acceptance. Admin |
| GET | `/cases/settings/retention` | Retention settings, and disclosed cases past or near their retention date. Admin |
| POST | `/cases/settings/retention/bulk-delete` | Delete several cases. Returns 409 and deletes none if any was never disclosed or is before its retention date. Admin |
| GET, POST | `/cases/exemptions` | List exemption templates, or create one (Admin) |
| GET, PUT, PATCH, DELETE | `/cases/exemptions/<id>` | An exemption template. Admin |
| GET, PATCH | `/llm-prompt-settings` | The contextual AI prompt. Admin |
| GET, POST | `/model-management/custom-recognizers` | List or create custom recognizers. Admin |
| GET, PUT, PATCH, DELETE | `/model-management/custom-recognizers/<id>` | A custom recognizer. Admin |
| POST | `/model-management/regex/validate` | Test a regex against sample text. Admin |

### Models and training (Admin, except the training window)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET, POST | `/models` | List or register models. `control_score` is how each did on the control set, or null when there's no control set. Its `whole_process` says whether those figures are `current`, `out_of_date` or `missing` |
| GET, PUT, PATCH, DELETE | `/models/<id>` | A model. `is_active` is read-only here |
| POST | `/models/<id>/set-active` | Make a model the active one. When it does worse than the active model on the control set, or can't be compared with it, returns 409 with a `comparison` of the two and changes nothing. Send `{"confirm": true}` to go ahead |
| POST | `/models/score` | Queue a score for every model with either set of figures missing or out of date, to run one at a time. Returns how many as `queued`, or refuses as below |
| GET | `/models/<id>/score` | A model's latest figures for each control document, by name and without any document text. `whole_process` has the figures for the whole detection process, for each kind of highlight and each document, whether they're out of date, how many documents were left out for having no data subject, and the reason when there are no figures. Returns 404 when it hasn't been scored |
| POST | `/models/<id>/score` | Queue a score on the control set. Returns 400 when there are no control documents, and 409 while a training run is live or the model is already being scored |
| GET, POST | `/training-docs` | List or upload training documents. One that's in the control set returns 400 |
| GET, PUT, PATCH, DELETE | `/training-docs/<id>` | A training document |
| GET, POST | `/control-docs` | List or upload control documents, each with its number of `operational_highlights` and `third_party_highlights`. A file that can't be read as a Word file, or whose text is already in the control set or has been used for training, returns 400 |
| GET, PATCH, DELETE | `/control-docs/<id>` | A control document. `PATCH` changes `data_subject_name` and `data_subject_dob` only, and ignores any other field |
| GET, POST | `/schedules` | List or create training schedules |
| GET, PUT, PATCH, DELETE | `/schedules/<id>` | A training schedule |
| GET | `/training-runs`, `/training-runs/<id>` | Training run history: every run's `status`, `error` (the reason a run didn't succeed), `created_at` (its start) and `finished_at`. `model_name` and the scores are `null` for a run without a model |
| POST | `/model-management/run-now` | Start training now |
| GET | `/model-management/status` | Whether training is running, and its progress. `latest_run` is the most recent run's `id`, `status` and `error`, or `null` when there are none |
| POST | `/model-management/training/stop` | Stop the running training |
| GET | `/training-window` | Whether document processing is held for training. Any signed-in user |

### Files

`GET /media/<path>` serves uploaded documents and export packages to signed-in users, whatever the storage, and records each download in the audit log (`backend/views.py`). API responses give file fields as these `/media/` paths.

## Authentication

Requests are authenticated in one of two ways, both checked by Django REST Framework. They're listed in this order in `DEFAULT_AUTHENTICATION_CLASSES` (`backend/settings/base.py`):

| Order | Class | Triggers on |
|-------|-------|-------------|
| 1 | `APIKeyAuthentication` | `Authorization: Api-Key …` |
| 2 | `JWTAuthentication` | `Authorization: Bearer …` |

A class that returns `None` passes to the next. A class that raises `AuthenticationFailed` stops there with a 401.

### Signed-in users (JWT)

1. The Next.js frontend signs users in through **better-auth**, with a username and password or with **Microsoft Entra ID**.
2. On sign-in, better-auth calls Django's `POST /api/account/login` (or `POST /api/account/microsoft`) and keeps the Django access token and the user's `isAdmin` flag in its session. The refresh token goes in an `httpOnly` `django_rt` cookie. The session is cached as a signed, encrypted cookie, so checking it needs no database round-trip. After a password sign-in, `authClient.$store.notify("$sessionSignal")` is called so `useSession()` fetches again, because better-auth's own listeners only cover its built-in sign-in endpoints.
3. `SessionContext` passes the access token from the session to the Axios client with `setClientToken`, so every API call sends `Authorization: Bearer <access_token>`. `isAdmin` is read from `session.user.isAdmin`, the same name in the cookie cache and the session, so the two can't disagree.
4. An access token lasts 60 minutes. On a `401`, `apiClient.js` calls better-auth's `/api/auth/refresh-django-token`, which reads the `django_rt` cookie and exchanges it at Django's `POST /api/account/token/refresh`. The new token is cached and the request retried. The case, document review and document view pages fetch on the server, which can't set cookies, so on a `401` they redirect to `/api/auth/refresh-session`, which does the same exchange and sends the browser back. A refused refresh token ends the session at `/api/auth/force-logout`, which shows the sign-in page with a session expired message. Any other failure keeps the session. Django blocks each refresh token as it's used, so the frontend shares one result between requests that send the same token within 10 seconds, such as two tabs. That's held in the memory of the frontend process, so it only works while there's one.
5. Signing out, from the button or `/api/auth/force-logout`, clears the `django_rt` cookie and sends its refresh token to Django's `POST /api/account/logout`, which blocks it. If Django can't be reached, the user is still signed out in the browser and the failure is logged.
6. Django authenticates the request with `rest_framework_simplejwt.authentication.JWTAuthentication`.

### API keys

1. An administrator creates a key on the Settings page or in the Django admin, optionally with an expiry date. Only a **SHA-256 hash** is stored; the key itself is shown once.
2. The calling system sends `Authorization: Api-Key <key>`.
3. `authentication.authentication.APIKeyAuthentication` hashes the key and looks it up in the `APIKey` table. A revoked or expired key is refused. On a match, `request.user` is the `api_service` system account, and the key's last-used time is recorded.
4. A case created with a key is attributed to `api_service`, so authorship doesn't depend on who created the key.
5. `api_service` isn't staff, so a key can't create or revoke keys.
